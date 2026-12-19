import tempfile, sys, os, unittest, subprocess
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hermes_state import SessionDB
from hermes_constants import (
    set_hermes_home_override,
    reset_hermes_home_override,
    profile_name_for_home,
)

sys.path.insert(0, "server/dashboard")
import plugin_api as api


class Office(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.h = h = Path(t.name) / "profiles" / "proof"
        h.mkdir(parents=True)
        self.a = a = h / "attachments"
        a.mkdir()
        self.d = d = h / "workspace"
        d.mkdir()
        self.addCleanup(reset_hermes_home_override, set_hermes_home_override(h))
        self.profile = profile_name_for_home(h) or "proof"
        db = SessionDB(h / "state.db")
        db.create_session("A", "desktop", cwd=str(d))
        db.create_session("B", "desktop")
        (a / "Мой файл.csv").write_text("Имя;Цена\nКнига;47")
        (d / "out.pdf").write_bytes(b"invalid")
        (d / "link.pdf").symlink_to(d / "out.pdf")
        db.append_message("A", "user", f"@file:`{a}/Мой файл.csv`\n\nprose {d}/out.pdf")
        db.append_message(
            "A",
            "assistant",
            f"MEDIA:{d}/out.pdf\nMEDIA:{d}/link.pdf\nMEDIA:/etc/private.pdf\nMEDIA:{a}/other.docx",
        )
        (a / "other.docx").write_bytes(b"other")
        db.close()
        app = FastAPI()
        app.include_router(api.router)
        from hermes_cli.plugin_host_http_auth import with_hosted_admission

        self.c = TestClient(with_hosted_admission(app, True))

    def req(self, op="index", **args):
        return self.c.post(
            "/" + op, json=dict({"profile": self.profile, "sid": "A"}, **args)
        )

    def test_local(self):
        import base64, time

        self.docs()
        docs = {
            x["name"]: dict(key=x["key"], rev=x["rev"], local=True)
            for x in self.req().json()["items"]
        }
        arg = docs["report.docx"]
        self.assertEqual(self.req("open", **arg, sid="B").status_code, 404)
        self.assertEqual(self.req("open", **dict(arg, rev="old")).status_code, 409)
        self.assertEqual(self.req("open", **arg, prepare=True).status_code, 202)
        result = self.req("open", **arg)
        self.assertEqual(result.status_code, 200, result.text[:100])
        d = result.json()
        self.assertTrue(base64.b64decode(d["pdf"]).startswith(b"%PDF-"))
        self.assertEqual(d["engine"], "rust")
        self.assertEqual(self.req("open", **arg).json()["cache"], "disk")
        self.assertEqual(
            self.req("open", **docs["slides.pptx"]).json()["engine"], "rust"
        )
        self.assertEqual(self.req("open", **docs["out.pdf"]).status_code, 422)
        self.assertEqual(
            self.req("open", **docs["paper.pdf"]).json()["engine"], "direct"
        )
        self.assertEqual(self.req("open", **arg, offset=-1).status_code, 400)
        self.assertEqual(
            self.req("open", **arg, offset=1).json()["pdf"],
            base64.b64encode(base64.b64decode(d["pdf"])[1:]).decode(),
        )
        self.assertEqual(self.req("open", **arg, sid="B").status_code, 404)
        self.addCleanup(api.stop_engine)

    def test_cache(self):
        import time

        key = "b" * 64
        api.cache_io(self.h, key, "put", b"%PDF-test")
        root = self.h / "office-preview-cache-v2"
        p = root / (key + ".pdf")
        self.assertEqual(p.stat().st_mode & 0o777, 0o600)
        os.utime(p, (1, 1))
        self.assertEqual(api.cache_io(self.h, key, "get"), b"")
        self.assertFalse(p.exists())
        for i in range(27):
            api.cache_io(self.h, f"{i:064x}", "put", b"%PDF-test")
        self.assertEqual(len(list(root.glob("*.pdf"))), 24)
        with self.assertRaises(subprocess.CalledProcessError):
            api.cache_io(self.h, "../bad", "get")
        (root / (key + ".pdf")).symlink_to(self.d / "out.pdf")
        with self.assertRaises(subprocess.CalledProcessError):
            api.cache_io(self.h, key, "get")

    def test_chunks(self):
        import base64

        raw = b"%PDF-" + b"X" * 1780000
        (self.d / "out.pdf").write_bytes(raw)
        f = next(x for x in self.req().json()["items"] if x["name"] == "out.pdf")
        args = dict(key=f["key"], rev=f["rev"], local=True)
        a = self.req("open", **args).json()
        first = base64.b64decode(a["pdf"])
        self.assertLess(len(first), len(raw))
        b = self.req("open", **args, offset=len(first)).json()
        self.assertEqual(first + base64.b64decode(b["pdf"]), raw)
        self.assertEqual(a["identity"], b["identity"])
        (self.d / "out.pdf").write_bytes(b"%PDF-new")
        self.assertEqual(self.req("open", **args, offset=len(first)).status_code, 409)

    def test_history(self):
        f = next(x for x in self.req().json()["items"] if x["name"].endswith(".csv"))
        kw = dict(key=f["key"], rev=f["rev"])
        self.assertEqual(self.req("open", **kw).status_code, 200)
        (self.h / f["location"]).write_text("new,value")
        self.assertEqual(self.req("open", **kw).status_code, 409)
        r = self.req("open", **kw, history=True)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["sheets"][0]["rows"][1][0], "Книга")
        self.assertEqual(self.req("open", sid="B", **kw, history=True).status_code, 404)
        (self.h / f["location"]).unlink()
        self.assertEqual(self.req("open", **kw, history=True).status_code, 404)

    def test_limits(self):
        with (self.d / "out.pdf").open("wb") as f:
            f.truncate(api.MAX + 1)
        f = next(x for x in self.req().json()["items"] if x["name"] == "out.pdf")
        self.assertEqual(
            self.req("open", key=f["key"], rev=f["rev"], original=True).status_code, 413
        )
        self.assertEqual(
            self.req("open", key="../../state.db", rev=f["rev"]).status_code, 404
        )
        self.assertEqual(self.req(sid="absent").status_code, 404)

    def test_legacy(self):
        self.docs()
        db = SessionDB(self.h / "state.db")
        for name, ext in [
            ("book.xlsx", "xls"),
            ("slides.pptx", "ppt"),
            ("report.docx", "doc"),
        ]:
            subprocess.run(
                [
                    "libreoffice",
                    "-env:UserInstallation=" + (self.d / "lo").as_uri(),
                    "--headless",
                    "--convert-to",
                    ext,
                    name,
                ],
                cwd=self.d,
                timeout=40,
                check=True,
            )
            file = (self.d / name).with_suffix("." + ext)
            self.assertTrue(file.is_file())
            db.append_message("A", "assistant", "MEDIA:" + str(file))
        db.close()
        count = 0
        for f in self.req().json()["items"]:
            if f["name"].endswith((".doc", ".xls", ".ppt")):
                count += 1
                r = self.req("open", key=f["key"], rev=f["rev"])
                self.assertEqual(r.status_code, 200)
                d = r.json()
                self.assertEqual(len(d.get("pages") or d.get("sheets")), 2)
        self.assertEqual(count, 3)

    def test_host(self):
        from hermes_cli.plugin_host import PluginHost
        from types import SimpleNamespace
        import json

        self.docs()
        host = PluginHost(
            SimpleNamespace(home_path=self.h, owner_home=self.h, _plugins={})
        )
        self.addCleanup(host.shutdown)

        def call(ok, path="/index", **args):
            return host.asgi_request(
                "hermes-office",
                str(Path("server/dashboard").absolute()),
                "plugin_api.py",
                "POST",
                path,
                "",
                [("content-type", "application/json")],
                json.dumps(dict(profile=self.profile, sid="A", **args)).encode(),
                authenticated=ok,
                timeout=60,
            )

        self.assertEqual(call(False)["status"], 401)
        r = call(True)
        self.assertEqual(r["status"], 200, str(r)[:250])
        f = next(
            x for x in json.loads(r["body"])["items"] if x["name"].endswith(".csv")
        )
        for ok, code in [(False, 401), (True, 200)]:
            response = call(ok, "/open", key=f["key"], rev=f["rev"])
            self.assertEqual(response["status"], code, str(response)[:250])
        self.assertEqual(
            json.loads(response["body"])["sheets"][0]["rows"][1][0], "Книга"
        )
        word = next(
            x for x in json.loads(r["body"])["items"] if x["name"].endswith(".docx")
        )
        local = call(True, "/open", key=word["key"], rev=word["rev"], local=True)
        self.assertEqual(local["status"], 200)
        self.assertEqual(json.loads(local["body"])["engine"], "rust")
        page = call(True, "/open", key=word["key"], rev=word["rev"], page=1)
        self.assertEqual(page["status"], 200, str(page)[:150])
        self.assertTrue(json.loads(page["body"])["bytes"].startswith("iVBOR"))

    def test_scope(self):
        r = self.req()
        self.assertEqual(r.status_code, 200, r.text)
        items = r.json()["items"]
        self.assertEqual(sorted(i["name"] for i in items), ["out.pdf", "Мой файл.csv"])
        self.assertEqual(self.req(sid="B").json()["items"], [])
        self.assertEqual(self.req(profile="wrong").status_code, 403)
        f = items[0]
        self.assertEqual(
            self.req("open", sid="B", key=f["key"], rev=f["rev"]).status_code, 404
        )

    def docs(self):
        subprocess.run(
            [".venv/bin/python", "-I", "fixtures.py", str(self.d)], check=True
        )
        db = SessionDB(self.h / "state.db")
        db.append_message(
            "A",
            "assistant",
            "\n".join(
                "MEDIA:" + str(p) for p in self.d.iterdir() if not p.is_symlink()
            ),
        )
        db.close()

    def test_docs(self):
        self.docs()
        for f in self.req().json()["items"]:
            args = dict(key=f["key"], rev=f["rev"])
            name = f["name"]
            print(name, flush=True)
            self.assertEqual(self.req("open", **dict(args, rev="old")).status_code, 409)
            r = self.req("open", **args)
            if name == "out.pdf":
                self.assertEqual(r.status_code, 422)
                continue
            self.assertEqual(r.status_code, 200, r.text[:120])
            d = r.json()
            import base64

            raw = base64.b64decode(
                self.req("open", **args, original=True).json()["bytes"]
            )
            self.assertEqual(raw, (self.h / f["location"]).read_bytes())
            if name.endswith(".xlsx"):
                self.assertEqual(d["sheets"][1]["rows"][0], ["Всего", "42"])
            elif name.endswith(".csv"):
                self.assertEqual(d["sheets"][0]["rows"][1], ["Книга", "47"])
            else:
                text = " ".join(
                    word[0] for page in d["pages"] for word in page["words"]
                )
                self.assertTrue(
                    base64.b64decode(
                        self.req("open", **args, page=0).json()["bytes"]
                    ).startswith(b"\x89PNG")
                )
                self.assertIn(
                    {
                        "report.docx": "Проверка Word",
                        "slides.pptx": "Слайд два",
                        "paper.pdf": "Hello PDF",
                    }[name],
                    text,
                )


if __name__ == "__main__":
    unittest.main()
