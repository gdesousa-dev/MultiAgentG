//! The desktop's aggregate diagnostics bundle: the server's heap document, this
//! process's numbers and the three memory numbers of the WebView, each with its
//! own status, in a ZIP that is published whole and never replaces a file.
//!
//! Nothing else is collected: no page, console, path, address or credential. The
//! session token is the one this shell made for its engine; the WebView's copy
//! is never looked at.

use std::io::{Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::sync::Mutex;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use serde::Serialize;
use serde_json::{json, Map, Value};

pub const WINDOW: &str = "diagnostics";
const FORMAT: &str = "aggregate-desktop-v1";
const WEBVIEW_FIELDS: [&str; 3] = [
    "used_js_heap_bytes",
    "total_js_heap_bytes",
    "js_heap_limit_bytes",
];
/// The CPU times of this process are those used during this long.
const SAMPLE_MS: u64 = 100;
/// More than any heap document of 25 groups.
const HEAP_CAP: u64 = 1 << 20;
const RESPONSE_CAP: u64 = 16_384;

/// The engine this shell launched: its port and the session token.
#[derive(Default)]
pub struct Engine(pub Mutex<Option<(u16, String)>>);

/// The bytes of one producer, or why there are none: a status and a reason,
/// both from a closed list.
pub type Produced = Result<Vec<u8>, (&'static str, &'static str)>;

#[derive(Serialize)]
pub struct ProcessStatus {
    status: &'static str,
    reason: &'static str,
    #[serde(skip_serializing_if = "Option::is_none")]
    data_entry: Option<&'static str>,
}

#[derive(Serialize)]
pub struct Processes {
    server: ProcessStatus,
    rust: ProcessStatus,
    webview: ProcessStatus,
}

#[derive(Serialize)]
pub struct Report {
    /// `complete`, `partial`, or `error` when nothing was written.
    outcome: &'static str,
    path: Option<String>,
    processes: Processes,
}

fn status_of(produced: &Produced, entry: &'static str) -> ProcessStatus {
    match produced {
        Ok(_) => ProcessStatus {
            status: "success",
            reason: "ok",
            data_entry: Some(entry),
        },
        Err((status, reason)) => ProcessStatus {
            status,
            reason,
            data_entry: None,
        },
    }
}

/// `YYYY-MM-DDTHH:MM:SSZ` of a Unix time.
fn utc(seconds: u64) -> String {
    let days = (seconds / 86_400) as i64 + 719_468;
    let era = days / 146_097;
    let day_of_era = days - era * 146_097;
    let year_of_era =
        (day_of_era - day_of_era / 1_460 + day_of_era / 36_524 - day_of_era / 146_096) / 365;
    let day_of_year = day_of_era - (365 * year_of_era + year_of_era / 4 - year_of_era / 100);
    let shifted = (5 * day_of_year + 2) / 153;
    let day = day_of_year - (153 * shifted + 2) / 5 + 1;
    let month = if shifted < 10 {
        shifted + 3
    } else {
        shifted - 9
    };
    let year = year_of_era + era * 400 + i64::from(month <= 2);
    let clock = seconds % 86_400;
    format!(
        "{year:04}-{month:02}-{day:02}T{:02}:{:02}:{:02}Z",
        clock / 3_600,
        clock / 60 % 60,
        clock % 60
    )
}

fn crc32(data: &[u8]) -> u32 {
    let mut crc = !0u32;
    for byte in data {
        crc ^= u32::from(*byte);
        for _ in 0..8 {
            crc = (crc >> 1) ^ (0xEDB8_8320 & 0u32.wrapping_sub(crc & 1));
        }
    }
    !crc
}

/// A ZIP of stored entries. They are a few kilobytes of numbers: nothing to
/// compress, and no dependency to audit.
fn zip(entries: &[(&str, &[u8])]) -> Vec<u8> {
    let mut out = Vec::new();
    let mut directory = Vec::new();
    for (name, data) in entries {
        let offset = out.len() as u32;
        // Version 2.0, no flags, stored, 1980-01-01 00:00.
        let mut common = Vec::new();
        for field in [20u16, 0, 0, 0, 0x21] {
            common.extend(field.to_le_bytes());
        }
        common.extend(crc32(data).to_le_bytes());
        common.extend((data.len() as u32).to_le_bytes());
        common.extend((data.len() as u32).to_le_bytes());
        common.extend((name.len() as u16).to_le_bytes());
        common.extend(0u16.to_le_bytes());

        out.extend(0x0403_4b50u32.to_le_bytes());
        out.extend(&common);
        out.extend(name.as_bytes());
        out.extend(*data);

        directory.extend(0x0201_4b50u32.to_le_bytes());
        directory.extend(20u16.to_le_bytes());
        directory.extend(&common);
        // No comment, disk 0, no attributes.
        directory.extend([0u8; 10]);
        directory.extend(offset.to_le_bytes());
        directory.extend(name.as_bytes());
    }
    let start = out.len() as u32;
    let size = directory.len() as u32;
    let count = entries.len() as u16;
    out.extend(directory);
    out.extend(0x0605_4b50u32.to_le_bytes());
    out.extend([0u8; 4]);
    out.extend(count.to_le_bytes());
    out.extend(count.to_le_bytes());
    out.extend(size.to_le_bytes());
    out.extend(start.to_le_bytes());
    out.extend(0u16.to_le_bytes());
    out
}

/// The archive and the report of the three producers; no archive when none
/// produced anything.
pub fn bundle(
    server: Produced,
    rust: Produced,
    webview: Produced,
    now: u64,
) -> (Option<Vec<u8>>, Report) {
    let produced = [
        ("server/heap.json", &server),
        ("rust/process.json", &rust),
        ("webview/memory.json", &webview),
    ];
    let good: Vec<(&str, &[u8])> = produced
        .iter()
        .filter_map(|(name, result)| Some((*name, result.as_ref().ok()?.as_slice())))
        .collect();
    let outcome = match good.len() {
        3 => "complete",
        0 => "error",
        _ => "partial",
    };
    let processes = Processes {
        server: status_of(&server, "server/heap.json"),
        rust: status_of(&rust, "rust/process.json"),
        webview: status_of(&webview, "webview/memory.json"),
    };
    let archive = (!good.is_empty()).then(|| {
        let manifest = json!({
            "schema_version": 1,
            "created_utc": utc(now),
            "bundle_format": FORMAT,
            "outcome": outcome,
            "processes": &processes,
        })
        .to_string();
        let mut entries = vec![("manifest.json", manifest.as_bytes())];
        entries.extend(good.iter().copied());
        zip(&entries)
    });
    (
        archive,
        Report {
            outcome,
            path: None,
            processes,
        },
    )
}

/// The three numbers of `performance.memory`, and only them.
pub fn webview_memory(sent: Option<&Value>) -> Produced {
    let mut kept = Map::new();
    for field in WEBVIEW_FIELDS {
        let number = sent
            .and_then(|value| value.get(field))
            .and_then(Value::as_f64)
            .filter(|n| n.is_finite() && *n >= 0.0)
            .ok_or(("unavailable", "missing_fields"))?;
        kept.insert(field.to_string(), json!(number as u64));
    }
    Ok(Value::Object(kept).to_string().into_bytes())
}

/// `(resident bytes, virtual bytes, user ms, system ms)` of this process.
#[cfg(windows)]
fn read_counters() -> Option<(u64, u64, u64, u64)> {
    use windows_sys::Win32::Foundation::FILETIME;
    use windows_sys::Win32::System::ProcessStatus::{
        K32GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS,
    };
    use windows_sys::Win32::System::SystemInformation::{GlobalMemoryStatusEx, MEMORYSTATUSEX};
    use windows_sys::Win32::System::Threading::{GetCurrentProcess, GetProcessTimes};

    let milliseconds =
        |t: FILETIME| ((u64::from(t.dwHighDateTime) << 32) | u64::from(t.dwLowDateTime)) / 10_000;
    // SAFETY: each call fills a structure of the size it is given, for this process.
    unsafe {
        let process = GetCurrentProcess();
        let mut memory: PROCESS_MEMORY_COUNTERS = std::mem::zeroed();
        let size = std::mem::size_of::<PROCESS_MEMORY_COUNTERS>() as u32;
        memory.cb = size;
        let mut global: MEMORYSTATUSEX = std::mem::zeroed();
        global.dwLength = std::mem::size_of::<MEMORYSTATUSEX>() as u32;
        let mut times: [FILETIME; 4] = std::mem::zeroed();
        let [created, exited, kernel, user] = &mut times;
        if K32GetProcessMemoryInfo(process, &mut memory, size) == 0
            || GlobalMemoryStatusEx(&mut global) == 0
            || GetProcessTimes(process, created, exited, kernel, user) == 0
        {
            return None;
        }
        Some((
            memory.WorkingSetSize as u64,
            // The address space of this process that is in use.
            global.ullTotalVirtual - global.ullAvailVirtual,
            milliseconds(*user),
            milliseconds(*kernel),
        ))
    }
}

#[cfg(target_os = "linux")]
fn read_counters() -> Option<(u64, u64, u64, u64)> {
    let status = std::fs::read_to_string("/proc/self/status").ok()?;
    let stat = std::fs::read_to_string("/proc/self/stat").ok()?;
    parse_proc(&status, &stat)
}

#[cfg(not(any(windows, target_os = "linux")))]
fn read_counters() -> Option<(u64, u64, u64, u64)> {
    None
}

/// The Linux adapter: sizes from `status`, CPU ticks of 10 ms from `stat`.
#[cfg(any(target_os = "linux", test))]
fn parse_proc(status: &str, stat: &str) -> Option<(u64, u64, u64, u64)> {
    let kilobytes = |name: &str| {
        let line = status.lines().find_map(|l| l.strip_prefix(name))?;
        line.split_whitespace().next()?.parse::<u64>().ok()
    };
    // The command name, in parentheses, may hold spaces: count after it.
    let after = stat.rsplit_once(')')?.1;
    let mut ticks = after.split_whitespace().skip(11);
    let user: u64 = ticks.next()?.parse().ok()?;
    let system: u64 = ticks.next()?.parse().ok()?;
    Some((
        kilobytes("VmRSS:")? * 1024,
        kilobytes("VmSize:")? * 1024,
        user * 10,
        system * 10,
    ))
}

pub fn process_metrics() -> Produced {
    if !cfg!(any(windows, target_os = "linux")) {
        return Err(("unavailable", "unsupported"));
    }
    let unreadable = ("error", "unreadable");
    let before = read_counters().ok_or(unreadable)?;
    std::thread::sleep(Duration::from_millis(SAMPLE_MS));
    let after = read_counters().ok_or(unreadable)?;
    Ok(json!({
        "pid": std::process::id(),
        "rss_bytes": after.0,
        "virtual_bytes": after.1,
        "user_cpu_ms": after.2.saturating_sub(before.2),
        "system_cpu_ms": after.3.saturating_sub(before.3),
        "sample_interval_ms": SAMPLE_MS,
    })
    .to_string()
    .into_bytes())
}

/// The server's heap document: asked over loopback, then read from the file it
/// says it wrote, which must be a new one of the expected name and folder.
pub fn server_heap(engine: Option<(u16, String)>, state: &Path, now: u64) -> Produced {
    let Some((port, token)) = engine else {
        return Err(("unavailable", "unreachable"));
    };
    let unreachable = ("unavailable", "unreachable");
    let invalid = ("error", "invalid_response");
    let address = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    let mut stream =
        TcpStream::connect_timeout(&address, Duration::from_secs(2)).map_err(|_| unreachable)?;
    stream
        .set_read_timeout(Some(Duration::from_secs(60)))
        .map_err(|_| unreachable)?;
    let request = format!(
        "POST /api/debug/heap-dump HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\
         Authorization: Bearer {token}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
    );
    stream
        .write_all(request.as_bytes())
        .map_err(|_| unreachable)?;
    let mut response = String::new();
    stream
        .take(RESPONSE_CAP)
        .read_to_string(&mut response)
        .map_err(|_| invalid)?;
    let (head, body) = response.split_once("\r\n\r\n").ok_or(invalid)?;
    match head.split(' ').nth(1) {
        Some("200") => {}
        Some("403") => return Err(("error", "refused")),
        Some("409") => return Err(("error", "collision")),
        _ => return Err(("error", "server_error")),
    }
    let body: Value = serde_json::from_str(body).map_err(|_| invalid)?;
    let path = PathBuf::from(body["path"].as_str().ok_or(invalid)?);
    let pid = body["pid"].as_u64().ok_or(invalid)?;
    published_heap(&path, state, pid, now).ok_or(invalid)
}

fn published_heap(path: &Path, state: &Path, pid: u64, now: u64) -> Option<Vec<u8>> {
    let expected = std::fs::canonicalize(state.join("diagnostics")).ok()?;
    if std::fs::canonicalize(path.parent()?).ok()? != expected {
        return None;
    }
    let name = path.file_name()?.to_str()?;
    let second: u64 = name
        .strip_prefix(&format!("heap-{pid}-"))?
        .strip_suffix(".heap.json")?
        .parse()
        .ok()?;
    // Written for this request, not one that was already there.
    let info = std::fs::symlink_metadata(path).ok()?;
    if second < now || !info.is_file() || info.len() > HEAP_CAP {
        return None;
    }
    let data = std::fs::read(path).ok()?;
    let document: Value = serde_json::from_slice(&data).ok()?;
    (document["schema_version"] == 1).then_some(data)
}

/// The diagnostics folder of the state folder, made if missing: no link, and
/// only its user let in.
pub fn folder(state: &Path) -> std::io::Result<PathBuf> {
    let directory = state.join("diagnostics");
    std::fs::create_dir_all(state)?;
    match std::fs::symlink_metadata(&directory) {
        Ok(info) => {
            if !info.is_dir() || is_link(&info) || !owner_only(&directory)? {
                return Err(std::io::ErrorKind::PermissionDenied.into());
            }
        }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            std::fs::create_dir(&directory)?;
            restrict(&directory)?;
        }
        Err(e) => return Err(e),
    }
    Ok(directory)
}

