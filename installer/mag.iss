; mag.iss — Setup.exe de MultiAgentG con Inno Setup 6 (vía a, sin firmar).
;
; v1: el setup lleva el árbol empaquetado en {app}\bundle y lanza
; scripts/install-mag.ps1 con MAG_LOCAL_SOURCE (F1 copia en vez de clonar
; main; F2–F7 sin cambios). Sin certificado: SmartScreen avisa en máquinas
; ajenas ("Más información → Ejecutar de todas formas"); por USB/carpeta
; compartida suele no avisar (sin Mark of the Web).
; Compilar: ISCC installer\mag.iss  →  installer\Output\setup-MultiAgentG-*.exe
; El exe NO se commitea (ver .gitignore).

#define AppVersion "6.2.46"

[Setup]
AppName=MultiAgentG
AppVersion={#AppVersion}
AppPublisher=MultiAgentG
DefaultDirName={localappdata}\MultiAgentG\setup
OutputDir=Output
OutputBaseFilename=setup-MultiAgentG-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ShowLanguageDialog=no
DisableDirPage=no

[Files]
; Árbol mínimo para instalar (F1 lo copia a RepoDir; F3/F4 trabajan allí).
Source: "..\src\*"; DestDir: "{app}\bundle\src"; Flags: recursesubdirs; Excludes: "__pycache__,*.pyc"
Source: "..\vendor\*"; DestDir: "{app}\bundle\vendor"; Flags: recursesubdirs; Excludes: "__pycache__,*.pyc,node_modules"
Source: "..\scripts\install-mag.ps1"; DestDir: "{app}\bundle\scripts"
Source: "..\installer\third_party.toml"; DestDir: "{app}\bundle\installer"
Source: "..\pyproject.toml"; DestDir: "{app}\bundle"
Source: "..\uv.lock"; DestDir: "{app}\bundle"
Source: "..\README.md"; DestDir: "{app}\bundle"
Source: "..\LICENSE"; DestDir: "{app}\bundle"

[Icons]
Name: "{group}\MultiAgentG Doctor"; Filename: "{%USERPROFILE}\MultiAgentG\.venv\Scripts\mag.exe"; Parameters: "doctor"; WorkingDir: "{%USERPROFILE}\MultiAgentG"; Comment: "Chequeo del entorno (6 comprobaciones)"
Name: "{group}\Carpeta de instalación"; Filename: "{app}"; Comment: "Abrir la carpeta del bundle instalado"
Name: "{group}\Desinstalar"; Filename: "{uninstallexe}"
Name: "{autodesktop}\MultiAgentG Doctor"; Filename: "{%USERPROFILE}\MultiAgentG\.venv\Scripts\mag.exe"; Parameters: "doctor"; WorkingDir: "{%USERPROFILE}\MultiAgentG"; Tasks: escritorio; Comment: "Chequeo del entorno (6 comprobaciones)"

[Tasks]
Name: escritorio; Description: "Crear acceso directo en el escritorio"; GroupDescription: "Accesos directos:"; Flags: checkedonce

[Run]
; Dentro del setup (no postinstall): consola visible e interactiva (F6 pide
; teclado), Setup espera a que termine; Finish solo sale cuando F0-F7 acaban.
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_LOCAL_SOURCE='{app}\bundle'; & '{app}\bundle\scripts\install-mag.ps1'"""; \
  Description: "Ejecutar la instalación F0-F7 (interactiva)"; \
  Flags: waituntilterminated

[UninstallDelete]
; El desinstalador quita el bundle; los datos (RepoDir/StateDir) se quedan.
Type: filesandordirs; Name: "{app}\bundle"
