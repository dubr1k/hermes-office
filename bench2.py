import sys, tempfile, subprocess, json, time, base64
from pathlib import Path

sys.path.insert(0, "server/dashboard")
import plugin_api as a

with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "sixty.docx"
    subprocess.run(
        [
            ".venv/bin/python",
            "-I",
            "-c",
            """from docx import Document
import sys
d=Document()
for i in range(60):
 if i:d.add_page_break()
 d.add_heading('Page '+str(i+1));d.add_paragraph('Один два три четыре пять шесть семь восемь девять десять. '*29)
d.save(sys.argv[1])""",
            str(p),
        ],
        check=True,
    )
    data = p.read_bytes()

    a.get_hermes_home = lambda: Path(td)
    q = dict(profile="test", sid="isolated")
    start = time.monotonic()
    legacy = a.render(dict(key="bench", rev="1", fast=True), ".docx", data).body
    old = time.monotonic() - start
    assert len(json.loads(legacy)["pages"]) == 60
    print("legacy first page", round(old, 3), len(legacy))
    try:
        for k in range(4):
            b = data
            if k >= 2:
                (
                    Path(td)
                    / "office-preview-cache-v2"
                    / next((Path(td) / "office-preview-cache-v2").glob("*.pdf")).name
                ).unlink()
            start = time.monotonic()
            response = a.local_pdf(q, ".docx", b)
            d = json.loads(response.body)
            duration = time.monotonic() - start
            pdf = base64.b64decode(d["pdf"])
            info = subprocess.check_output(["pdfinfo", "-"], input=pdf).decode()
            assert "60" in next(x for x in info.splitlines() if x.startswith("Pages:"))
            assert d["engine"] == "rust"
            print(
                k,
                d["engine"],
                d["cache"],
                round(duration, 3),
                len(response.body),
                "bytes response, speedup",
                round(old / duration, 2),
                a.worker.pid,
                flush=True,
            )
    finally:
        a.stop_engine()
