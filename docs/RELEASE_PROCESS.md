# Proceso de Release — MultiAgentG Desktop

## Resumen

MultiAgentG Desktop se distribuye como un instalador `.exe` profesional (Inno Setup):
- La app Tauri se compila en GitHub Actions
- Se sube a GitHub releases como `MultiAgentG_VERSION_x64-setup.exe`
- El instalador Inno descarga el setup precompilado y lo ejecuta en silencio
- Instalación en ~30 segundos (sin compilación en máquina del usuario)

> **Descarga anónima = URL pública.** El instalador Inno descarga por HTTPS sin
> credenciales: con repo privado, `releases/download` devuelve 404. El código
> puede seguir privado; lo que debe estar en una URL pública es el binario
> (quien instala el programa lo recibe igual: el `.exe` no protege el código,
> el repo privado sí). Dos vías:
> - **Repo privado, solo colaboradores**: `gh release download <tag>
>   -R gdesousa-dev/MultiAgentG` (autenticado con cuenta con acceso, luego
>   ejecutar el setup a mano) o `scripts/install-mag.ps1` (clona con tus
>   credenciales y compila la app en local, fase F8).
> - **Terceros sin acceso al código**: publica el setup en un host público
>   (otro repo público solo con releases, S3/R2, tu servidor) y cambia la URL
>   en `scripts/install-mag.iss` (`DownloadPage.Add`). El código sigue privado.

## Paso 1: Crear release en GitHub

### Opción A: Desde el web de GitHub
1. Ve a https://github.com/gdesousa-dev/MultiAgentG/releases
2. Click en "Draft a new release"
3. Tag: `v0.1.0` (ejemplo)
4. Title: `MultiAgentG v0.1.0`
5. Description: notas de la versión
6. Click en "Publish release"

### Opción B: Desde línea de comandos (gh CLI)
```bash
# Crear release
gh release create v0.1.0 --title "MultiAgentG v0.1.0" --notes "Notas de la versión aquí"

# Subir .exe manualmente (si el workflow falló)
gh release upload v0.1.0 path/to/MultiAgentG_0.1.0_x64-setup.exe
```

## Paso 2: GitHub Actions compila automáticamente

Al crear el tag `v*`, el workflow `.github/workflows/build-desktop.yml` se ejecuta automáticamente:

1. Checkout del repositorio
2. Setup Rust, Node.js, Python, uv
3. Build de la UI (vendor/agent-canvas)
4. Build de Tauri (desktop-tauri)
5. Subida del .exe al release creado

### Disparar manualmente (opcional)

Si necesitas recompilar sin crear nuevo tag:

1. Ve a https://github.com/gdesousa-dev/MultiAgentG/actions
2. Selecciona "Build Desktop App"
3. Click en "Run workflow"
4. Ingresa la versión (ej: `0.1.0`)
5. Click en "Run workflow"

## Paso 3: Compilar instalador Inno Setup

1. Sube `AppVersion` en `scripts/install-mag.iss` a la versión del release
   (la URL de descarga se forma con ese valor).
2. Una vez que el setup de Tauri está en el release, compila el instalador Inno:

```bash
# Requiere Inno Setup instalado (https://jrsoftware.org/isdl.php)
cd scripts
iscc install-mag.iss
```

Esto genera `MultiAgentG-Setup.exe` en `scripts/Output/`. Al instalar,
descarga el setup de Tauri del release y lo ejecuta en silencio (`/S`).

## Paso 4: Subir instalador Inno al release

```bash
gh release upload v0.1.0 scripts/Output/MultiAgentG-Setup.exe
```

## Paso 5: Distribución

El usuario descarga `MultiAgentG-Setup.exe` desde:
- https://github.com/gdesousa-dev/MultiAgentG/releases/latest
- Ejecuta el .exe
- Instalación completa en ~30 segundos

## Variables de entorno (secrets en GitHub)

Configura estos secrets en el repo (Settings → Secrets and variables → Actions):

- `GITHUB_TOKEN`: Ya provisto automáticamente por GitHub Actions

**Nota sobre firma de código:**
- Actualmente **no se firma** el .exe (proyecto open source)
- Windows puede mostrar advertencia "editor desconocido" al ejecutar
- Si se desea firma en el futuro, requeriría certificado de firma de código
- Para agregar firma: configurar `TAURI_PRIVATE_KEY` y `TAURI_KEY_PASSWORD`

## Notas

- El workflow solo compila para Windows x64 (la plataforma actual)
- El workflow sube solo el bundle NSIS (`desktop-tauri/target/release/bundle/nsis/`)
- El instalador Inno descarga el setup desde GitHub releases y lo ejecuta en
  silencio: no lo empaqueta
- Esto mantiene el instalador pequeño (~1MB) y el .exe de la app grande (~100-200MB)