#[cfg(windows)]
fn is_link(info: &std::fs::Metadata) -> bool {
    use std::os::windows::fs::MetadataExt;
    info.file_type().is_symlink() || info.file_attributes() & 0x400 != 0
}

#[cfg(not(windows))]
fn is_link(info: &std::fs::Metadata) -> bool {
    info.file_type().is_symlink()
}

#[cfg(unix)]
fn restrict(path: &Path) -> std::io::Result<()> {
    use std::os::unix::fs::PermissionsExt;
    let mode = if path.is_dir() { 0o700 } else { 0o600 };
    std::fs::set_permissions(path, std::fs::Permissions::from_mode(mode))
}

#[cfg(unix)]
fn owner_only(path: &Path) -> std::io::Result<bool> {
    use std::os::unix::fs::PermissionsExt;
    // The owner is this user when the mode can be set, which creating proves.
    Ok(std::fs::metadata(path)?.permissions().mode() & 0o077 == 0)
}

#[cfg(windows)]
mod acl {
    use std::io::{Error, Result};
    use std::os::windows::ffi::OsStrExt;
    use std::path::Path;
    use std::ptr::null_mut;

    use windows_sys::Win32::Foundation::{CloseHandle, LocalFree, HANDLE};
    use windows_sys::Win32::Security::Authorization::{
        ConvertSecurityDescriptorToStringSecurityDescriptorW, ConvertSidToStringSidW,
        ConvertStringSecurityDescriptorToSecurityDescriptorW, GetNamedSecurityInfoW,
        SE_FILE_OBJECT,
    };
    use windows_sys::Win32::Security::{
        GetTokenInformation, SetFileSecurityW, TokenUser, DACL_SECURITY_INFORMATION,
        PROTECTED_DACL_SECURITY_INFORMATION, PSECURITY_DESCRIPTOR, TOKEN_QUERY, TOKEN_USER,
    };
    use windows_sys::Win32::System::Threading::{GetCurrentProcess, OpenProcessToken};

