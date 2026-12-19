//! Linux helper: persistent single-session conversion worker and bounded cache.
use std::{
    env,
    fs::{self, File, OpenOptions},
    io::{self, Read, Write},
    os::unix::fs::OpenOptionsExt,
    path::Path,
    sync::mpsc,
    thread,
    time::{Duration, SystemTime},
};
const MAX: usize = 24 * 1024 * 1024;
fn ensure(ok: bool) -> io::Result<()> {
    if ok {
        Ok(())
    } else {
        Err(io::ErrorKind::InvalidData.into())
    }
}
fn valid(key: &str) -> bool {
    key.len() == 64 && key.bytes().all(|c| c.is_ascii_hexdigit())
}
fn cache(op: &str, key: &str) -> io::Result<()> {
    ensure(valid(key))?;
    let lock = OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .mode(0o600)
        .custom_flags(0x20000)
        .open(".lock")?;
    lock.lock()?;
    let path = format!("{key}.pdf");
    let now = SystemTime::now();
    let mut entries = Vec::new();
    let mut total = 0;
    for entry in fs::read_dir(".")? {
        let e = entry?;
        let n = e.file_name().to_string_lossy().to_string();
        if !e.file_type()?.is_file() || !n.strip_suffix(".pdf").is_some_and(valid) {
            continue;
        }
        let m = e.metadata()?;
        let t = m.modified()?;
        if now.duration_since(t).unwrap_or_default() > Duration::from_secs(1800) {
            fs::remove_file(n)?;
            continue;
        }
        total += m.len();
        entries.push((t, n, m.len()));
    }
    if op == "get" {
        if !Path::new(&path).exists() {
            return Ok(());
        }
        let f = OpenOptions::new()
            .read(true)
            .custom_flags(0x20000 | 0x800)
            .open(path)?;
        ensure(f.metadata()?.is_file() && f.metadata()?.len() <= MAX as u64)?;
        io::copy(&mut f.take(MAX as u64), &mut io::stdout())?;
        return Ok(());
    }
    ensure(op == "put")?;
    let mut data = Vec::new();
    io::stdin().take(MAX as u64 + 1).read_to_end(&mut data)?;
    ensure(data.len() <= MAX && data.starts_with(b"%PDF-"))?;
    entries.sort();
    let mut count = entries.len();
    for (_, n, size) in entries {
        if count < 24 && total + data.len() as u64 <= 96 * 1024 * 1024 {
            break;
        }
        fs::remove_file(n)?;
        total -= size;
        count -= 1;
    }
    let tmp = ".writing";
    if Path::new(tmp).is_file() {
        fs::remove_file(tmp)?
    }
    let mut f = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(tmp)?;
    f.write_all(&data)?;
    fs::rename(tmp, path)
}
extern "C" {
    fn export_pdf(path: *const std::ffi::c_char) -> i32;
}
fn convert(ext: &str, bytes: &[u8]) -> io::Result<Vec<u8>> {
    ensure(matches!(ext, "docx" | "doc" | "ppt" | "pptx"))?;
    let input = format!("file.{ext}");
    let output = "file.pdf";
    let _ = fs::remove_file(output);
    fs::write(&input, bytes)?;
    let src = std::ffi::CString::new(format!("file:///tmp/{input}"))?;
    // SAFETY: NUL-terminated constant-root path lives until the synchronous return.
    let status = unsafe { export_pdf(src.as_ptr()) };
    fs::remove_file(input)?;
    ensure(status != 0)?;
    let mut data = Vec::new();
    File::open(output)?
        .take(MAX as u64 + 1)
        .read_to_end(&mut data)?;
    fs::remove_file(output)?;
    ensure(data.len() <= MAX && data.starts_with(b"%PDF-"))?;
    Ok(data)
}
fn receive() -> io::Result<(String, Vec<u8>)> {
    let mut r = io::stdin().lock();
    let mut h = [0; 8];
    r.read_exact(&mut h)?;
    let n = u32::from_be_bytes(h[4..].try_into().unwrap()) as usize;
    ensure(n > 0 && n <= MAX)?;
    let mut b = vec![0; n];
    r.read_exact(&mut b)?;
    Ok((String::from_utf8_lossy(&h[..4]).trim().to_owned(), b))
}
fn worker() -> io::Result<()> {
    ensure(env::current_dir()? == Path::new("/tmp") && Path::new("/office-engine").exists())?;
    let (tx, rx) = mpsc::sync_channel(2);
    thread::spawn(move || {
        while let Ok(job) = receive() {
            if tx.send(job).is_err() {
                break;
            }
        }
    });
    for _ in 0..24 {
        let Ok((ext, input)) = rx.recv_timeout(Duration::from_secs(75)) else {
            break;
        };
        let pdf = convert(&ext, &input).unwrap_or_default();
        let mut out = io::stdout().lock();
        out.write_all(&(pdf.len() as u32).to_be_bytes())?;
        out.write_all(&pdf)?;
        out.flush()?;
        if pdf.is_empty() {
            break;
        }
    }

    Ok(())
}
fn main() -> io::Result<()> {
    let a: Vec<_> = env::args().collect();
    match a.len() {
        2 if a[1] == "worker" => worker(),
        3 => cache(&a[1], &a[2]),
        _ => Err(io::ErrorKind::InvalidInput.into()),
    }
}
