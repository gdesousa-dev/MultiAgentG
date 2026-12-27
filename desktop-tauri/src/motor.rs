//! El motor: dónde está, cómo se lanza y cómo se sabe que está listo.
//!
//! El motor es `mag server` como proceso hijo sin ventana. El shell le elige un
//! puerto libre y dos credenciales aleatorias —el token de sesión y la de
//! aprobación— y las entrega por el canal privado: una tubería en la entrada
//! estándar del hijo (P-075). El token de sesión llega además a la ventana
//! (script de inicialización); ninguna de las dos viaja por un fichero, por la
//! línea de órdenes, por el entorno del hijo ni por lo que el servidor imprime.

use std::fs::{File, OpenOptions};
use std::io::{Read, Seek, SeekFrom, Write};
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
/// del motor: la ventana puede navegar a otros sitios y las credenciales no
/// deben llegar a ninguno.
///
/// P-075: `session` es el token general, que abre todo; `approval` es la
/// credencial de aprobación, distinta y de alcance mínimo —solo la bandeja de
/// confirmaciones y los modos—, así que lo que la página guarda para aprobar no
/// es lo que la página guarda para hablar con el agente.
pub fn script_de_inicio(session: &str, approval: &str, origen: &str) -> String {
    let session = serde_json::to_string(session).unwrap_or_else(|_| "\"\"".to_string());
    let approval = serde_json::to_string(approval).unwrap_or_else(|_| "\"\"".to_string());
    let origen = serde_json::to_string(origen).unwrap_or_else(|_| "\"\"".to_string());
    format!(
        "(function () {{\n\
         try {{\n\
         if (window.location.origin !== {origen}) return;\n\
         window.__AGENT_CANVAS_SESSION_API_KEY__ = {session};\n\
         window.__AGENT_CANVAS_APPROVAL_KEY__ = {approval};\n\
         window.__AGENT_CANVAS_DO_NOT_TRACK__ = true;\n\
         window.sessionStorage.setItem(\"{CLAVE_TOKEN_PANTALLAS}\", {session});\n\
         }} catch (e) {{}}\n\
         }})();"
    )
}

const PLAZO_RESPUESTA: Duration = Duration::from_secs(5);
/// La respuesta de verdad son unos cientos de bytes.
const TOPE_RESPUESTA: u64 = 16_384;