    fn wide(text: &std::ffi::OsStr) -> Vec<u16> {
        text.encode_wide().chain([0]).collect()
    }

    /// The text of a string Windows allocated, which is freed here.
    unsafe fn take(text: *mut u16) -> String {
        let length = (0..).take_while(|i| *text.add(*i) != 0).count();
        let owned = String::from_utf16_lossy(std::slice::from_raw_parts(text, length));
        LocalFree(text.cast());
        owned
    }

    pub fn user_sid() -> Result<String> {
        // SAFETY: the buffer holds a TOKEN_USER and its SID, and lives while used.
        unsafe {
            let mut token: HANDLE = null_mut();
            if OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &mut token) == 0 {
                return Err(Error::last_os_error());
            }
            let mut buffer = [0u64; 32];
            let mut written = 0;
            let read = GetTokenInformation(
                token,
                TokenUser,
                buffer.as_mut_ptr().cast(),
                std::mem::size_of_val(&buffer) as u32,
                &mut written,
            );
            CloseHandle(token);
            if read == 0 {
                return Err(Error::last_os_error());
            }
            let user = &*buffer.as_ptr().cast::<TOKEN_USER>();
            let mut text = null_mut();
            if ConvertSidToStringSidW(user.User.Sid, &mut text) == 0 {
                return Err(Error::last_os_error());
            }
            Ok(take(text))
        }
    }

    pub fn set(path: &Path, sddl: &str) -> Result<()> {
        // SAFETY: the strings end in zero; the descriptor is freed once.
        unsafe {
            let mut descriptor = null_mut();
            if ConvertStringSecurityDescriptorToSecurityDescriptorW(
                wide(sddl.as_ref()).as_ptr(),
                1,
                &mut descriptor,
                null_mut(),
            ) == 0
            {
                return Err(Error::last_os_error());
            }
            let done = SetFileSecurityW(
                wide(path.as_os_str()).as_ptr(),
                DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                descriptor,
            );
            let outcome = if done == 0 {
                Err(Error::last_os_error())
            } else {
                Ok(())
            };
            LocalFree(descriptor);
            outcome
        }
    }

    /// `sid` as an access list shows it: a well-known one comes out as an alias
    /// (the built-in administrator is `LA`, not its `S-1-5-21-…-500`).
    pub fn as_written(sid: &str) -> Result<String> {
        let sddl = wide(format!("D:(A;;FA;;;{sid})").as_ref());
        // SAFETY: the string ends in zero; the descriptor is freed once.
        unsafe {
            let mut descriptor = null_mut();
            if ConvertStringSecurityDescriptorToSecurityDescriptorW(
                sddl.as_ptr(),
                1,
                &mut descriptor,
                null_mut(),
            ) == 0
            {
                return Err(Error::last_os_error());
            }
            let text = text_of(descriptor);
            LocalFree(descriptor);
            let text = text?;
            let field = text.rsplit(';').next().unwrap_or_default();
            Ok(field.trim_end_matches(')').to_string())
        }
    }

    /// The access list of a descriptor as SDDL text.
    unsafe fn text_of(descriptor: PSECURITY_DESCRIPTOR) -> Result<String> {
        let mut text = null_mut();
        if ConvertSecurityDescriptorToStringSecurityDescriptorW(
            descriptor,
            1,
            DACL_SECURITY_INFORMATION,
            &mut text,
            null_mut(),
        ) == 0
        {
            return Err(Error::last_os_error());
        }
        Ok(take(text))
    }

    /// The access list of `path` as SDDL text.
    pub fn read(path: &Path) -> Result<String> {
        // SAFETY: as above; both allocations are freed once.
        unsafe {
            let mut descriptor = null_mut();
            let error = GetNamedSecurityInfoW(
                wide(path.as_os_str()).as_ptr(),
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION,
                null_mut(),
                null_mut(),
                null_mut(),
                null_mut(),
                &mut descriptor,
            );
            if error != 0 {
                return Err(Error::from_raw_os_error(error as i32));
            }
            let outcome = text_of(descriptor);
            LocalFree(descriptor);
            outcome
        }
    }
}

