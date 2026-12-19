from fastapi import APIRouter, HTTPException
from fastapi import Depends, Request
from hermes_cli.web_deps import late


def admit(request: Request):
    late("_require_token")(request)


router = APIRouter(dependencies=[Depends(admit)])
from pathlib import Path
import time
from collections import OrderedDict
import os, stat, hashlib, base64, json, tempfile, subprocess, threading, functools
from hermes_constants import get_hermes_home, profile_name_for_home
from persistence_assembly import open_persistence_reader
from persistence.conversation.messages import TranscriptRead, TranscriptView
from fastapi.responses import JSONResponse

MAX = 24 * 1024 * 1024
EXT = {".docx", ".pptx", ".xlsx", ".xls", ".doc", ".ppt", ".pdf", ".csv"}


def digest(*args):
    return hashlib.sha256(repr(args).encode()).hexdigest()


def reply(data):
    return JSONResponse(data, headers={"Cache-Control": "private, no-store"})


def access(path, read=False):
    fd = os.open("/", os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            prev = fd
            fd = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=prev)
            os.close(prev)
        with os.fdopen(
            os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd),
            "rb",
        ) as f:
            s = os.fstat(f.fileno())
            if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
                raise ValueError()
            if read and s.st_size > MAX:
                raise HTTPException(413, "Файл больше 24 МиБ")
            rev = digest(s.st_dev, s.st_ino, s.st_size, s.st_ctime_ns, s.st_mtime_ns)
            data = f.read(MAX + 1) if read else None
            if read and (
                len(data) != s.st_size
                or os.fstat(f.fileno()).st_ctime_ns != s.st_ctime_ns
            ):
                raise HTTPException(409, "Файл меняется")
            return rev, s.st_size, data
    finally:
        os.close(fd)


def catalog(q):
    h = Path(get_hermes_home())
    sid = q.get("sid")
    profile = profile_name_for_home(h)
    if not profile or profile != q.get("profile"):
        raise HTTPException(403, "Профиль изменился")
    if not isinstance(sid, str) or not sid.strip() or len(sid) > 256:
        raise HTTPException(400, "Нет сессии")
    with open_persistence_reader(h) as db:
        session = db.sessions.get(sid)
        if not session:
            raise HTTPException(404, "Чат не сохранён")
        cwd = Path(session.as_session_row().get("cwd") or h / "workspace")
        rows = db.messages.read_transcript(
            sid, TranscriptRead(view=TranscriptView.DISPLAY, include_lineage=True)
        )
        refs = {}
        for row in rows:
            r = row.as_wire_row()
            role = r["role"]
            text = r["content"]
            if role not in ("user", "assistant"):
                continue
            if isinstance(text, list):
                text = "\n".join(
                    str(p.get("text", ""))
                    for p in text
                    if isinstance(p, dict) and p.get("type") == "text"
                )
            if not isinstance(text, str):
                continue
            fence = False
            for line in text.splitlines():
                if line.strip().startswith(("```", "~~~")):
                    fence = not fence
                prefix = "@file:" if role == "user" else "MEDIA:"
                if fence or not line.startswith(prefix):
                    continue
                raw = line[len(prefix) :].strip().strip('`"')
                if not raw or len(raw) > 4096 or "\0" in raw:
                    continue
                p = Path(raw)
                if not p.is_absolute():
                    p = cwd / p
                if (
                    not p.is_absolute()
                    or ".." in p.parts
                    or p.suffix.lower() not in EXT
                ):
                    continue
                if role == "user" and p.parent == h / "attachments":
                    pass
                elif p.is_relative_to(h / "workspace"):
                    parts = p.relative_to(h / "workspace").parts
                    if any(x.startswith(".") for x in parts) and not (
                        role == "user" and p.parent == cwd / ".hermes/attachments"
                    ):
                        continue
                else:
                    continue
                refs.pop(p, None)
                refs[p] = (role, r.get("timestamp"))
    items = {}
    missing = 0
    for p, (role, ts) in reversed(refs.items()):
        try:
            rev, size, _ = access(p)
        except (OSError, ValueError):
            missing += 1
            continue
        key = digest(h, profile, sid, p)
        items[key] = (
            p,
            dict(
                key=key,
                name=p.name,
                source=role,
                time=ts,
                rev=rev,
                size=size,
                location=str(p.relative_to(h)),
            ),
        )
    return items, missing


snapshots = OrderedDict()
lock = threading.Lock()


def versions(key, rev=None, data=None):
    with lock:
        now = time.time()
        for k in list(snapshots):
            if snapshots[k][0] < now - 1800:
                del snapshots[k]
        if data is not None:
            snapshots.setdefault((key, rev), (now, data))
            while (
                len(snapshots) > 12
                or sum(len(s[1]) for s in snapshots.values()) > 64 * 1024 * 1024
            ):
                snapshots.popitem(last=False)
        if rev is not None:
            return snapshots.get((key, rev), (None, None))[1]
        return [
            dict(rev=r, time=t)
            for (k, r), (t, _) in reversed(snapshots.items())
            if k == key
        ]


