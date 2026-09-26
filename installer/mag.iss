; mag.iss — Setup.exe de MultiAgentG con Inno Setup 6 (vía a, sin firmar).
;
; v1: el setup lleva el árbol empaquetado en {app}\bundle y lanza
; scripts/install-mag.ps1 con MAG_LOCAL_SOURCE (F1 copia en vez de clonar
; main; F2–F7 sin cambios). Sin certificado: SmartScreen avisa en máquinas
; ajenas ("Más información → Ejecutar de todas formas"); por USB/carpeta
; compartida suele no avisar (sin Mark of the Web).
; Compilar: ISCC installer\mag.iss  →  installer\Output\setup-MultiAgentG-*.exe
; El exe NO se commitea (ver .gitignore).

#define AppVersion "6.2.49"

[Setup]
AppId={{D0334E99-01AA-4BAE-A882-61C4C96FE09D}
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

[Messages]
FinishedHeadingLabel=MultiAgentG está listo
FinishedLabel=La instalación terminó. Usa el acceso "MultiAgentG Doctor" para comprobarlo.

[Files]
; Árbol mínimo para instalar (F1 lo copia a RepoDir; F3/F4 trabajan allí).
Source: "..\src\*"; DestDir: "{app}\bundle\src"; Flags: recursesubdirs; Excludes: "__pycache__,*.pyc"
Source: "..\vendor\*"; DestDir: "{app}\bundle\vendor"; Flags: recursesubdirs; Excludes: "__pycache__,*.pyc,node_modules"
Source: "..\scripts\install-mag.ps1"; DestDir: "{app}\bundle\scripts"
Source: "..\scripts\arrancar-mag.ps1"; DestDir: "{app}\bundle\scripts"
Source: "..\installer\third_party.toml"; DestDir: "{app}\bundle\installer"
Source: "..\pyproject.toml"; DestDir: "{app}\bundle"
Source: "..\uv.lock"; DestDir: "{app}\bundle"
Source: "..\README.md"; DestDir: "{app}\bundle"
Source: "..\LICENSE"; DestDir: "{app}\bundle"

[Icons]
Name: "{group}\MultiAgentG"; Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\bundle\scripts\arrancar-mag.ps1"""; Comment: "Abrir MultiAgentG (servidor + navegador)"
Name: "{group}\MultiAgentG Doctor"; Filename: "{%USERPROFILE}\MultiAgentG\.venv\Scripts\mag.exe"; Parameters: "doctor"; WorkingDir: "{%USERPROFILE}\MultiAgentG"; Comment: "Chequeo del entorno (6 comprobaciones)"
Name: "{group}\Carpeta de instalación"; Filename: "{app}"; Comment: "Abrir la carpeta del bundle instalado"
Name: "{group}\Desinstalar"; Filename: "{uninstallexe}"
Name: "{autodesktop}\MultiAgentG"; Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\bundle\scripts\arrancar-mag.ps1"""; Tasks: escritorio; Comment: "Abrir MultiAgentG (servidor + navegador)"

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
; El desinstalador quita el bundle; RepoDir/StateDir solo si el usuario
; acepta borrar sus configuraciones personales (ver [Code]).
Type: filesandordirs; Name: "{app}\bundle"

[Code]
// Versión anterior: se desinstala en silencio antes de instalar la nueva.
// Configs personales (cerebros, hooks, skills, MCPs, claves en StateDir y
// checkout en RepoDir): se pregunta al desinstalar, por defecto se GUARDAN.
function VersionANumeros(V: String): String;
var
  I: Integer;
  Parte: String;
begin
  Result := '';
  Parte := '';
  for I := 1 to Length(V) do
  begin
    if (V[I] >= '0') and (V[I] <= '9') then
      Parte := Parte + V[I]
    else if Parte <> '' then
    begin
      while Length(Parte) < 6 do Parte := '0' + Parte;
      Result := Result + Parte;
      Parte := '';
    end;
  end;
  if Parte <> '' then
  begin
    while Length(Parte) < 6 do Parte := '0' + Parte;
    Result := Result + Parte;
  end;
end;

function VersionInstalada(var Desinstalador: String): String;
var
  Clave: String;
begin
  Result := '';
  Desinstalador := '';
  Clave := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{#SetupSetting("AppId")}_is1';
  if RegQueryStringValue(HKCU, Clave, 'DisplayVersion', Result) or
     RegQueryStringValue(HKLM, Clave, 'DisplayVersion', Result) then
  begin
    RegQueryStringValue(HKCU, Clave, 'UninstallString', Desinstalador);
    if Desinstalador = '' then
      RegQueryStringValue(HKLM, Clave, 'UninstallString', Desinstalador);
  end;
end;

function InitializeSetup(): Boolean;
var
  Previa, Desinstalador, Actual: String;
  Codigo: Integer;
begin
  Result := True;
  Actual := '{#AppVersion}';
  Previa := VersionInstalada(Desinstalador);
  if (Previa <> '') and (VersionANumeros(Previa) < VersionANumeros(Actual)) then
  begin
    if MsgBox('Hay una versión anterior (' + Previa + '). Se desinstalará antes de instalar la ' + Actual + '. Tus configuraciones personales se guardan. ¿Seguir?', mbConfirmation, MB_YESNO) <> IDYES then
    begin
      Result := False;
      exit;
    end;
    if Desinstalador <> '' then
      Exec(RemoveQuotes(Desinstalador), '/SILENT /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, Codigo);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Estado, Repo: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    Estado := ExpandConstant('{localappdata}\MultiAgentG');
    Repo := ExpandConstant('{%USERPROFILE}\MultiAgentG');
    if MsgBox('¿Borrar también tus configuraciones personales (cerebros, hooks, skills, MCPs, claves)?' + #13#10 + 'No = se guardan para la próxima instalación.', mbConfirmation, MB_YESNO) = IDYES then
    begin
      DelTree(Estado, True, True, True);
      DelTree(Repo, True, True, True);
    end;
  end;
end;