#[cfg(windows)]
fn restrict(path: &Path) -> std::io::Result<()> {
    let inherit = if path.is_dir() { "OICI" } else { "" };
    let sid = acl::user_sid()?;
    acl::set(path, &format!("D:P(A;{inherit};FA;;;{sid})"))
}

#[cfg(windows)]
fn owner_only(path: &Path) -> std::io::Result<bool> {
    let mine = acl::as_written(&acl::user_sid()?)?;
    let list = acl::read(path)?;
    let entries: Vec<&str> = list.split('(').skip(1).collect();
    Ok(!entries.is_empty()
        && entries.iter().all(|entry| {
            let fields: Vec<&str> = entry.trim_end_matches(')').split(';').collect();
            // Only a denial or the user's own entry: any other kind of entry
            // (conditional, per object) may let somebody else in.
            fields.first() == Some(&"D")
                || (fields.first() == Some(&"A") && fields.get(5) == Some(&mine.as_str()))
        }))
}

/// A new file, private from the start: by its mode on Unix, by what it inherits
/// from its owner-only folder on Windows.
fn create_private(path: &Path) -> std::io::Result<std::fs::File> {
    let mut options = std::fs::OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    options.open(path)
}

/// `directory/name` with `data`, only if nothing is there under that name: a
/// temporary file, closed, then a hard link, which never replaces.
pub fn publish(directory: &Path, name: &str, data: &[u8]) -> std::io::Result<PathBuf> {
    let mut random = [0u8; 16];
    getrandom::fill(&mut random).map_err(|e| std::io::Error::other(e.to_string()))?;
    let unique: String = random.iter().map(|b| format!("{b:02x}")).collect();
    let temporary = directory.join(format!(".{unique}.tmp"));
    let destination = directory.join(name);
    let mut file = create_private(&temporary)?;
    let written = restrict(&temporary)
        .and_then(|()| file.write_all(data))
        .and_then(|()| file.sync_all());
    drop(file);
    let linked = written.and_then(|()| std::fs::hard_link(&temporary, &destination));
    let _ = std::fs::remove_file(&temporary);
    linked.map(|()| destination)
}

