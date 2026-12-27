//! El servicio de segundo plano (`mag service`), visto desde la ventana.
//!
//! Una carpeta de estado tiene un solo servidor a la vez. Con el servicio en
//! marcha la ventana no puede lanzar su motor, y tampoco puede usar el del
//! servicio: sus credenciales se entregaron una vez a quien lo arrancó y no están
//! en ningún sitio donde leerlas. Lo dice y ofrece pararlo.

use std::io::{Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpStream};
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use crate::motor::{Motor, HOST};

/// Lo que la página pide al shell cuando se pulsa su botón. Es una dirección de
/// la propia página que nunca se llega a abrir (`main.rs`).
pub const RUTA_PARAR: &str = "/parar-servicio";

const PLAZO: Duration = Duration::from_secs(5);
/// La respuesta de verdad son unos cientos de bytes.
const TOPE: u64 = 16_384;

/// ¿Hay un servicio en marcha sobre esta carpeta? Lo hay si lo dice su registro
/// y quien contesta en su puerto es esa misma instancia.
pub fn en_marcha(dir_estado: &Path) -> bool {
    let Ok(contenido) = std::fs::read_to_string(dir_estado.join("daemon.json")) else {
        return false;
    };
    let Ok(registro) = serde_json::from_str::<serde_json::Value>(&contenido) else {
        return false;
    };
    let instancia = registro.get("instance").and_then(|v| v.as_str());
    let puerto = registro
        .get("port")
        .and_then(|v| v.as_u64())
        .and_then(|p| u16::try_from(p).ok());
    match (instancia, puerto) {
        (Some(instancia), Some(puerto)) if !instancia.is_empty() => {
            instancia_en(puerto).as_deref() == Some(instancia)
        }
        _ => false,
    }
}

/// La instancia que publica quien contesta en ese puerto.
fn instancia_en(puerto: u16) -> Option<String> {
    let direccion = SocketAddr::from((Ipv4Addr::LOCALHOST, puerto));
    let mut flujo = TcpStream::connect_timeout(&direccion, Duration::from_secs(2)).ok()?;
    flujo.set_read_timeout(Some(PLAZO)).ok()?;
    flujo.set_write_timeout(Some(PLAZO)).ok()?;
    let peticion = format!(
        "GET /api/server_info HTTP/1.0\r\nHost: {HOST}:{puerto}\r\nConnection: close\r\n\r\n"
    );
    flujo.write_all(peticion.as_bytes()).ok()?;
    // El plazo es de toda la respuesta: el del flujo es de cada lectura.
    let inicio = Instant::now();
    let mut respuesta = Vec::new();
    let mut trozo = [0u8; 4096];
    while inicio.elapsed() < PLAZO && (respuesta.len() as u64) < TOPE {
        match flujo.read(&mut trozo) {
            Ok(0) => break,
            Ok(n) => respuesta.extend_from_slice(&trozo[..n]),
            Err(_) => return None,
        }
    }
    let texto = String::from_utf8_lossy(&respuesta);
    let (cabecera, cuerpo) = texto.split_once("\r\n\r\n")?;
    if cabecera.split(' ').nth(1) != Some("200") {
        return None;
    }
    let datos: serde_json::Value = serde_json::from_str(cuerpo).ok()?;
    Some(datos.get("daemon_instance")?.as_str()?.to_string())
}

/// `mag service stop`, con el mismo programa que lanza el motor. El error es lo
/// que el comando dijo.
pub fn parar(motor: &Motor) -> Result<(), String> {
    let mut orden = Command::new(&motor.python);
    orden
        .args(["-m", "multiagentg.presentation.cli", "service", "stop"])
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::null());
    if let Some(repo) = &motor.repo {
        orden.current_dir(repo);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        orden.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    let salida = orden
        .output()
        .map_err(|e| format!("no se pudo lanzar «{}»: {e}", motor.python))?;
    if salida.status.success() {
        return Ok(());
    }
    let dicho = String::from_utf8_lossy(&salida.stderr);
    let ultima = dicho.lines().rev().find(|linea| !linea.trim().is_empty());
    Err(ultima.unwrap_or("sin explicación").trim().to_string())
}

#[cfg(test)]
mod pruebas {
    use super::*;
    use std::net::TcpListener;
    use std::path::PathBuf;

    const INSTANCIA: &str = "0e4e2f8e-5a0f-4a53-9b5e-3f1f6d1f0a11";

    fn carpeta(nombre: &str) -> PathBuf {
        let ruta =
            std::env::temp_dir().join(format!("mag-servicio-{nombre}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&ruta);
        std::fs::create_dir_all(&ruta).unwrap();
        ruta
    }

    fn que_publica(instancia: &str) -> u16 {
        let cuerpo = format!("{{\"title\":\"x\",\"daemon_instance\":\"{instancia}\"}}");
        let respuesta = format!(
            "HTTP/1.1 200 OK\r\nContent-Length: {}\r\n\r\n{cuerpo}",
            cuerpo.len()
        );
        let oyente = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let puerto = oyente.local_addr().unwrap().port();
        std::thread::spawn(move || {
            if let Ok((mut flujo, _)) = oyente.accept() {
                let mut buffer = [0u8; 512];
                let _ = flujo.read(&mut buffer);
                let _ = flujo.write_all(respuesta.as_bytes());
            }
        });
        puerto
    }

    fn registrar(dir: &Path, puerto: u16) {
        std::fs::write(
            dir.join("daemon.json"),
            format!("{{\"version\":1,\"instance\":\"{INSTANCIA}\",\"port\":{puerto}}}"),
        )
        .unwrap();
    }

    #[test]
    fn el_servicio_registrado_que_contesta_esta_en_marcha() {
        let dir = carpeta("en-marcha");
        registrar(&dir, que_publica(INSTANCIA));
        assert!(en_marcha(&dir));
    }

    #[test]
    fn otro_servidor_en_su_puerto_no_es_el_servicio() {
        let dir = carpeta("otro");
        // Un `mag server` corriente publica la instancia vacía.
        for ajena in ["", "ffffffff-5a0f-4a53-9b5e-3f1f6d1f0a11"] {
            registrar(&dir, que_publica(ajena));
            assert!(!en_marcha(&dir));
        }
    }

    #[test]
    fn sin_registro_o_con_uno_roto_no_hay_servicio() {
        let dir = carpeta("sin-registro");
        assert!(!en_marcha(&dir));
        for roto in [
            "{",
            "[]",
            "{\"instance\":\"\",\"port\":1}",
            "{\"port\":70000}",
        ] {
            std::fs::write(dir.join("daemon.json"), roto).unwrap();
            assert!(!en_marcha(&dir));
        }
    }

    #[test]
    fn un_servicio_que_ya_no_contesta_no_esta_en_marcha() {
        let dir = carpeta("callado");
        registrar(&dir, crate::motor::puerto_libre().unwrap());
        assert!(!en_marcha(&dir));
    }

    #[test]
    fn un_motor_que_no_existe_se_dice() {
        let motor = Motor {
            python: "un-python-que-no-existe".into(),
            repo: None,
        };
        assert!(parar(&motor)
            .unwrap_err()
            .contains("un-python-que-no-existe"));
    }
}
