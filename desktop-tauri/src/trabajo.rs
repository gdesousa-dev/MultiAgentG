//! Un objeto de trabajo de Windows que mata a todo lo que contiene cuando se
//! cierra su último manejador.
//!
//! El intérprete del entorno virtual de `uv` es un lanzador que arranca al
//! Python de verdad como hijo: `Child::kill` solo mataba al lanzador y el
//! servidor seguía vivo con el puerto ocupado. Con el hijo dentro del objeto,
//! al salir el shell, por cualquier vía, también mueren sus nietos.

use std::process::Child;

pub struct Trabajo {
    #[cfg(windows)]
    manejador: windows_sys::Win32::Foundation::HANDLE,
}

// El manejador es un número del sistema operativo, no un puntero a memoria
// nuestra: se puede usar y cerrar desde cualquier hilo.
#[cfg(windows)]
unsafe impl Send for Trabajo {}
#[cfg(windows)]
unsafe impl Sync for Trabajo {}

#[cfg(windows)]
impl Trabajo {
    pub fn nuevo() -> std::io::Result<Trabajo> {
        use std::ffi::c_void;
        use std::mem::{size_of, zeroed};
        use windows_sys::Win32::Foundation::CloseHandle;
        use windows_sys::Win32::System::JobObjects::{
            CreateJobObjectW, JobObjectExtendedLimitInformation, SetInformationJobObject,
            JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
        };

        // SAFETY: llamadas directas a la API de Windows con una estructura
        // inicializada a cero del tamaño que se declara.
        unsafe {
            let manejador = CreateJobObjectW(std::ptr::null(), std::ptr::null());
            if manejador.is_null() {
                return Err(std::io::Error::last_os_error());
            }
            let mut limites: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = zeroed();
            limites.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            let hecho = SetInformationJobObject(
                manejador,
                JobObjectExtendedLimitInformation,
                &limites as *const _ as *const c_void,
                size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
            );
            if hecho == 0 {
                let error = std::io::Error::last_os_error();
                CloseHandle(manejador);
                return Err(error);
            }
            Ok(Trabajo { manejador })
        }
    }

    /// Mete al proceso, y a lo que lance después, en el objeto.
    pub fn asignar(&self, hijo: &Child) -> std::io::Result<()> {
        use std::os::windows::io::AsRawHandle;
        use windows_sys::Win32::System::JobObjects::AssignProcessToJobObject;

        // SAFETY: ambos manejadores son válidos mientras vivan `self` e `hijo`.
        let hecho = unsafe { AssignProcessToJobObject(self.manejador, hijo.as_raw_handle() as _) };
        if hecho == 0 {
            return Err(std::io::Error::last_os_error());
        }
        Ok(())
    }
}

#[cfg(windows)]
impl Drop for Trabajo {
    fn drop(&mut self) {
        // SAFETY: el manejador es nuestro y no se usa después. Cerrarlo mata a
        // los procesos del objeto (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`).
        unsafe {
            windows_sys::Win32::Foundation::CloseHandle(self.manejador);
        }
    }
}

#[cfg(not(windows))]
impl Trabajo {
    pub fn nuevo() -> std::io::Result<Trabajo> {
        Ok(Trabajo {})
    }

    pub fn asignar(&self, _hijo: &Child) -> std::io::Result<()> {
        Ok(())
    }
}

#[cfg(all(test, windows))]
mod pruebas {
    use super::*;
    use std::process::Command;
    use std::time::{Duration, Instant};

    #[test]
    fn cerrar_el_objeto_mata_al_hijo_y_a_su_nieto() {
        // `cmd` lanza a `ping` como hijo suyo: el nieto del objeto.
        let mut hijo = Command::new("cmd")
            .args(["/C", "ping -n 120 127.0.0.1 >NUL"])
            .spawn()
            .unwrap();
        let trabajo = Trabajo::nuevo().unwrap();
        trabajo.asignar(&hijo).unwrap();
        std::thread::sleep(Duration::from_millis(800));
        assert!(hijo.try_wait().unwrap().is_none(), "el hijo sigue vivo");

        drop(trabajo);

        let inicio = Instant::now();
        while inicio.elapsed() < Duration::from_secs(10) {
            if hijo.try_wait().unwrap().is_some() {
                return;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        let _ = hijo.kill();
        panic!("el hijo no murió al cerrar el objeto de trabajo");
    }
}
