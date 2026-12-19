# Runs inside bubblewrap only. No plugin imports, network, or original filenames.
import csv, io, json, os, sys, subprocess, zipfile, re
from pathlib import Path
import xml.etree.ElementTree as ET


def run(*a):
    subprocess.run(a, check=True, stdout=subprocess.DEVNULL)


def output(obj):
    print(json.dumps(obj, ensure_ascii=False))


def table(book):
    z = zipfile.ZipFile(book)
    if sum(f.file_size for f in z.infolist()) > 100_000_000:
        raise ValueError()

    def xml(p):
        return ET.fromstring(z.read(p))

    def text(c):
        return "".join(t.text or "" for t in c.iterfind(".//{*}t"))

    strings = (
        [text(si) for si in xml("xl/sharedStrings.xml")]
        if "xl/sharedStrings.xml" in z.namelist()
        else []
    )
    links = {l.get("Id"): l.get("Target") for l in xml("xl/_rels/workbook.xml.rels")}
    sheets = []
    budget = 250000
    for sheet in xml("xl/workbook.xml").findall(".//{*}sheet"):
        if sheet.get("state", "visible") != "visible":
            continue
        rid = next(v for k, v in sheet.attrib.items() if k.endswith("}id"))
        target = links[rid]
        page = xml(target[1:] if target.startswith("/") else "xl/" + target)
        rows = []
        for r in page.findall(".//{*}sheetData/{*}row"):
            row = []
            idx = int(r.get("r", len(rows) + 1))
            if idx > 50000:
                raise ValueError()
            for c in r.findall("{*}c"):
                val = c.findtext("{*}v", "")
                kind = c.get("t")
                col = 0
                if kind == "s":
                    val = strings[int(val)]
                elif kind == "inlineStr":
                    val = text(c)
                elif kind == "b":
                    val = "TRUE" if val == "1" else "FALSE"
                elif not val and c.find("{*}f") is not None:
                    val = "=" + c.findtext("{*}f", "")
                if not val:
                    continue
                for ch in re.match("[A-Z]+", c.get("r"))[0]:
                    col = col * 26 + ord(ch) - 64
                if col > 1024:
                    raise ValueError()
                row.extend([""] * (col - len(row)))
                row[col - 1] = val
            if row:
                budget -= len(row) + max(0, idx - len(rows) - 1)
                if budget < 0:
                    raise ValueError()
                rows.extend([[]] * (idx - len(rows) - 1))
                rows.append(row)
        sheets.append(dict(name=sheet.get("name"), rows=rows))
    if not sheets:
        raise ValueError()
    output(dict(sheets=sheets))


def extract(*bounds):
    run("pdftotext", *bounds, "-bbox-layout", "-enc", "UTF-8", src, "words.xml")
    pages = []
    for p in ET.parse("words.xml").iter():
        if not p.tag.endswith("}page"):
            continue
        w, h = float(p.get("width")), float(p.get("height"))
        words = [
            [
                s.text or "",
                *[
                    round(100 * float(s.get(k)) / v, 4)
                    for k, v in zip(("xMin", "yMin", "xMax", "yMax"), (w, h, w, h))
                ],
            ]
            for s in p.findall(".//{*}word")
        ]
        pages.append(dict(width=w, height=h, words=words))
    if not pages:
        raise ValueError()
    return pages


def raster(page, scale):
    run(
        "pdftocairo",
        "-png",
        "-singlefile",
        "-scale-to",
        scale,
        "-f",
        page,
        "-l",
        page,
        src,
        "page",
    )
    return Path("page.png").read_bytes()


ext, mode = sys.argv[1:]
src = "/input" + ext
if ext == ".csv":
    raw = Path(src).read_bytes()
    try:
        data = raw.decode("utf-8-sig")
    except UnicodeError:
        data = raw.decode("cp1251")
    try:
        sep = csv.Sniffer().sniff(data[:8192], delimiters=",;\t|").delimiter
    except csv.Error:
        sep = ","
    rows = list(csv.reader(io.StringIO(data), delimiter=sep))
    if (
        len(rows) > 50000
        or sum(map(len, rows)) > 250000
        or any(len(r) > 1024 for r in rows)
    ):
        raise ValueError()
    output(dict(sheets=[dict(name="CSV", rows=rows)]))
elif ext == ".xlsx":
    table(src)
elif ext != ".pdf":
    fmt = "xlsx" if ext == ".xls" else "pdf"
    run(
        "/usr/bin/libreoffice",
        "-env:UserInstallation=file:///tmp/lo",
        "--headless",
        "--norestore",
        "--convert-to",
        fmt,
        src,
    )
    if fmt == "xlsx":
        table("input.xlsx")
    else:
        sys.stdout.buffer.write(Path("input.pdf").read_bytes())
elif mode == "meta":
    output(dict(pages=extract()))
elif mode.startswith(("start", "leaf")):
    import base64

    result = {}
    i, scale = mode.split(":")[1:]
    if mode.startswith("start"):
        info = subprocess.check_output(
            ["pdfinfo", "-f", "1", "-l", "100000", src], text=True, errors="replace"
        )
        sizes = re.findall(r"^Page\s+\d+ size:\s+([\d.]+) x ([\d.]+)", info, re.M)
        angles = re.findall(r"^Page\s+\d+ rot:\s+(-?\d+)", info, re.M)
        if len(sizes) != int(re.search(r"^Pages:\s+(\d+)", info, re.M)[1]) or not sizes:
            raise ValueError()
        pages = []
        for n, (w, h) in enumerate(sizes):
            if n < len(angles) and int(angles[n]) % 180:
                w, h = h, w
            if min(float(w), float(h)) <= 0:
                raise ValueError()
            pages.append(dict(width=float(w), height=float(h)))
        result["pages"] = pages
        i = min(int(i), len(pages) - 1)
    number = str(int(i) + 1)
    words = extract("-f", number, "-l", number)[0]["words"]
    output(
        dict(
            result,
            position=int(i),
            words=words,
            bytes=base64.b64encode(raster(number, scale)).decode("ascii"),
        )
    )
else:
    page = str(int(mode.removeprefix("t")) + 1)
    sys.stdout.buffer.write(raster(page, "200" if mode.startswith("t") else "1800"))