/// The whole capture: the three producers, the archive and where it went.
pub fn capture(
    engine: Option<(u16, String)>,
    state: &Path,
    webview: Option<&Value>,
    now: u64,
) -> Report {
    let server = server_heap(engine, state, now);
    let (archive, mut report) = bundle(server, process_metrics(), webview_memory(webview), now);
    if let Some(data) = archive {
        let name = format!("desktop-{}-{now}.diagnostics.zip", std::process::id());
        match folder(state).and_then(|d| publish(&d, &name, &data)) {
            Ok(path) => report.path = Some(path.display().to_string()),
            Err(_) => report.outcome = "error",
        }
    }
    report
}

/// The one command of the diagnostics page; no other window is heard.
#[tauri::command]
pub async fn capture_aggregate_diagnostics(
    window: tauri::WebviewWindow,
    engine: tauri::State<'_, Engine>,
    webview: Option<Value>,
) -> Result<Report, String> {
    if window.label() != WINDOW {
        return Err("not the diagnostics window".to_string());
    }
    let engine = engine.0.lock().map(|e| e.clone()).unwrap_or(None);
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_secs())
        .map_err(|_| "no clock".to_string())?;
    tauri::async_runtime::spawn_blocking(move || {
        capture(engine, &crate::motor::dir_estado(), webview.as_ref(), now)
    })
    .await
    .map_err(|_| "the capture failed".to_string())
}

#[cfg(test)]
#[path = "diagnostics_tests.rs"]
mod tests;
