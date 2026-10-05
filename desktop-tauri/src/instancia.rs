//! Una sola ventana por usuario: abrir una segunda lleva la primera al frente.
//!
//! Dos shells lanzarían dos motores sobre el mismo estado y se pelearían por su
//! cerrojo; mejor que el segundo no arranque nada.

/// Nombre del mutex; `Local\` lo acota a la sesión del usuario.
#[cfg(windows)]
const NOMBRE_MUTEX: &str = "Local\\MultiAgentG.Desktop";

/// Título de la ventana principal, para encontrarla desde otra instancia.
#[cfg(windows)]
const TITULO_VENTANA: &str = "MultiAgentG";

/// `true` si este es el único shell; si ya hay otro, lo trae al frente y
/// devuelve `false`.
pub fn unica() -> bool {
    #[cfg(windows)]
    {
        if !tomar_mutex(NOMBRE_MUTEX) {
            enfocar_ventana_existente();
            return false;
        }
    }
    true
}

/// Crea el mutex con nombre. `false` si ya existía. El manejador no se cierra:
/// vive lo que vive el proceso, que es lo que dura la exclusión.
#[cfg(windows)]
fn tomar_mutex(nombre: &str) -> bool {
    use windows_sys::Win32::Foundation::{GetLastError, ERROR_ALREADY_EXISTS};
    use windows_sys::Win32::System::Threading::CreateMutexW;

    let nombre: Vec<u16> = nombre.encode_utf16().chain(std::iter::once(0)).collect();
    // SAFETY: `nombre` termina en nulo y vive durante la llamada.
    unsafe {
        let manejador = CreateMutexW(std::ptr::null(), 0, nombre.as_ptr());
        if manejador.is_null() {
            // Sin mutex no se puede saber: se deja arrancar antes que no abrir.
            return true;
        }
        GetLastError() != ERROR_ALREADY_EXISTS
    }
}

#[cfg(windows)]
fn enfocar_ventana_existente() {
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        FindWindowW, SetForegroundWindow, ShowWindow, SW_RESTORE,
    };

    let titulo: Vec<u16> = TITULO_VENTANA
        .encode_utf16()
        .chain(std::iter::once(0))
        .collect();
    // SAFETY: `titulo` termina en nulo y vive durante las llamadas.
    unsafe {
        let ventana = FindWindowW(std::ptr::null(), titulo.as_ptr());
        if !ventana.is_null() {
            ShowWindow(ventana, SW_RESTORE);
            SetForegroundWindow(ventana);
        }
    }
}

#[cfg(all(test, windows))]
mod pruebas {
    use super::*;

    #[test]
    fn el_segundo_en_pedir_el_mutex_no_lo_consigue() {
        let nombre = format!("Local\\MultiAgentG.Desktop.Prueba.{}", std::process::id());
        assert!(tomar_mutex(&nombre), "el primero lo consigue");
        assert!(!tomar_mutex(&nombre), "el segundo ve que ya existe");
    }
}
