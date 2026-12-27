use super::*;
use std::net::TcpListener;

const SENTINEL: &str = "sk-sentinel-secret";

fn temporary(name: &str) -> PathBuf {
    let path = std::env::temp_dir().join(format!("mag-diag-{}-{name}", std::process::id()));
    let _ = std::fs::remove_dir_all(&path);
    std::fs::create_dir_all(&path).unwrap();
    path
}

/// The entries of an archive, read from its central directory, CRC checked.
fn entries(data: &[u8]) -> Vec<(String, Vec<u8>)> {
    let u16_at = |i: usize| u16::from_le_bytes(data[i..i + 2].try_into().unwrap()) as usize;
    let u32_at = |i: usize| u32::from_le_bytes(data[i..i + 4].try_into().unwrap()) as usize;
    let end = data.len() - 22;
    assert_eq!(u32_at(end), 0x0605_4b50);
    let mut at = u32_at(end + 16);
    (0..u16_at(end + 10))
        .map(|_| {
            assert_eq!(u32_at(at), 0x0201_4b50);
            let (size, length, local) = (u32_at(at + 20), u16_at(at + 28), u32_at(at + 42));
            let name = String::from_utf8(data[at + 46..at + 46 + length].to_vec()).unwrap();
            assert_eq!(u32_at(local), 0x0403_4b50);
            let start = local + 30 + length;
            let content = data[start..start + size].to_vec();
            assert_eq!(crc32(&content) as usize, u32_at(at + 16));
            at += 46 + length;
            (name, content)
        })
        .collect()
}

fn memory() -> Value {
    json!({"used_js_heap_bytes": 1, "total_js_heap_bytes": 2, "js_heap_limit_bytes": 3,
           "url": SENTINEL, "extra_bytes": 9})
}

#[test]
fn the_crc_and_the_date_are_the_known_ones() {
    assert_eq!(crc32(b"123456789"), 0xCBF4_3926);
    assert_eq!(utc(0), "1970-01-01T00:00:00Z");
    assert_eq!(utc(1_709_251_199), "2024-02-29T23:59:59Z");
}

#[test]
fn a_complete_bundle_has_the_manifest_and_three_fixed_entries() {
    let (archive, report) = bundle(
        Ok(b"{}".to_vec()),
        process_metrics(),
        webview_memory(Some(&memory())),
        0,
    );
    assert_eq!(report.outcome, "complete");
    let found = entries(&archive.unwrap());
    let names: Vec<&str> = found.iter().map(|(n, _)| n.as_str()).collect();
    assert_eq!(
        names,
        [
            "manifest.json",
            "server/heap.json",
            "rust/process.json",
            "webview/memory.json"
        ]
    );
    let manifest: Value = serde_json::from_slice(&found[0].1).unwrap();
    assert_eq!(manifest["schema_version"], 1);
    assert_eq!(manifest["bundle_format"], "aggregate-desktop-v1");
    assert_eq!(manifest["outcome"], "complete");
    assert_eq!(
        manifest["processes"]["server"],
        json!({"status": "success", "reason": "ok", "data_entry": "server/heap.json"})
    );
    let keys = |data: &[u8]| {
        let value: Value = serde_json::from_slice(data).unwrap();
        let mut keys: Vec<String> = value.as_object().unwrap().keys().cloned().collect();
        keys.sort();
        keys
    };
    assert_eq!(
        keys(&found[2].1),
        [
            "pid",
            "rss_bytes",
            "sample_interval_ms",
            "system_cpu_ms",
            "user_cpu_ms",
            "virtual_bytes"
        ]
    );
    assert_eq!(
        keys(&found[3].1),
        [
            "js_heap_limit_bytes",
            "total_js_heap_bytes",
            "used_js_heap_bytes"
        ]
    );
    assert!(found
        .iter()
        .all(|(_, data)| !String::from_utf8_lossy(data).contains(SENTINEL)));
}

#[test]
fn a_producer_that_fails_leaves_its_status_and_no_entry() {
    for sent in [
        None,
        Some(json!({"used_js_heap_bytes": 1})),
        Some(
            json!({"used_js_heap_bytes": "1", "total_js_heap_bytes": 2, "js_heap_limit_bytes": 3}),
        ),
        Some(json!({"used_js_heap_bytes": -1, "total_js_heap_bytes": 2, "js_heap_limit_bytes": 3})),
    ] {
        assert_eq!(
            webview_memory(sent.as_ref()),
            Err(("unavailable", "missing_fields"))
        );
    }
    let (archive, report) = bundle(
        Err(("error", "refused")),
        process_metrics(),
        webview_memory(None),
        0,
    );
    assert_eq!(report.outcome, "partial");
    let found = entries(&archive.unwrap());
    assert_eq!(found.len(), 2);
    let manifest: Value = serde_json::from_slice(&found[0].1).unwrap();
    assert_eq!(
        manifest["processes"]["server"],
        json!({"status": "error", "reason": "refused"})
    );
}

#[test]
fn nothing_produced_is_no_archive() {
    let gone = || Err(("unavailable", "unreachable"));
    let (archive, report) = bundle(gone(), gone(), gone(), 0);
    assert!(archive.is_none());
    assert_eq!(report.outcome, "error");
}

