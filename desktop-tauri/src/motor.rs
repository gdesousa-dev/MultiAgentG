//! El motor: dónde está, cómo se lanza y cómo se sabe que está listo.
//!
//! El motor es `mag server` como proceso hijo sin ventana. El shell le elige un
//! puerto libre y un token aleatorio, y entrega ese token solo a la ventana
//! (script de inicialización) y al hijo (entorno): nunca va en un fichero, en
//! la línea de órdenes ni en el HTML que sirve el servidor.

use std::fs::{File, OpenOptions};
use std::io::{Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

pub const HOST: &str = "127.0.0.1";

/// Cuánto se espera a que el motor responda antes de dar el arranque por
/// fallido. Medido el 2026-10-05: unos 15 s en el equipo del dueño.
pub const LISTO_TIMEOUT_SEGS: u64 = 180;

/// Clave con la que las pantallas propias del canvas buscan el token.
const CLAVE_TOKEN_PANTALLAS: &str = "mag-brain-token";

/// Dónde está el motor: el intérprete de Python y, si hace falta, la carpeta
/// desde la que se lanza.
#[derive(Debug, PartialEq, Eq)]
pub struct Motor {
    pub python: String,
    pub repo: Option<PathBuf>,
}

/// La carpeta de estado, la misma que usa `mag` (`doctor.default_state_dir`):
/// `MULTIAGENTG_HOME` o `~\.multiagentg`. Ahí van los registros del shell y el
/// `app.json` que escribe el instalador.
pub fn dir_estado() -> PathBuf {
    dir_estado_con(&|clave| std::env::var_os(clave))
}

fn dir_estado_con(entorno: &dyn Fn(&str) -> Option<std::ffi::OsString>) -> PathBuf {
    if let Some(propia) = entorno("MULTIAGENTG_HOME").filter(|v| !v.is_empty()) {
        return PathBuf::from(propia);
    }
    let perfil = entorno("USERPROFILE")
        .or_else(|| entorno("HOME"))
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."));
    perfil.join(".multiagentg")
}

/// Resuelve el motor. Orden: variables `MAG_TAURI_PYTHON` y `MAG_TAURI_REPO`
/// (para desarrollo), después `app.json` en la carpeta de estado (lo escribe el
/// instalador) y, por último, `python` del `PATH`.
pub fn resolver_motor(dir_estado: &Path, entorno: &dyn Fn(&str) -> Option<String>) -> Motor {
    let fichero = leer_app_json(&dir_estado.join("app.json"));
    let no_vacio = |valor: Option<String>| valor.filter(|v| !v.trim().is_empty());

    let python = no_vacio(entorno("MAG_TAURI_PYTHON"))
        .or_else(|| fichero.as_ref().and_then(|f| no_vacio(texto(f, "python"))))
        .unwrap_or_else(|| "python".to_string());
    let repo = no_vacio(entorno("MAG_TAURI_REPO"))
        .or_else(|| fichero.as_ref().and_then(|f| no_vacio(texto(f, "repo"))))
        .map(PathBuf::from);
    Motor { python, repo }
}

fn leer_app_json(ruta: &Path) -> Option<serde_json::Value> {
    let contenido = std::fs::read_to_string(ruta).ok()?;
    serde_json::from_str(contenido.trim_start_matches('\u{feff}')).ok()
}

fn texto(valor: &serde_json::Value, clave: &str) -> Option<String> {
    valor.get(clave)?.as_str().map(str::to_string)
}

/// 32 bytes del sistema operativo en hexadecimal (64 caracteres).
pub fn token_aleatorio() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).map_err(|e| format!("sin aleatoriedad del sistema: {e}"))?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}

/// Un puerto de loopback libre. Hay una ventana entre soltarlo y que el motor
/// lo abra; si otro proceso lo toma, el motor falla al arrancar y el shell lo
/// dice en su pantalla de error.
pub fn puerto_libre() -> std::io::Result<u16> {
    let oyente = TcpListener::bind((Ipv4Addr::LOCALHOST, 0))?;
    Ok(oyente.local_addr()?.port())
}

