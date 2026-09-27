//! Ventana única MultiAgentG: sidecar Python + ciclo de vida.
//!
//! Patrón de ExternalAgent desktop, implementación propia: protocolo start/ready/stop del
//! sidecar, NO_PROXY loopback, logs por arranque y matar todo al cerrar.
//! La UI es la canvas compilada (frontendDist); el motor es `mag server`
//! como hijo sin ventanas (CREATE_NO_WINDOW).

use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use tauri::{Manager, WindowEvent};

const LISTO_TIMEOUT_SEGS: u64 = 180;

struct Estado {
    hijo: Option<Child>,
    dir_logs: PathBuf,
}

fn dir_estado() -> PathBuf {
    let base = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .or_else(|| std::env::var_os("USERPROFILE").map(PathBuf::from))
        .unwrap_or_else(|| PathBuf::from("."));
    base.join("MultiAgentG")
}

fn bitacora(dir_logs: &Path, ambito: &str, mensaje: &str) {
    if let Ok(mut f) = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(dir_logs.join(format!("{ambito}.log")))
    {
        let _ = writeln!(f, "{mensaje}");
    }
}

fn sondea(host: &str, puerto: u16) -> bool {
    let direccion = format!("{host}:{puerto}");
    match direccion.parse() {
        Ok(s) => std::net::TcpStream::connect_timeout(&s, Duration::from_secs(3)).is_ok(),
        Err(_) => false,
    }
}

fn esperar_listo(host: &str, puerto: u16) -> bool {
    let inicio = std::time::Instant::now();
    while inicio.elapsed() < Duration::from_secs(LISTO_TIMEOUT_SEGS) {
        if sondea(host, puerto) {
            return true;
        }
        std::thread::sleep(Duration::from_secs(2));
    }
    false
}

fn matar(hijo: &mut Option<Child>, dir_logs: &Path) {
    if let Some(mut p) = hijo.take() {
        bitacora(dir_logs, "shell", "cerrando sidecar");
        let _ = p.kill();
        let _ = p.wait();
    }
}

fn lanzar_sidecar(
    python: &str,
    args: &[&str],
    envs: &[(String, String)],
) -> std::io::Result<Child> {
    let mut cmd = Command::new(python);
    cmd.args(args);
    for (k, v) in envs {
        cmd.env(k, v);
    }
    cmd.stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x08000000); // CREATE_NO_WINDOW
    }
    cmd.spawn()
}

fn main() {
    let dir_logs = dir_estado().join("logs").join("tauri");
    let _ = std::fs::create_dir_all(&dir_logs);
    bitacora(&dir_logs, "shell", "arranque ventana única");
    let estado = Arc::new(Mutex::new(Estado {
        hijo: None,
        dir_logs: dir_logs.clone(),
    }));

    tauri::Builder::default()
        .setup({
            let estado = estado.clone();
            move |app| {
                let puerto: u16 = 8082;
                let _ventana = app.get_webview_window("principal").unwrap();
                let python =
                    std::env::var("MAG_TAURI_PYTHON").unwrap_or_else(|_| "python".to_string());
                if let Ok(repo) = std::env::var("MAG_TAURI_REPO") {
                    if !repo.is_empty() {
                        let _ = std::env::set_current_dir(&repo);
                    }
                }
                // Sin proxy para loopback (como el sidecar de ExternalAgent).
                for clave in ["NO_PROXY", "no_proxy"] {
                    let actual = std::env::var(clave).unwrap_or_default();
                    let mut partes: Vec<&str> = actual
                        .split(',')
                        .map(str::trim)
                        .filter(|s| !s.is_empty())
                        .collect();
                    for h in ["127.0.0.1", "localhost", "::1"] {
                        if !partes.contains(&h) {
                            partes.push(h);
                        }
                    }
                    std::env::set_var(clave, partes.join(","));
                }
                match lanzar_sidecar(
                    &python,
                    &[
                        "-m",
                        "multiagentg.presentation.cli",
                        "server",
                        "--port",
                        "8082",
                    ],
                    &[],
                ) {
                    Ok(hijo) => {
                        estado.lock().unwrap().hijo = Some(hijo);
                        bitacora(&dir_logs, "shell", "sidecar lanzado");
                        let dir2 = dir_logs.clone();
                        std::thread::spawn(move || {
                            if esperar_listo("127.0.0.1", puerto) {
                                bitacora(&dir2, "shell", "sidecar ready");
                            } else {
                                bitacora(&dir2, "shell", "sidecar sin ready (timeout)");
                            }
                        });
                    }
                    Err(e) => {
                        bitacora(&dir_logs, "shell", &format!("sidecar falló: {e}"));
                    }
                }
                Ok(())
            }
        })
        .on_window_event({
            let estado = estado.clone();
            move |ventana, evento| {
                if matches!(evento, WindowEvent::Destroyed) && ventana.label() == "principal" {
                    let mut g = estado.lock().unwrap();
                    let dir = g.dir_logs.clone();
                    matar(&mut g.hijo, &dir);
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("error al correr MultiAgentG");
}