#[test]
fn the_linux_adapter_reads_status_and_stat() {
    let status = "Name:\tx\nVmSize:\t  20 kB\nVmRSS:\t  10 kB\n";
    let stat = "1 (a b) S 1 1 1 0 -1 0 0 0 0 0 7 3 0 0 20 0 1 0 1 1 1";
    assert_eq!(parse_proc(status, stat), Some((10_240, 20_480, 70, 30)));
}

#[test]
fn a_bundle_never_replaces_a_file() {
    let state = temporary("race");
    let directory = folder(&state).unwrap();
    assert!(owner_only(&directory).unwrap());
    assert_eq!(folder(&state).unwrap(), directory);

    let results: Vec<bool> = std::thread::scope(|scope| {
        let directory = &directory;
        [b"one", b"two"]
            .map(|data| scope.spawn(move || publish(directory, "a.zip", data).is_ok()))
            .map(|thread| thread.join().unwrap())
            .to_vec()
    });

    assert_eq!(results.iter().filter(|won| **won).count(), 1);
    let kept: &[u8] = if results[0] { b"one" } else { b"two" };
    assert_eq!(std::fs::read(directory.join("a.zip")).unwrap(), kept);
    assert_eq!(std::fs::read_dir(&directory).unwrap().count(), 1);
    let _ = std::fs::remove_dir_all(state);
}

/// A server that answers one request as the engine would.
fn engine(status: &'static str, body: String) -> ((u16, String), std::thread::JoinHandle<String>) {
    let listener = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    let port = listener.local_addr().unwrap().port();
    let server = std::thread::spawn(move || {
        let (mut stream, _) = listener.accept().unwrap();
        let mut request = Vec::new();
        let mut chunk = [0u8; 1024];
        while !request.windows(4).any(|w| w == b"\r\n\r\n") {
            let read = stream.read(&mut chunk).unwrap();
            request.extend_from_slice(&chunk[..read]);
        }
        let answer = format!("HTTP/1.1 {status}\r\nConnection: close\r\n\r\n{body}");
        stream.write_all(answer.as_bytes()).unwrap();
        String::from_utf8(request).unwrap()
    });
    ((port, "token-value".to_string()), server)
}

#[test]
fn the_capture_takes_the_new_heap_file_and_publishes_the_bundle() {
    let state = temporary("capture");
    let directory = folder(&state).unwrap();
    let heap = directory.join("heap-7-100.heap.json");
    std::fs::write(&heap, r#"{"schema_version":1}"#).unwrap();
    let body = json!({"path": heap, "format": "heap-json-v1", "pid": 7, "size_bytes": 20});
    let (connection, server) = engine("200 OK", body.to_string());

    let report = capture(Some(connection), &state, Some(&memory()), 100);

    assert_eq!(report.outcome, "complete");
    let request = server.join().unwrap();
    assert!(request.starts_with("POST /api/debug/heap-dump HTTP/1.0\r\n"));
    assert!(request.contains("Authorization: Bearer token-value\r\n"));
    let path = PathBuf::from(report.path.unwrap());
    let found = entries(&std::fs::read(path).unwrap());
    assert_eq!(found[1].1, br#"{"schema_version":1}"#);
    // An older file, or one somewhere else, is not the answer to this request.
    assert!(published_heap(&heap, &state, 7, 101).is_none());
    assert!(published_heap(&heap, &state, 8, 100).is_none());
    assert!(published_heap(&state.join("heap-7-100.heap.json"), &state, 7, 100).is_none());
    let _ = std::fs::remove_dir_all(state);
}

#[test]
fn a_refusal_of_the_server_leaves_the_numbers_of_the_others() {
    let state = temporary("refused");
    let (connection, server) = engine("403 Forbidden", r#"{"detail":"x"}"#.to_string());

    let report = capture(Some(connection), &state, None, 100);

    server.join().unwrap();
    assert_eq!(report.outcome, "partial");
    assert_eq!(report.processes.server.reason, "refused");
    assert!(report.path.is_some());
    let _ = std::fs::remove_dir_all(state);
}

#[cfg(windows)]
#[test]
fn a_well_known_user_is_written_as_its_alias() {
    assert_eq!(acl::as_written("S-1-5-18").unwrap(), "SY");
}

/// A conditional entry lets somebody else in as well as a plain one does.
#[cfg(windows)]
#[test]
fn a_folder_with_a_conditional_entry_is_not_owner_only() {
    let state = temporary("conditional");
    let directory = folder(&state).unwrap();
    let mine = acl::user_sid().unwrap();
    let list = format!("D:P(A;OICI;FA;;;{mine})(XA;OICI;FA;;;WD;(Member_of {{SID(BA)}}))");
    acl::set(&directory, &list).unwrap();

    assert!(!owner_only(&directory).unwrap());
    assert!(folder(&state).is_err());

    restrict(&directory).unwrap();
    let _ = std::fs::remove_dir_all(state);
}

/// Nobody else can open the temporary file, not even before it is restricted.
#[test]
fn a_temporary_file_is_private_from_creation() {
    let state = temporary("private");
    let directory = folder(&state).unwrap();
    let path = directory.join("new.tmp");

    let file = create_private(&path).unwrap();

    assert!(owner_only(&path).unwrap());
    assert!(create_private(&path).is_err());
    drop(file);
    let _ = std::fs::remove_dir_all(state);
}
