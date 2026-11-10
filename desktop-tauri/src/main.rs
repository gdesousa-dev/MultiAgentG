//! Ventana única de MultiAgentG: el motor (`mag server`) como proceso hijo y la
//! interfaz servida por él, con el token entregado solo a esta ventana.
//!
//! Orden: se abre la ventana con una página de carga que lleva dentro; en un
//! hilo se lanza el motor, se espera a que responda y la ventana pasa a su
//! interfaz (`/static/`, el mismo origen que la API: sin CORS). Si el motor no
//! arranca o se cae, la ventana vuelve a su página con el motivo y la ruta del
//! registro. Al cerrarla muere todo lo que lanzó (objeto de trabajo).

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod instancia;
mod motor;
mod trabajo;

use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::Child;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use tauri::{Manager, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent};

const ETIQUETA: &str = "principal";

/// Lo que hay que parar al cerrar: el motor y el objeto que mata a su familia.
struct Vivo {
    hijo: Option<Child>,
    trabajo: Option<trabajo::Trabajo>,
}

type Compartido = Arc<Mutex<Vivo>>;

fn bitacora(dir_logs: &Path, mensaje: &str) {
    let segundos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    if let Ok(mut f) = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(dir_logs.join("shell.log"))
    {
        let _ = writeln!(f, "[{segundos}] {mensaje}");
    }
}

/// Para el motor y lo que lanzó.
fn parar(vivo: &Compartido, dir_logs: &Path) {
    let Ok(mut vivo) = vivo.lock() else { return };
    if let Some(mut hijo) = vivo.hijo.take() {
        bitacora(dir_logs, "cerrando el motor");
        let _ = hijo.kill();
        let _ = hijo.wait();
    }
    // Soltar el objeto de trabajo mata a los nietos que `kill` no alcanza.
    vivo.trabajo.take();
}

/// ¿Puede la ventana ir a esta dirección? Solo a su página de carga y al motor;
/// cualquier otro `http(s)` se abre en el navegador y la ventana se queda donde
/// estaba, para que el token no llegue a ningún sitio ajeno.
fn navegacion_permitida(url: &Url, origen_motor: &str) -> bool {
    if matches!(url.scheme(), "tauri" | "about") {
        return true;
    }
    if url.host_str() == Some("tauri.localhost") {
        return true;
    }
    if url.origin().ascii_serialization() == origen_motor {
        return true;
    }
    if matches!(url.scheme(), "http" | "https") {
        abrir_en_el_navegador(url);
    }
    false
}

fn abrir_en_el_navegador(url: &Url) {
    #[cfg(windows)]
    let lanzador = "explorer.exe";
    #[cfg(not(windows))]
    let lanzador = "xdg-open";
    let _ = std::process::Command::new(lanzador)
        .arg(url.as_str())
        .spawn();
}

/// Lleva la ventana a su página con el motivo del fallo.
fn mostrar_error(
    ventana: &WebviewWindow,
    carga: &Url,
    titulo: &str,
    detalle: &str,
    registro: &Path,
) {
    let mut url = carga.clone();
    url.set_path("/index.html");
    url.query_pairs_mut()
        .clear()
        .append_pair("titulo", titulo)
        .append_pair("error", detalle)
        .append_pair("registro", &registro.display().to_string());
    let _ = ventana.navigate(url);
}

struct Arranque {
    ventana: WebviewWindow,
    carga: Url,
    motor: motor::Motor,
    puerto: u16,
    token: String,
    aprobacion: String,
    origen: String,
    dir_logs: PathBuf,
    vivo: Compartido,
}