@router.post("/index")
def index(q: dict):
    items, missing = catalog(q)
    return reply(
        dict(
            items=[dict(v[1], versions=versions(k)) for k, v in items.items()],
            missing=missing,
        )
    )


@router.post("/open")
def fetch(q: dict):
    found = catalog(q)[0].get(str(q.get("key")))
    if not found:
        raise HTTPException(404, "Нет документа")
    p, item = found
    try:
        rev, size, data = access(p, True)
    except (OSError, ValueError):
        raise HTTPException(404, "Недоступно")
    if rev != q.get("rev"):
        if q.get("history") is not True:
            raise HTTPException(409, "Обновите список")
        data = versions(item["key"], str(q.get("rev")))
        if data is None:
            raise HTTPException(410, "Снимок недоступен")
    ext = p.suffix.lower()
    if (
        q.get("local") is True
        and ext in {".pdf", ".pptx", ".ppt", ".docx", ".doc"}
        and not q.get("original")
    ):
        response = local_pdf(q, ext, data)
        if q.get("prepare") is True:
            return response
    else:
        response = render(q, ext, data)
    if rev == q.get("rev") and q.get("original") is not True:
        versions(item["key"], rev, data)
    return response


slots = threading.BoundedSemaphore(2)


def jail():
    cmd = [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--clearenv",
        "--setenv",
        "HOME",
        "/tmp",
        "--setenv",
        "PATH",
        "/usr/bin:/bin",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--size",
        "268435456",
        "--tmpfs",
        "/tmp",
        "--chdir",
        "/tmp",
    ]
    for path in [
        "/etc/fonts",
        "/etc/libreoffice",
        "/etc/ld.so.cache",
        "/var/cache/fontconfig",
    ]:
        if Path(path).exists():
            cmd.extend(["--ro-bind", path, path])
    return cmd


def sandbox(ext, data, mode="meta"):
    with tempfile.TemporaryDirectory() as td:
        src = Path(td) / "source"
        src.write_bytes(data)
        cmd = jail()
        cmd += [
            "--ro-bind",
            str(src),
            "/input" + ext,
            "--ro-bind",
            str(Path(__file__).with_name("worker.py")),
            "/worker.py",
            "--cap-drop",
            "ALL",
            "--",
            "/usr/bin/prlimit",
            "--cpu=30",
            "--as=2147483648",
            "--fsize=50331648",
            "--nofile=256",
            "--",
            "/usr/bin/python3",
            "-I",
            "/worker.py",
            ext,
            mode,
        ]
        with tempfile.TemporaryFile() as out:
            subprocess.run(
                cmd,
                stdout=out,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                timeout=45,
                check=True,
                env={"PATH": "/usr/bin:/bin"},
            )
            if not 0 < out.tell() <= MAX:
                raise ValueError()
            out.seek(0)
            return out.read()


@functools.lru_cache(maxsize=3)
def converted(key, rev, ext, data):
    return sandbox(ext, data)


# Separate from the conversion cache: retain only bounded page responses.
frames = OrderedDict()


def frame(key, data, mode):
    with lock:
        if key in frames:
            frames.move_to_end(key)
            return frames[key]
    raw = sandbox(".pdf", data, mode)
    with lock:
        frames[key] = raw
        while len(frames) > 40 or sum(map(len, frames.values())) > 32 * 1024 * 1024:
            frames.popitem(last=False)
    return raw


def render(q, ext, data):
    if not slots.acquire(False):
        raise HTTPException(429, "Попробуйте ещё раз")
    try:
        if q.get("original") is not True:
            if ext != ".pdf":
                data = converted(str(q["key"]), str(q["rev"]), ext, data)
                if ext in (".csv", ".xls", ".xlsx"):
                    return reply(json.loads(data))
            i = q.get("page")
            if q.get("fast") is True:
                n = q.get("start", 0) if i is None else i
                if type(n) != int or not 0 <= n < 100000:
                    raise ValueError()
                mode = (
                    ("start" if i is None else "leaf")
                    + ":"
                    + str(n)
                    + (":1800" if q.get("hd") is True else ":1050")
                )
                raw = frame((str(q["key"]), str(q["rev"]), mode), data, mode)
                from fastapi.responses import Response

                return Response(
                    raw,
                    media_type="application/json",
                    headers={"Cache-Control": "private, no-store"},
                )
            if i is None:
                return reply(json.loads(sandbox(".pdf", data)))
            if type(i) != int or not 0 <= i < 100000:
                raise ValueError()
            data = sandbox(
                ".pdf", data, ("t" if q.get("thumb") is True else "") + str(i)
            )
        return reply(dict(bytes=base64.b64encode(data).decode("ascii")))
    except (OSError, ValueError, subprocess.SubprocessError):
        raise HTTPException(
            422,
            "Не удалось открыть: проверьте формат, защиту, размер и доступность конвертера",
        )
    finally:
        slots.release()