/// El script que corre el webview antes que la página. Solo actúa en el origen
/// del motor: la ventana puede navegar a otros sitios y el token no debe
/// llegar a ninguno.
pub fn script_de_inicio(token: &str, origen: &str) -> String {
    let token = serde_json::to_string(token).unwrap_or_else(|_| "\"\"".to_string());
    let origen = serde_json::to_string(origen).unwrap_or_else(|_| "\"\"".to_string());
    format!(
        "(function () {{\n\
         try {{\n\
         if (window.location.origin !== {origen}) return;\n\
         window.__AGENT_CANVAS_SESSION_API_KEY__ = {token};\n\
         window.__AGENT_CANVAS_DO_NOT_TRACK__ = true;\n\
         window.sessionStorage.setItem(\"{CLAVE_TOKEN_PANTALLAS}\", {token});\n\
         }} catch (e) {{}}\n\
         }})();"
    )
}

/// ¿Responde el motor con un 200 en `/api/server_info`?
pub fn responde(puerto: u16) -> bool {
    let direccion = SocketAddr::from((Ipv4Addr::LOCALHOST, puerto));
    let Ok(mut flujo) = TcpStream::connect_timeout(&direccion, Duration::from_secs(2)) else {
        return false;
    };
    let _ = flujo.set_read_timeout(Some(Duration::from_secs(3)));
    let _ = flujo.set_write_timeout(Some(Duration::from_secs(3)));
    let peticion = format!(
        "GET /api/server_info HTTP/1.1\r\nHost: {HOST}:{puerto}\r\nConnection: close\r\n\r\n"
    );
    if flujo.write_all(peticion.as_bytes()).is_err() {
        return false;
    }
    let mut inicio = [0u8; 16];
    let mut leidos = 0;
    while leidos < inicio.len() {
        match flujo.read(&mut inicio[leidos..]) {
            Ok(0) | Err(_) => break,
            Ok(n) => leidos += n,
        }
    }
    let linea = String::from_utf8_lossy(&inicio[..leidos]);
    linea.starts_with("HTTP/1.1 200") || linea.starts_with("HTTP/1.0 200")
}

/// Cómo acabó la espera del arranque.
#[derive(Debug, PartialEq, Eq)]
pub enum Espera {
    Listo,
    Murio(Option<i32>),
    SinRespuesta,
}

/// «código 3» o, si el sistema no dio ninguno, «sin código de salida».
pub fn describir_salida(codigo: Option<i32>) -> String {
    match codigo {
        Some(c) => format!("código {c}"),
        None => "sin código de salida".to_string(),
    }
}

/// Espera a que el motor responda, a que muera o a que se acabe el plazo.
pub fn esperar_listo(hijo: &mut Child, puerto: u16, plazo: Duration) -> Espera {
    let inicio = Instant::now();
    while inicio.elapsed() < plazo {
        if let Ok(Some(estado)) = hijo.try_wait() {
            return Espera::Murio(estado.code());
        }
        if responde(puerto) {
            return Espera::Listo;
        }
        std::thread::sleep(Duration::from_millis(500));
    }
    Espera::SinRespuesta
}

