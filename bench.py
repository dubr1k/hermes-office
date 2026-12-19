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

    def call(**kw):
        return a.render(dict(key="benchmark", rev="1", **kw), ".docx", data).body

    def measure(fast):
        a.converted.cache_clear()
        start = time.monotonic()
        raw = call(fast=fast)
        d = json.loads(raw)
        meta = time.monotonic()
        img = raw if "bytes" in d else call(page=0)
        size = len(raw) if img is raw else len(raw) + len(img)
        assert base64.b64decode(json.loads(img)["bytes"]).startswith(b"\x89PNG")
        elapsed = time.monotonic() - start
        print(
            "fast",
            fast,
            "seconds",
            round(elapsed, 3),
            "bytes",
            size,
            "first response",
            round(meta - start, 3),
            "pages",
            len(d["pages"]),
            flush=True,
        )
        assert len(d["pages"]) == 60
        return size, elapsed

    old, t = measure(False)
    new, u = measure(True)
    assert new < old / 2
    start = time.monotonic()
    warm = call(fast=True)
    print(
        "warm start ms",
        round(1000 * (time.monotonic() - start), 2),
        "reduction %",
        round(100 * (1 - new / old), 1),
    )
    assert len(json.loads(warm)["pages"]) == 60
    assert "60" in [x[0] for x in json.loads(call(fast=True, page=59))["words"]]
    start = time.monotonic()
    call(fast=True, page=59)
    print("repeat", round(time.monotonic() - start, 4))