# One isolated converter per plugin process; discard it on ownership change.
import atexit, struct

binary = Path(__file__).with_name("office-engine").absolute()
worker = None
owner = None
engine_lock = threading.Lock()
background = threading.BoundedSemaphore(1)


def stop_engine():
    global worker
    if worker:
        child, worker = worker, None
        if child.poll() is None:
            child.kill()
        child.wait(timeout=4)
        child.stdin.close()
        child.stdout.close()


atexit.register(stop_engine)


def convert_native(scope, ext, data):
    global owner, worker
    if worker is None or worker.poll() is not None or owner != scope:
        stop_engine()
        owner = scope
        cmd = jail() + [
            "--ro-bind",
            str(binary),
            "/office-engine",
            "--cap-drop",
            "ALL",
            "--",
            "/usr/bin/prlimit",
            "--cpu=90",
            "--as=2147483648",
            "--fsize=50331648",
            "--nofile=256",
            "--",
            "/office-engine",
            "worker",
        ]
        worker = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin"},
        )
    proc = worker

    def terminate():
        if proc.poll() is None:
            proc.kill()

    timer = threading.Timer(40, terminate)
    timer.daemon = True
    timer.start()
    try:
        proc.stdin.write(
            ext[1:].ljust(4).encode("ascii") + struct.pack(">I", len(data)) + data
        )
        proc.stdin.flush()
        header = proc.stdout.read(4)
        if len(header) != 4:
            raise ValueError("worker exited")
        length = int.from_bytes(header, "big")
        if not 0 < length <= MAX:
            raise ValueError("bad document")
        pdf = proc.stdout.read(length)
        if len(pdf) != length or not pdf.startswith(b"%PDF-"):
            raise ValueError("conversion failed")
        return pdf
    except Exception:
        stop_engine()
        raise
    finally:
        timer.cancel()


def cache_io(home, key, op, payload=b""):
    directory = home / "office-preview-cache-v2"
    directory.mkdir(mode=0o700, exist_ok=True)
    if (
        directory.resolve() != directory
        or directory.stat().st_uid != os.geteuid()
        or directory.stat().st_mode & 0o077
    ):
        raise ValueError("unsafe cache")
    result = subprocess.run(
        [str(binary), op, key],
        cwd=directory,
        env={"PATH": "/usr/bin:/bin"},
        input=payload,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=5,
        check=True,
    )
    return result.stdout


def prepare_pdf(home, scope, ext, data):
    if ext == ".pdf":
        if b"%PDF-" not in data[:1024]:
            raise ValueError()
        return data, "direct", "source"
    key = digest("office-2", scope, ext, hashlib.sha256(data).hexdigest())
    if not engine_lock.acquire(timeout=45):
        raise TimeoutError()
    try:
        try:
            cached = cache_io(home, key, "get")
        except (ValueError, OSError, subprocess.SubprocessError):
            cached = None
        if cached and cached.startswith(b"%PDF-"):
            return cached, "rust", "disk"
        try:
            pdf = convert_native(scope, ext, data)
            kind = "rust"
        except (ValueError, OSError, subprocess.SubprocessError):
            pdf = sandbox(ext, data)
            kind = "isolated"
        if cached is not None:
            try:
                cache_io(home, key, "put", pdf)
            except (ValueError, OSError, subprocess.SubprocessError):
                pass
        return pdf, kind, "miss"
    finally:
        engine_lock.release()


def local_pdf(q, ext, data):
    home = Path(get_hermes_home())
    scope = digest(home, q["profile"], q["sid"])
    offset = q.get("offset", 0)
    if type(offset) != int or not 0 <= offset < MAX:
        raise HTTPException(400, "Смещение")
    if q.get("prepare") is True:
        if ext == ".pdf" or not background.acquire(False):
            return JSONResponse({"queued": False}, status_code=202)

        def task():
            try:
                prepare_pdf(home, scope, ext, data)
            except (ValueError, OSError, subprocess.SubprocessError):
                pass
            finally:
                background.release()

        threading.Thread(target=task, daemon=True).start()
        return JSONResponse({"queued": True}, status_code=202)
    try:
        pdf, engine, cache = prepare_pdf(home, scope, ext, data)
        if offset >= len(pdf):
            raise HTTPException(400, "Смещение")
        part = pdf[offset : offset + 1536 * 1024]
        return reply(
            dict(
                pdf=base64.b64encode(part).decode("ascii"),
                size=len(pdf),
                offset=offset,
                identity=hashlib.sha256(pdf).hexdigest(),
                engine=engine,
                cache=cache,
            )
        )
    except (ValueError, OSError, subprocess.SubprocessError):
        raise HTTPException(422, "Не удалось подготовить PDF")
