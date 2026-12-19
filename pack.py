from pathlib import Path
from hashlib import sha256
import zipfile, io

root = Path("dist/2.0.0")
root.mkdir(parents=True, exist_ok=True)
backend = [
    "server/" + f
    for f in [
        "plugin.yaml",
        "__init__.py",
        "dashboard/manifest.json",
        "dashboard/plugin_api.py",
        "dashboard/worker.py",
    ]
]
client = ["desktop/plugin.js", "desktop/PDFJS-LICENSE"]
source = [
    "engine.rs",
    "kit.c",
    "native.sh",
    "bench2.py",
    "local.jsx",
    "PDFJS-LICENSE",
    "bench.py",
    "README.md",
    "office.jsx",
    "harness.jsx",
    "requirements-test.txt",
    "package.json",
    "package-lock.json",
    "build.sh",
    "test.py",
    "bridge.py",
    "ui.py",
    "fixtures.py",
    "pack.py",
] + backend
backend.append("server/dashboard/office-engine")
lines = []
for part, files in [("desktop", client), ("server", backend), ("source", source)]:
    path = root / ("hermes-office-2.0.0-" + part + ".zip")
    out = io.BytesIO()
    expected = {
        "hermes-office/" + (f if part == "source" else f.split("/", 1)[1]): Path(
            f
        ).read_bytes()
        for f in files
    }
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in expected.items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (
                0o100755 if name.endswith(("/office-engine", ".sh")) else 0o100644
            ) << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    if path.exists():
        assert path.read_bytes() == out.getvalue(), "Version already released"
    else:
        path.write_bytes(out.getvalue())
    with zipfile.ZipFile(path) as a:
        if part == "server":
            assert (
                a.getinfo("hermes-office/dashboard/office-engine").external_attr >> 16
                == 0o100755
            )
        assert (
            a.testzip() is None
            and len(a.namelist()) == len(expected)
            and {n: a.read(n) for n in a.namelist()} == expected
        )
    print(part, len(files), path.stat().st_size)
    lines.append(sha256(path.read_bytes()).hexdigest() + "  " + path.name)
(root / "SHA256SUMS").write_text("\n".join(lines) + "\n")