/// Lo que publica en `/api/server_info` quien contesta en ese puerto, si
/// contesta un 200 con JSON.
pub fn server_info(puerto: u16) -> Option<serde_json::Value> {
    let direccion = SocketAddr::from((Ipv4Addr::LOCALHOST, puerto));
    let mut flujo = TcpStream::connect_timeout(&direccion, Duration::from_secs(2)).ok()?;
    flujo.set_read_timeout(Some(PLAZO_RESPUESTA)).ok()?;
    flujo.set_write_timeout(Some(PLAZO_RESPUESTA)).ok()?;
    let peticion = format!(
        "GET /api/server_info HTTP/1.0\r\nHost: {HOST}:{puerto}\r\nConnection: close\r\n\r\n"
    );
    flujo.write_all(peticion.as_bytes()).ok()?;
    // El plazo es de toda la respuesta: el del flujo es de cada lectura.
    let inicio = Instant::now();
    let mut respuesta = Vec::new();
    let mut trozo = [0u8; 4096];
    while inicio.elapsed() < PLAZO_RESPUESTA && (respuesta.len() as u64) < TOPE_RESPUESTA {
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
    serde_json::from_str(cuerpo).ok()
}

/// ¿Quien contesta en el puerto es el motor de este arranque? Lo es si publica
/// la prueba que solo ese hijo recibió.
pub fn responde(puerto: u16, prueba: &str) -> bool {
    server_info(puerto)
        .and_then(|datos| Some(datos.get("launch_proof")?.as_str()? == prueba))
        .unwrap_or(false)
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

/// Lo que el motor dijo antes de cerrarse: la última línea `Error: …` que dejó en
/// su registro a partir de `desde`, que es donde empezó este arranque.
pub fn motivo_del_cierre(registro: &Path, desde: u64) -> Option<String> {
    let mut fichero = File::open(registro).ok()?;
    fichero.seek(SeekFrom::Start(desde)).ok()?;
    let mut contenido = Vec::new();
    fichero.take(1_000_000).read_to_end(&mut contenido).ok()?;
    let texto = String::from_utf8_lossy(&contenido);
    let linea = texto
        .lines()
        .rev()
        .find_map(|l| l.trim().strip_prefix("Error: "))?;
    Some(
        linea
            .chars()
            .filter(|c| !c.is_control())
            .take(500)
            .collect(),
    )
}

/// Espera a que el motor responda, a que muera o a que se acabe el plazo. Solo
/// está listo si, además de contestar con su prueba, sigue vivo.
pub fn esperar_listo(hijo: &mut Child, puerto: u16, prueba: &str, plazo: Duration) -> Espera {
    let inicio = Instant::now();
    while inicio.elapsed() < plazo {
        if let Ok(Some(estado)) = hijo.try_wait() {
            return Espera::Murio(estado.code());
        }
        if responde(puerto, prueba) {
            return match hijo.try_wait() {
                Ok(Some(estado)) => Espera::Murio(estado.code()),
                _ => Espera::Listo,
            };
        }
        std::thread::sleep(Duration::from_millis(500));
    }
    Espera::SinRespuesta
}

/// Lanza `mag server` sin ventana, con el token y la credencial de aprobación
/// en el canal privado (una tubería en su entrada estándar) y su salida en
/// `registro`.
///
/// P-075: la decisión del dueño de 2026-11-07 saca el token de sesión del disco,
/// del entorno, de argv, de los scripts visibles de la página y de los
/// registros. Lo que queda es este canal: el hijo nace con una tubería en su
/// entrada estándar, aquí se escribe el marco (`mag-canal-v1 {"token":…,
/// "approval":…}`) y se cierra. El servidor lo lee una sola vez al arrancar y el
/// canal deja de existir, así que no hay nada que leer después ni por otro
/// proceso.
///
/// En Windows y en Linux la primitiva es la misma —`Stdio::piped()`, una tubería
/// anónima cuyo extremo de escritura se entrega al padre— porque el descriptor
/// no viaja por argv ni por el entorno: es el que todo proceso ya tiene.
pub fn lanzar(
    motor: &Motor,
    puerto: u16,
    token: &str,
    aprobacion: &str,
    prueba: &str,
    registro: &Path,
) -> std::io::Result<Child> {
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
        .env("DO_NOT_TRACK", "1")
        .env("PYTHONUTF8", "1")
        .env("PYTHONUNBUFFERED", "1")
        // No es una credencial: el motor la publica, y así se sabe que quien
        // contesta en el puerto es este hijo.
        .env("MAG_LAUNCH_PROOF", prueba)
        .env(
            "NO_PROXY",
            sin_proxy_en_loopback(std::env::var("NO_PROXY").ok()),
        )
        .env(
            "no_proxy",
            sin_proxy_en_loopback(std::env::var("no_proxy").ok()),
        )
        .stdin(Stdio::piped())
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
    let mut hijo = orden.spawn()?;
    if let Some(canal) = hijo.stdin.take() {
        // El marco se escribe antes de esperar al motor: si la escritura
        // fallara, el hijo se quedaría sin token y habría que decirlo, no
        // colgarse en la espera.
        if let Err(e) = escribir_marco(canal, token, aprobacion) {
            let _ = hijo.kill();
            let _ = hijo.wait();
            return Err(e);
        }
    }
    Ok(hijo)
}

/// El marco del canal privado, tal como lo lee `infrastructure/canal_token.py`.
pub fn marco_del_canal(token: &str, aprobacion: &str) -> String {
    let token = serde_json::to_string(token).unwrap_or_else(|_| "\"\"".to_string());
    let aprobacion = serde_json::to_string(aprobacion).unwrap_or_else(|_| "\"\"".to_string());
    format!("mag-canal-v1 {{\"token\":{token},\"approval\":{aprobacion}}}\n")
}

/// Escribe el marco y cierra el canal: lo efímero es el cierre.
fn escribir_marco<W: std::io::Write>(
    mut canal: W,
    token: &str,
    aprobacion: &str,
) -> std::io::Result<()> {
    canal.write_all(marco_del_canal(token, aprobacion).as_bytes())?;
    canal.flush()?;
    drop(canal);
    Ok(())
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
        let script = script_de_inicio("abc123", "aprobacion-x", "http://127.0.0.1:5000");
        let guarda = script.find("window.location.origin !== \"http://127.0.0.1:5000\"");
        let clave = script.find("__AGENT_CANVAS_SESSION_API_KEY__");
        assert!(guarda.is_some() && clave.is_some());
        assert!(
            guarda < clave,
            "la comprobación del origen va antes de la clave"
        );
        assert!(script.contains("__AGENT_CANVAS_DO_NOT_TRACK__ = true"));
        assert!(script.contains("sessionStorage.setItem(\"mag-brain-token\", \"abc123\")"));
        // P-075: la credencial de aprobación es otra y va aparte.
        assert!(script.contains("__AGENT_CANVAS_APPROVAL_KEY__ = \"aprobacion-x\""));
    }

    #[test]
    fn el_script_de_inicio_escapa_lo_que_no_es_seguro() {
        let script = script_de_inicio("a\"b\\c</script>", "p\"q", "http://127.0.0.1:1");
        assert!(script.contains(r#""a\"b\\c</script>""#));
        assert!(script.contains(r#""p\"q""#));
    }

    #[test]
    fn el_marco_del_canal_lleva_las_dos_credenciales() {
        // Tal como lo lee `infrastructure/canal_token.py`: una línea, marcada,
        // con el token de sesión y la credencial de aprobación.
        let marco = marco_del_canal("sesion", "aprobacion");
        assert_eq!(
            marco,
            "mag-canal-v1 {\"token\":\"sesion\",\"approval\":\"aprobacion\"}\n"
        );
    }

    #[test]
    fn el_marco_del_canal_escapa_las_comillas() {
        let marco = marco_del_canal("a\"b", "c\\d");
        assert_eq!(
            marco,
            "mag-canal-v1 {\"token\":\"a\\\"b\",\"approval\":\"c\\\\d\"}\n"
        );
    }

    #[test]
    fn el_marco_se_escribe_y_el_canal_se_cierra() {
        // Lo que ve el hijo: el marco entero, y nada más (el cierre es el fin
        // del canal, no una tubería que queda abierta).
        let mut destino: Vec<u8> = Vec::new();
        escribir_marco(&mut destino, "sesion", "aprobacion").unwrap();
        assert_eq!(destino, marco_del_canal("sesion", "aprobacion").as_bytes());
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

    const PRUEBA: &str = "la-de-este-arranque";

    const CON_LA_PRUEBA: &str = "HTTP/1.1 200 OK\r\n\r\n{\"launch_proof\":\"la-de-este-arranque\"}";

    #[test]
    fn responde_quien_publica_la_prueba_de_este_arranque() {
        let puerto = servidor_de_una_respuesta(CON_LA_PRUEBA);
        assert!(responde(puerto, PRUEBA));
    }

    #[test]
    fn un_200_sin_esa_prueba_no_cuenta_como_listo() {
        for ajena in [
            "HTTP/1.1 200 OK\r\n\r\n{}",
            "HTTP/1.1 200 OK\r\n\r\n{\"launch_proof\":\"de-otro\"}",
            "HTTP/1.1 200 OK\r\n\r\nok",
        ] {
            assert!(!responde(servidor_de_una_respuesta(ajena), PRUEBA));
        }
    }

    #[test]
    fn un_500_no_cuenta_como_listo() {
        let puerto = servidor_de_una_respuesta(
            "HTTP/1.1 500 Error\r\n\r\n{\"launch_proof\":\"la-de-este-arranque\"}",
        );
        assert!(!responde(puerto, PRUEBA));
    }

    #[test]
    fn un_puerto_cerrado_no_responde() {
        let puerto = puerto_libre().unwrap();
        assert!(!responde(puerto, PRUEBA));
    }

    #[test]
    fn un_hijo_que_muere_mientras_se_pregunta_no_esta_listo() {
        let (programa, args): (&str, &[&str]) = if cfg!(windows) {
            ("cmd", &["/C", "ping -n 2 127.0.0.1 >NUL"])
        } else {
            ("sh", &["-c", "sleep 1"])
        };
        let oyente = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let puerto = oyente.local_addr().unwrap().port();
        std::thread::spawn(move || {
            if let Ok((mut flujo, _)) = oyente.accept() {
                let mut buffer = [0u8; 512];
                let _ = flujo.read(&mut buffer);
                std::thread::sleep(Duration::from_millis(2500));
                let _ = flujo.write_all(CON_LA_PRUEBA.as_bytes());
            }
        });
        let mut hijo = Command::new(programa).args(args).spawn().unwrap();
        let espera = esperar_listo(&mut hijo, puerto, PRUEBA, Duration::from_secs(20));
        assert_eq!(espera, Espera::Murio(Some(0)));
    }

    #[test]
    fn la_salida_del_motor_se_cuenta_en_castellano() {
        assert_eq!(describir_salida(Some(1)), "código 1");
        assert_eq!(describir_salida(None), "sin código de salida");
    }

    #[test]
    fn el_motivo_del_cierre_es_el_de_este_arranque() {
        let registro = carpeta_temporal("motivo").join("motor.log");
        std::fs::write(&registro, "Error: de otro dia\n").unwrap();
        let desde = std::fs::metadata(&registro).unwrap().len();
        assert_eq!(motivo_del_cierre(&registro, desde), None);
        let mut f = OpenOptions::new().append(true).open(&registro).unwrap();
        f.write_all(b"Aviso: algo\r\nError: another server is using it\r\nadios\r\n")
            .unwrap();
        assert_eq!(
            motivo_del_cierre(&registro, desde).as_deref(),
            Some("another server is using it")
        );
        assert_eq!(motivo_del_cierre(Path::new("no-existe"), 0), None);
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
        let espera = esperar_listo(&mut hijo, puerto, PRUEBA, Duration::from_secs(20));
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
        let espera = esperar_listo(&mut hijo, puerto, PRUEBA, Duration::from_secs(2));
        let _ = hijo.kill();
        let _ = hijo.wait();
        assert_eq!(espera, Espera::SinRespuesta);
    }
}