/// Lanza `mag server` sin ventana, con el token en el entorno del hijo y su
/// salida en `registro`.
pub fn lanzar(motor: &Motor, puerto: u16, token: &str, registro: &Path) -> std::io::Result<Child> {
    let salida: File = OpenOptions::new()
        .create(true)
        .append(true)
        .open(registro)?;
    let errores = salida.try_clone()?;
    let mut orden = Command::new(&motor.python);
    orden
        .args([
            "-m",
            "multiagentg.presentation.cli",
            "server",
            "--port",
            &puerto.to_string(),
        ])
        .env("MAG_AUTH_TOKEN", token)
        .env("DO_NOT_TRACK", "1")
        .env("PYTHONUTF8", "1")
        .env("PYTHONUNBUFFERED", "1")
        .env(
            "NO_PROXY",
            sin_proxy_en_loopback(std::env::var("NO_PROXY").ok()),
        )
        .env(
            "no_proxy",
            sin_proxy_en_loopback(std::env::var("no_proxy").ok()),
        )
        .stdin(Stdio::null())
        .stdout(Stdio::from(salida))
        .stderr(Stdio::from(errores));
    if let Some(repo) = &motor.repo {
        orden.current_dir(repo);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        orden.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    orden.spawn()
}

/// `NO_PROXY` con el loopback añadido, sin repetir lo que ya estaba.
pub fn sin_proxy_en_loopback(actual: Option<String>) -> String {
    let actual = actual.unwrap_or_default();
    let mut partes: Vec<&str> = actual
        .split(',')
        .map(str::trim)
        .filter(|parte| !parte.is_empty())
        .collect();
    for host in [HOST, "localhost", "::1"] {
        if !partes.contains(&host) {
            partes.push(host);
        }
    }
    partes.join(",")
}

#[cfg(test)]
mod pruebas {
    use super::*;
    use std::collections::HashMap;
    use std::net::TcpListener;

    fn entorno(pares: &[(&str, &str)]) -> impl Fn(&str) -> Option<String> {
        let mapa: HashMap<String, String> = pares
            .iter()
            .map(|(k, v)| (k.to_string(), v.to_string()))
            .collect();
        move |clave| mapa.get(clave).cloned()
    }

    fn carpeta_temporal(nombre: &str) -> PathBuf {
        let ruta =
            std::env::temp_dir().join(format!("mag-desktop-{nombre}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&ruta);
        std::fs::create_dir_all(&ruta).unwrap();
        ruta
    }

    #[test]
    fn la_carpeta_de_estado_es_la_de_mag() {
        use std::ffi::OsString;
        let con = |pares: &'static [(&'static str, &'static str)]| {
            move |clave: &str| {
                pares
                    .iter()
                    .find(|(k, _)| *k == clave)
                    .map(|(_, v)| OsString::from(v))
            }
        };
        assert_eq!(
            dir_estado_con(&con(&[("USERPROFILE", r"C:\Users\ana")])),
            PathBuf::from(r"C:\Users\ana").join(".multiagentg")
        );
        assert_eq!(
            dir_estado_con(&con(&[
                ("USERPROFILE", r"C:\Users\ana"),
                ("MULTIAGENTG_HOME", r"D:\datos")
            ])),
            PathBuf::from(r"D:\datos")
        );
    }

    #[test]
    fn sin_nada_el_motor_es_python_del_path() {
        let dir = carpeta_temporal("sin-nada");
        let motor = resolver_motor(&dir, &entorno(&[]));
        assert_eq!(
            motor,
            Motor {
                python: "python".into(),
                repo: None
            }
        );
    }

    #[test]
    fn app_json_dice_donde_esta_el_motor() {
        let dir = carpeta_temporal("app-json");
        std::fs::write(
            dir.join("app.json"),
            r#"{"python": "C:\\mag\\.venv\\Scripts\\python.exe", "repo": "C:\\mag"}"#,
        )
        .unwrap();
        let motor = resolver_motor(&dir, &entorno(&[]));
        assert_eq!(motor.python, r"C:\mag\.venv\Scripts\python.exe");
        assert_eq!(motor.repo, Some(PathBuf::from(r"C:\mag")));
    }

    #[test]
    fn app_json_con_bom_se_lee() {
        let dir = carpeta_temporal("bom");
        std::fs::write(dir.join("app.json"), "\u{feff}{\"python\": \"py\"}").unwrap();
        assert_eq!(resolver_motor(&dir, &entorno(&[])).python, "py");
    }

    #[test]
    fn el_entorno_manda_sobre_app_json() {
        let dir = carpeta_temporal("entorno");
        std::fs::write(dir.join("app.json"), r#"{"python": "del-fichero"}"#).unwrap();
        let motor = resolver_motor(&dir, &entorno(&[("MAG_TAURI_PYTHON", "del-entorno")]));
        assert_eq!(motor.python, "del-entorno");
    }

    #[test]
    fn un_app_json_roto_o_con_vacios_no_impide_arrancar() {
        let dir = carpeta_temporal("roto");
        std::fs::write(dir.join("app.json"), "{no es json").unwrap();
        assert_eq!(resolver_motor(&dir, &entorno(&[])).python, "python");
        std::fs::write(dir.join("app.json"), r#"{"python": "  ", "repo": ""}"#).unwrap();
        let motor = resolver_motor(&dir, &entorno(&[]));
        assert_eq!(motor.python, "python");
        assert_eq!(motor.repo, None);
    }

    #[test]
    fn el_token_son_64_hexadecimales_y_no_se_repite() {
        let uno = token_aleatorio().unwrap();
        let otro = token_aleatorio().unwrap();
        assert_eq!(uno.len(), 64);
        assert!(uno.chars().all(|c| c.is_ascii_hexdigit()));
        assert_ne!(uno, otro);
    }

    #[test]
    fn el_puerto_libre_se_puede_abrir() {
        let puerto = puerto_libre().unwrap();
        assert_ne!(puerto, 0);
        TcpListener::bind((Ipv4Addr::LOCALHOST, puerto)).unwrap();
    }

    #[test]
    fn el_script_de_inicio_solo_actua_en_el_origen_del_motor() {
        let script = script_de_inicio("abc123", "http://127.0.0.1:5000");
        let guarda = script.find("window.location.origin !== \"http://127.0.0.1:5000\"");
        let clave = script.find("__AGENT_CANVAS_SESSION_API_KEY__");
        assert!(guarda.is_some() && clave.is_some());
        assert!(
            guarda < clave,
            "la comprobación del origen va antes de la clave"
        );
        assert!(script.contains("__AGENT_CANVAS_DO_NOT_TRACK__ = true"));
        assert!(script.contains("sessionStorage.setItem(\"mag-brain-token\", \"abc123\")"));
    }

    #[test]
    fn el_script_de_inicio_escapa_lo_que_no_es_seguro() {
        let script = script_de_inicio("a\"b\\c</script>", "http://127.0.0.1:1");
        assert!(script.contains(r#""a\"b\\c</script>""#));
    }

    /// Un servidor mínimo que contesta una vez con `respuesta`.
    fn servidor_de_una_respuesta(respuesta: &'static str) -> u16 {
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

    #[test]
    fn responde_con_un_200() {
        let puerto = servidor_de_una_respuesta("HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}");
        assert!(responde(puerto));
    }

    #[test]
    fn un_500_no_cuenta_como_listo() {
        let puerto = servidor_de_una_respuesta("HTTP/1.1 500 Error\r\nContent-Length: 0\r\n\r\n");
        assert!(!responde(puerto));
    }

    #[test]
    fn un_puerto_cerrado_no_responde() {
        let puerto = puerto_libre().unwrap();
        assert!(!responde(puerto));
    }

    #[test]
    fn la_salida_del_motor_se_cuenta_en_castellano() {
        assert_eq!(describir_salida(Some(1)), "código 1");
        assert_eq!(describir_salida(None), "sin código de salida");
    }

    #[test]
    fn el_loopback_se_anade_a_no_proxy_sin_repetirse() {
        assert_eq!(sin_proxy_en_loopback(None), "127.0.0.1,localhost,::1");
        assert_eq!(
            sin_proxy_en_loopback(Some("corp.local, localhost".into())),
            "corp.local,localhost,127.0.0.1,::1"
        );
    }

    #[test]
    fn un_hijo_que_muere_se_detecta_antes_del_plazo() {
        let python = if cfg!(windows) { "cmd" } else { "sh" };
        let args: &[&str] = if cfg!(windows) {
            &["/C", "exit 3"]
        } else {
            &["-c", "exit 3"]
        };
        let mut hijo = Command::new(python).args(args).spawn().unwrap();
        let puerto = puerto_libre().unwrap();
        let espera = esperar_listo(&mut hijo, puerto, Duration::from_secs(20));
        assert_eq!(espera, Espera::Murio(Some(3)));
    }

    #[test]
    fn sin_respuesta_se_acaba_el_plazo() {
        let python = if cfg!(windows) { "cmd" } else { "sh" };
        let args: &[&str] = if cfg!(windows) {
            &["/C", "ping -n 30 127.0.0.1 >NUL"]
        } else {
            &["-c", "sleep 30"]
        };
        let mut hijo = Command::new(python).args(args).spawn().unwrap();
        let puerto = puerto_libre().unwrap();
        let espera = esperar_listo(&mut hijo, puerto, Duration::from_secs(2));
        let _ = hijo.kill();
        let _ = hijo.wait();
        assert_eq!(espera, Espera::SinRespuesta);
    }
}
