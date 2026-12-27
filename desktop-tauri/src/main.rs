//! Ventana única de MultiAgentG: el motor (`mag server`) como proceso hijo y la
//! interfaz servida por él, con el token entregado solo a esta ventana.
//!
//! Orden: se abre la ventana con una página de carga que lleva dentro; en un
//! hilo se lanza el motor, se espera a que responda y la ventana pasa a su
//! interfaz (`/static/`, el mismo origen que la API: sin CORS). Si el motor no
//! arranca o se cae, la ventana vuelve a su página con el motivo y la ruta del
//! registro. Al cerrarla muere todo lo que lanzó (objeto de trabajo).

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod diagnostics;
mod instancia;
mod motor;
mod servicio;
mod trabajo;

use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::Child;
use std::sync::mpsc::{channel, Receiver, Sender};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use tauri::menu::{Menu, MenuItem, Submenu};
use tauri::webview::PageLoadEvent;
use tauri::{Manager, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent};

const ETIQUETA: &str = "principal";
/// La ventana que se ve mientras el servicio de segundo plano está en marcha.
const ESPERA: &str = "espera";

/// Cuánto se espera a que la ventana tenga su primera página. Hasta entonces su
/// dirección es `about:blank`, y las páginas de error que salían de ella eran
/// una ventana en blanco (medido el 2026-12-27).
const PRIMERA_PAGINA: Duration = Duration::from_secs(30);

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
///
/// El botón «parar el servicio» de la página de carga es una dirección suya que no
/// existe: aquí se convierte en el aviso que `arrancar` espera, y no se abre.
fn navegacion_permitida(url: &Url, origen_motor: &str, parar_servicio: &Sender<()>) -> bool {
    if es_parar_servicio(url) {
        let _ = parar_servicio.send(());
        return false;
    }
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

fn es_parar_servicio(url: &Url) -> bool {
    let de_la_pagina = url.scheme() == "tauri" || url.host_str() == Some("tauri.localhost");
    de_la_pagina && url.path() == servicio::RUTA_PARAR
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

/// Lleva la ventana a su página en uno de sus otros estados: la carga (sin
/// ninguno), el servicio en marcha o su parada.
fn mostrar_pagina(ventana: &WebviewWindow, carga: &Url, estado: Option<&str>) {
    let mut url = carga.clone();
    url.set_path("/index.html");
    url.set_query(estado);
    let _ = ventana.navigate(url);
}

/// Lo que el shell sabe antes de abrir ninguna ventana.
#[derive(Clone)]
struct Shell {
    motor: Arc<motor::Motor>,
    dir_estado: PathBuf,
    dir_logs: PathBuf,
    vivo: Compartido,
}

/// Una ventana recién abierta con su página de carga.
struct Ventana {
    ventana: WebviewWindow,
    carga: Url,
    pagina_lista: Receiver<Url>,
}

/// Abre una ventana con la página de carga. Su navegación queda limitada a esa
/// página y a `origen`, y `guion` corre en ella antes que cualquier página.
fn abrir_ventana<M: Manager<tauri::Wry>>(
    app: &M,
    etiqueta: &str,
    origen: String,
    guion: String,
    parar_servicio: Sender<()>,
) -> tauri::Result<Ventana> {
    let (avisar_pagina, pagina_lista) = channel();
    let ventana = WebviewWindowBuilder::new(app, etiqueta, WebviewUrl::App("index.html".into()))
        .title("MultiAgentG")
        .inner_size(1280.0, 800.0)
        .min_inner_size(900.0, 600.0)
        .initialization_script(guion)
        .on_page_load(move |_, carga| {
            if carga.event() == PageLoadEvent::Finished {
                let _ = avisar_pagina.send(carga.url().clone());
            }
        })
        .on_navigation(move |url| navegacion_permitida(url, &origen, &parar_servicio))
        .build()?;
    let carga = ventana.url()?;
    Ok(Ventana {
        ventana,
        carga,
        pagina_lista,
    })
}

impl Ventana {
    /// Espera la primera página para saber la dirección de la de carga.
    fn primera_pagina(&mut self) {
        if let Ok(primera) = self.pagina_lista.recv_timeout(PRIMERA_PAGINA) {
            self.carga = primera;
        }
    }
}

/// Abre la ventana del motor y lo arranca. El puerto y las credenciales se
/// eligen aquí: se llama cuando ya no queda nada que esperar del usuario.
fn abrir_principal<M: Manager<tauri::Wry>>(
    app: &M,
    shell: Shell,
) -> Result<(), Box<dyn std::error::Error>> {
    let puerto = motor::puerto_libre()?;
    let token = motor::token_aleatorio()?;
    if let Ok(mut engine) = app.state::<diagnostics::Engine>().0.lock() {
        *engine = Some((puerto, token.clone()));
    }
    // P-075: la credencial de aprobación es otra, de alcance mínimo
    // (bandeja de confirmaciones y modos) y también por arranque.
    let aprobacion = motor::token_aleatorio()?;
    let prueba = motor::token_aleatorio()?;
    let origen = format!("http://{}:{}", motor::HOST, puerto);
    let guion = motor::script_de_inicio(&token, &aprobacion, &origen);
    // La ventana del motor no tiene botón de parar nada: el aviso no se atiende.
    let ventana = abrir_ventana(app, ETIQUETA, origen.clone(), guion, channel().0)?;
    let arranque = Arranque {
        ventana,
        shell,
        puerto,
        token,
        aprobacion,
        prueba,
        origen,
    };
    std::thread::spawn(move || arrancar(arranque));
    Ok(())
}

/// Con el servicio en marcha, lo dice y espera a que se pida pararlo. Parado,
/// abre la ventana del motor y cierra esta.
fn esperar_al_servicio(
    app: tauri::AppHandle,
    mut espera: Ventana,
    parar_servicio: Receiver<()>,
    shell: Shell,
) {
    espera.primera_pagina();
    bitacora(
        &shell.dir_logs,
        "el servicio está en marcha: la ventana espera",
    );
    mostrar_pagina(&espera.ventana, &espera.carga, Some("servicio=1"));
    if parar_servicio.recv().is_err() {
        return; // se está cerrando
    }
    mostrar_pagina(&espera.ventana, &espera.carga, Some("parando=1"));
    let dir_logs = shell.dir_logs.clone();
    let fallo = match servicio::parar(&shell.motor) {
        Ok(()) => {
            bitacora(&dir_logs, "servicio parado desde la ventana");
            abrir_principal(&app, shell)
                .err()
                .map(|e| ("MultiAgentG no pudo arrancar", e.to_string()))
        }
        Err(motivo) => Some(("El servicio no se pudo parar", motivo)),
    };
    match fallo {
        None => {
            let _ = espera.ventana.destroy();
        }
        Some((titulo, motivo)) => {
            bitacora(&dir_logs, &format!("{titulo}: {motivo}"));
            mostrar_error(&espera.ventana, &espera.carga, titulo, &motivo, &dir_logs);
        }
    }
}

struct Arranque {
    ventana: Ventana,
    shell: Shell,
    puerto: u16,
    token: String,
    aprobacion: String,
    prueba: String,
    origen: String,
}

/// Lanza el motor, espera a que responda y lleva la ventana a su interfaz. Se
/// queda vigilando: si el motor muere, la ventana lo dice.
fn arrancar(mut a: Arranque) {
    a.ventana.primera_pagina();
    let registro = a.shell.dir_logs.join("motor.log");
    let desde = std::fs::metadata(&registro).map(|m| m.len()).unwrap_or(0);
    bitacora(
        &a.shell.dir_logs,
        &format!("motor: {:?}, puerto {}", a.shell.motor, a.puerto),
    );

    let mut hijo = match motor::lanzar(
        &a.shell.motor,
        a.puerto,
        &a.token,
        &a.aprobacion,
        &a.prueba,
        &registro,
    ) {
        Ok(hijo) => hijo,
        Err(e) => {
            let detalle = format!("No se pudo lanzar «{}»: {e}.", a.shell.motor.python);
            bitacora(&a.shell.dir_logs, &detalle);
            mostrar_error(
                &a.ventana.ventana,
                &a.ventana.carga,
                "No se encontró el motor",
                &detalle,
                &a.shell.dir_logs,
            );
            return;
        }
    };

    if let Ok(mut vivo) = a.shell.vivo.lock() {
        match trabajo::Trabajo::nuevo().and_then(|t| t.asignar(&hijo).map(|_| t)) {
            Ok(t) => vivo.trabajo = Some(t),
            Err(e) => bitacora(&a.shell.dir_logs, &format!("sin objeto de trabajo: {e}")),
        }
    }

    let plazo = Duration::from_secs(motor::LISTO_TIMEOUT_SEGS);
    let espera = motor::esperar_listo(&mut hijo, a.puerto, &a.prueba, plazo);
    if let Ok(mut vivo) = a.shell.vivo.lock() {
        vivo.hijo = Some(hijo);
    }

    match espera {
        motor::Espera::Listo => {
            bitacora(&a.shell.dir_logs, "motor listo");
            match Url::parse(&format!("{}/static/", a.origen)) {
                Ok(url) => {
                    let _ = a.ventana.ventana.navigate(url);
                }
                Err(e) => bitacora(&a.shell.dir_logs, &format!("dirección inválida: {e}")),
            }
        }
        motor::Espera::Murio(codigo) => {
            let detalle = match motor::motivo_del_cierre(&registro, desde) {
                Some(motivo) => format!("El motor se cerró al arrancar: {motivo}"),
                None => format!(
                    "El motor se cerró al arrancar ({}).",
                    motor::describir_salida(codigo)
                ),
            };
            bitacora(&a.shell.dir_logs, &detalle);
            mostrar_error(
                &a.ventana.ventana,
                &a.ventana.carga,
                "El motor no arrancó",
                &detalle,
                &a.shell.dir_logs,
            );
            return;
        }
        motor::Espera::SinRespuesta => {
            let detalle = format!("El motor no respondió en {} s.", motor::LISTO_TIMEOUT_SEGS);
            bitacora(&a.shell.dir_logs, &detalle);
            mostrar_error(
                &a.ventana.ventana,
                &a.ventana.carga,
                "El motor no responde",
                &detalle,
                &a.shell.dir_logs,
            );
            return;
        }
    }

    // Vigilancia: si el motor muere con la ventana abierta, se dice.
    loop {
        std::thread::sleep(Duration::from_secs(2));
        let murio = match a.shell.vivo.lock() {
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
            bitacora(&a.shell.dir_logs, &detalle);
            mostrar_error(
                &a.ventana.ventana,
                &a.ventana.carga,
                "El motor se detuvo",
                &detalle,
                &a.shell.dir_logs,
            );
            return;
        }
    }
}

/// `Diagnostics > Aggregate diagnostics`, added to what the platform shows.
fn menu(app: &tauri::AppHandle) -> tauri::Result<Menu<tauri::Wry>> {
    #[cfg(target_os = "macos")]
    let menu = Menu::default(app)?;
    #[cfg(not(target_os = "macos"))]
    let menu = Menu::new(app)?;
    let item = MenuItem::with_id(
        app,
        diagnostics::WINDOW,
        "Aggregate diagnostics",
        true,
        None::<&str>,
    )?;
    menu.append(&Submenu::with_items(app, "Diagnostics", true, &[&item])?)?;
    Ok(menu)
}

/// Opens the local diagnostics page, or brings it forward.
fn open_diagnostics(app: &tauri::AppHandle) {
    if let Some(window) = app.get_webview_window(diagnostics::WINDOW) {
        let _ = window.set_focus();
        return;
    }
    let page = WebviewUrl::App("diagnostics.html".into());
    let built = WebviewWindowBuilder::new(app, diagnostics::WINDOW, page)
        .title("Aggregate diagnostics")
        .inner_size(640.0, 420.0)
        .on_navigation(|url| url.scheme() == "tauri" || url.host_str() == Some("tauri.localhost"))
        .build();
    if let Err(e) = built {
        eprintln!("the diagnostics window did not open: {e}");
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
            let shell = Shell {
                motor: Arc::new(motor::resolver_motor(&dir_estado, &|k| {
                    std::env::var(k).ok()
                })),
                dir_estado: dir_estado.clone(),
                dir_logs: dir_logs.clone(),
                vivo: vivo.clone(),
            };
            if !servicio::en_marcha(&shell.dir_estado) {
                return abrir_principal(app, shell);
            }
            let (pedir_parada, parar_servicio) = channel();
            let espera = abrir_ventana(app, ESPERA, String::new(), String::new(), pedir_parada)?;
            let app = app.handle().clone();
            std::thread::spawn(move || esperar_al_servicio(app, espera, parar_servicio, shell));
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
        .manage(diagnostics::Engine::default())
        .invoke_handler(tauri::generate_handler![
            diagnostics::capture_aggregate_diagnostics
        ])
        .menu(menu)
        .on_menu_event(|app, event| {
            if event.id() == diagnostics::WINDOW {
                open_diagnostics(app);
            }
        })
        .setup(al_preparar)
        .on_window_event(al_cerrar)
        .run(tauri::generate_context!())
        .expect("error al correr MultiAgentG");
}

#[cfg(test)]
mod pruebas {
    use super::*;

    const MOTOR: &str = "http://127.0.0.1:5000";

    #[test]
    fn el_boton_de_la_pagina_pide_parar_y_no_abre_nada() {
        let (pedir, pedidos) = channel();
        for pagina in ["http://tauri.localhost", "tauri://localhost"] {
            let url = Url::parse(&format!("{pagina}{}", servicio::RUTA_PARAR)).unwrap();
            assert!(!navegacion_permitida(&url, MOTOR, &pedir));
            assert!(pedidos.try_recv().is_ok());
        }
    }

    #[test]
    fn ir_a_otro_sitio_no_para_el_servicio() {
        let (pedir, pedidos) = channel();
        for destino in [
            "http://tauri.localhost/index.html",
            "http://127.0.0.1:5000/parar-servicio",
        ] {
            assert!(navegacion_permitida(
                &Url::parse(destino).unwrap(),
                MOTOR,
                &pedir
            ));
        }
        assert!(pedidos.try_recv().is_err());
    }
}