/// Lanza el motor, espera a que responda y lleva la ventana a su interfaz. Se
/// queda vigilando: si el motor muere, la ventana lo dice.
fn arrancar(a: Arranque) {
    let registro = a.dir_logs.join("motor.log");
    bitacora(
        &a.dir_logs,
        &format!("motor: {:?}, puerto {}", a.motor, a.puerto),
    );

    let mut hijo = match motor::lanzar(&a.motor, a.puerto, &a.token, &a.aprobacion, &registro) {
        Ok(hijo) => hijo,
        Err(e) => {
            let detalle = format!("No se pudo lanzar «{}»: {e}.", a.motor.python);
            bitacora(&a.dir_logs, &detalle);
            mostrar_error(
                &a.ventana,
                &a.carga,
                "No se encontró el motor",
                &detalle,
                &a.dir_logs,
            );
            return;
        }
    };

    if let Ok(mut vivo) = a.vivo.lock() {
        match trabajo::Trabajo::nuevo().and_then(|t| t.asignar(&hijo).map(|_| t)) {
            Ok(t) => vivo.trabajo = Some(t),
            Err(e) => bitacora(&a.dir_logs, &format!("sin objeto de trabajo: {e}")),
        }
    }

    let plazo = Duration::from_secs(motor::LISTO_TIMEOUT_SEGS);
    let espera = motor::esperar_listo(&mut hijo, a.puerto, plazo);
    if let Ok(mut vivo) = a.vivo.lock() {
        vivo.hijo = Some(hijo);
    }

    match espera {
        motor::Espera::Listo => {
            bitacora(&a.dir_logs, "motor listo");
            match Url::parse(&format!("{}/static/", a.origen)) {
                Ok(url) => {
                    let _ = a.ventana.navigate(url);
                }
                Err(e) => bitacora(&a.dir_logs, &format!("dirección inválida: {e}")),
            }
        }
        motor::Espera::Murio(codigo) => {
            let detalle = format!(
                "El motor se cerró al arrancar ({}).",
                motor::describir_salida(codigo)
            );
            bitacora(&a.dir_logs, &detalle);
            mostrar_error(
                &a.ventana,
                &a.carga,
                "El motor no arrancó",
                &detalle,
                &a.dir_logs,
            );
            return;
        }
        motor::Espera::SinRespuesta => {
            let detalle = format!("El motor no respondió en {} s.", motor::LISTO_TIMEOUT_SEGS);
            bitacora(&a.dir_logs, &detalle);
            mostrar_error(
                &a.ventana,
                &a.carga,
                "El motor no responde",
                &detalle,
                &a.dir_logs,
            );
            return;
        }
    }

    // Vigilancia: si el motor muere con la ventana abierta, se dice.
    loop {
        std::thread::sleep(Duration::from_secs(2));
        let murio = match a.vivo.lock() {
            Ok(mut vivo) => match vivo.hijo.as_mut() {
                Some(hijo) => hijo.try_wait().ok().flatten(),
                None => return, // se está cerrando
            },
            Err(_) => return,
        };
        if let Some(estado) = murio {
            let detalle = format!(
                "El motor se detuvo ({}).",
                motor::describir_salida(estado.code())
            );
            bitacora(&a.dir_logs, &detalle);
            mostrar_error(
                &a.ventana,
                &a.carga,
                "El motor se detuvo",
                &detalle,
                &a.dir_logs,
            );
            return;
        }
    }
}

fn main() {
    let dir_estado = motor::dir_estado();
    let dir_logs = dir_estado.join("logs").join("tauri");
    let _ = std::fs::create_dir_all(&dir_logs);

    if !instancia::unica() {
        return;
    }
    bitacora(&dir_logs, "arranque de la ventana");

    let vivo: Compartido = Arc::new(Mutex::new(Vivo {
        hijo: None,
        trabajo: None,
    }));

    let al_preparar = {
        let vivo = vivo.clone();
        let dir_logs = dir_logs.clone();
        let dir_estado = dir_estado.clone();
        move |app: &mut tauri::App| -> Result<(), Box<dyn std::error::Error>> {
            let puerto = motor::puerto_libre()?;
            let token = motor::token_aleatorio()?;
            // P-075: la credencial de aprobación es otra, de alcance mínimo
            // (bandeja de confirmaciones y modos) y también por arranque.
            let aprobacion = motor::token_aleatorio()?;
            let origen = format!("http://{}:{}", motor::HOST, puerto);

            let origen_navegacion = origen.clone();
            let ventana =
                WebviewWindowBuilder::new(app, ETIQUETA, WebviewUrl::App("index.html".into()))
                    .title("MultiAgentG")
                    .inner_size(1280.0, 800.0)
                    .min_inner_size(900.0, 600.0)
                    .initialization_script(motor::script_de_inicio(&token, &aprobacion, &origen))
                    .on_navigation(move |url| navegacion_permitida(url, &origen_navegacion))
                    .build()?;
            let carga = ventana.url()?;

            let motor = motor::resolver_motor(&dir_estado, &|k| std::env::var(k).ok());
            let arranque = Arranque {
                ventana,
                carga,
                motor,
                puerto,
                token,
                aprobacion,
                origen,
                dir_logs: dir_logs.clone(),
                vivo: vivo.clone(),
            };
            std::thread::spawn(move || arrancar(arranque));
            Ok(())
        }
    };

    let al_cerrar = {
        let vivo = vivo.clone();
        let dir_logs = dir_logs.clone();
        move |ventana: &tauri::Window, evento: &WindowEvent| {
            if matches!(evento, WindowEvent::Destroyed) && ventana.label() == ETIQUETA {
                parar(&vivo, &dir_logs);
                ventana.app_handle().exit(0);
            }
        }
    };

    tauri::Builder::default()
        .setup(al_preparar)
        .on_window_event(al_cerrar)
        .run(tauri::generate_context!())
        .expect("error al correr MultiAgentG");
}
