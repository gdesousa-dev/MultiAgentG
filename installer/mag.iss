; mag.iss — Setup.exe de MultiAgentG con Inno Setup 6 (vía a, sin firmar).
;
; v2 monolito offline: el setup lleva el árbol empaquetado en {app}\bundle
; MÁS los instaladores pineados en {app}\bundle\deps (scripts/
; stage_offline_deps.py los descarga y verifica contra
; installer/third_party.toml). Con MAG_OFFLINE_DEPS apuntando ahí, el ps1
; no descarga programas ni usa winget: pieza que falte o con sha256
; distinto = throw honesto. Sin carpeta deps, descarga de la red como antes.
; Compilar: ISCC installer\mag.iss  →  installer\Output\setup-MultiAgentG-*.exe
; El exe NO se commitea (ver .gitignore); installer/stage/ tampoco.

#define AppVersion "6.2.56"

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
Source: "..\installer\third_party.toml"; DestDir: "{app}\bundle\installer"
Source: "stage\deps\*"; DestDir: "{app}\bundle\deps"; Flags: recursesubdirs skipifsourcedoesntexist
Source: "..\pyproject.toml"; DestDir: "{app}\bundle"
Source: "..\uv.lock"; DestDir: "{app}\bundle"
Source: "..\README.md"; DestDir: "{app}\bundle"
Source: "..\LICENSE"; DestDir: "{app}\bundle"
Source: "..\installer\launcher\MultiAgentG.exe"; DestDir: "{app}"; Flags: skipifsourcedoesntexist

[Icons]
Name: "{group}\MultiAgentG"; Filename: "{%USERPROFILE}\MultiAgentG\.venv\Scripts\mag.exe"; Parameters: "server --app"; WorkingDir: "{%USERPROFILE}\MultiAgentG"; Comment: "Abrir MultiAgentG (un solo programa)"
Name: "{group}\MultiAgentG Doctor"; Filename: "{%USERPROFILE}\MultiAgentG\.venv\Scripts\mag.exe"; Parameters: "doctor"; WorkingDir: "{%USERPROFILE}\MultiAgentG"; Comment: "Chequeo del entorno (6 comprobaciones)"
Name: "{group}\Carpeta de instalación"; Filename: "{app}"; Comment: "Abrir la carpeta del bundle instalado"
Name: "{group}\Desinstalar"; Filename: "{uninstallexe}"
Name: "{autodesktop}\MultiAgentG"; Filename: "{%USERPROFILE}\MultiAgentG\.venv\Scripts\mag.exe"; Parameters: "server --app"; WorkingDir: "{%USERPROFILE}\MultiAgentG"; Tasks: escritorio; Comment: "Abrir MultiAgentG (un solo programa)"

[Registry]
; Deep link mag://: abre la app instalada.
Root: HKCU; Subkey: "Software\Classes\mag"; ValueType: string; ValueName: ""; ValueData: "URL:MultiAgentG"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\mag"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\mag\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{%USERPROFILE}\MultiAgentG\.venv\Scripts\mag.exe"" server --app"; Flags: uninsdeletekey

[Tasks]
Name: escritorio; Description: "Crear acceso directo en el escritorio"; GroupDescription: "Accesos directos:"; Flags: checkedonce

[Run]
; Dentro del setup, sin consola azul: oculto con mensaje en el asistente.
; Respuestas del GUI vía -AnswersFile; transcript en install.log.
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_LOCAL_SOURCE='{app}\bundle'; $env:MAG_OFFLINE_DEPS='{app}\bundle\deps'; & '{app}\bundle\scripts\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt'"""; \
  Description: "Ejecutar la instalación"; \
  Flags: runhidden waituntilterminated; \
  StatusMsg: "Instalando MultiAgentG (descargas y compilación, varios minutos)…"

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

procedure DesinstalarResto(ClaveCorta: String);
var
  Clave, Desinstalador: String;
  Codigo: Integer;
begin
  Clave := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\' + ClaveCorta;
  Desinstalador := '';
  if not RegQueryStringValue(HKCU, Clave, 'UninstallString', Desinstalador) then
    RegQueryStringValue(HKLM, Clave, 'UninstallString', Desinstalador);
  if Desinstalador <> '' then
    Exec(RemoveQuotes(Desinstalador), '/SILENT /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, Codigo);
end;

function InitializeSetup(): Boolean;
var
  Previa, Desinstalador, Actual: String;
  Codigo: Integer;
begin
  Result := True;
  Actual := '{#AppVersion}';
  // Restos de AppIds viejos (sin AppId fijo, canales beta/dev): una sola
  // entrada en "Agregar o quitar programas", se limpian en silencio.
  DesinstalarResto('MultiAgentG_is1');
  DesinstalarResto('{BF6A7776-354C-4771-B477-CAD58E1D1B80}_is1');
  DesinstalarResto('{E605F57B-8E6A-4869-942A-05ABE66CF11B}_is1');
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

var
  ProgramsPage: TWizardPage;
  ProgramsList: TNewListBox;
  BrainPage: TInputOptionWizardPage;
  ProviderPage: TInputOptionWizardPage;
  KeyPage: TInputQueryWizardPage;

function DetectVersion(const Cmd, Args: String): String;
var
  Tmp: String;
  Contenido: AnsiString;
  Codigo: Integer;
begin
  Result := '';
  Tmp := ExpandConstant('{tmp}\mag-det.txt');
  try
    if Exec('cmd.exe', '/c ""' + Cmd + '" ' + Args + ' > "' + Tmp + '" 2>&1', '', SW_HIDE, ewWaitUntilTerminated, Codigo) then
    begin
      if LoadStringFromFile(Tmp, Contenido) then
        Result := Trim(Copy(Contenido, 1, 80));
    end;
  except
  end;
  DeleteFile(Tmp);
end;

function EstadoPrograma(const Nombre, Cmd, Args, Minimo: String): String;
var
  Detectado: String;
begin
  Detectado := DetectVersion(Cmd, Args);
  if (Detectado <> '') and (VersionANumeros(Detectado) >= VersionANumeros(Minimo)) then
    Result := Nombre + ' ' + Minimo + ' — ya lo tienes (' + Detectado + ')'
  else
    Result := Nombre + ' ' + Minimo + ' — se instalará';
end;

procedure RellenarProgramas;
begin
  ProgramsList.Items.Clear;
  ProgramsList.Items.Add(EstadoPrograma('Git', 'git', '--version', '2.47.1'));
  ProgramsList.Items.Add(EstadoPrograma('Python', 'python', '--version', '3.14.0'));
  ProgramsList.Items.Add(EstadoPrograma('uv', 'uv', '--version', '0.12.13'));
  ProgramsList.Items.Add(EstadoPrograma('Node', 'node', '--version', '24.14.1'));
  ProgramsList.Items.Add(EstadoPrograma('Ollama', 'ollama', '--version', '0.34.4'));
end;

procedure InitializeWizard;
begin
  ProgramsPage := CreateCustomPage(wpWelcome, 'Programas', 'Esto se revisa en tu equipo: lo que ya tienes se respeta.');
  ProgramsList := TNewListBox.Create(WizardForm);
  ProgramsList.Parent := ProgramsPage.Surface;
  ProgramsList.SetBounds(0, 0, ProgramsPage.SurfaceWidth, ProgramsPage.SurfaceHeight);

  BrainPage := CreateInputOptionPage(ProgramsPage.ID,
    'Cerebro', 'Elige tu cerebro (única elección con botones).',
    'El resto de la instalación no pregunta nada.', True, False);
  BrainPage.Add('Local (Ollama, en tu máquina)');
  BrainPage.Add('API remota (OpenRouter, Gemini, NVIDIA, OpenAI, Anthropic)');
  BrainPage.Add('Ambos');

  ProviderPage := CreateInputOptionPage(BrainPage.ID,
    'Proveedor API', '¿Con qué proveedor entras?',
    'La clave se pide en la página siguiente y jamás se muestra.', True, False);
  ProviderPage.Add('openrouter');
  ProviderPage.Add('gemini');
  ProviderPage.Add('nvidia');
  ProviderPage.Add('openai');
  ProviderPage.Add('anthropic');

  KeyPage := CreateInputQueryPage(ProviderPage.ID,
    'Clave API', 'Pega tu clave (no se muestra, solo se guarda en tu equipo).', '');
  KeyPage.Add('Clave:', True);
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = ProgramsPage.ID then
    RellenarProgramas();
end;

function CerebroElegido(): String;
begin
  if BrainPage.SelectedValueIndex = 1 then Result := 'api'
  else if BrainPage.SelectedValueIndex = 2 then Result := 'ambos'
  else Result := 'local';
end;

function ProveedorElegido(): String;
begin
  case ProviderPage.SelectedValueIndex of
    1: Result := 'gemini';
    2: Result := 'nvidia';
    3: Result := 'openai';
    4: Result := 'anthropic';
  else
    Result := 'openrouter';
  end;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
var
  Remoto: Boolean;
begin
  Result := False;
  Remoto := (CerebroElegido() = 'api') or (CerebroElegido() = 'ambos');
  if (PageID = ProviderPage.ID) or (PageID = KeyPage.ID) then
    Result := not Remoto;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Respuestas: String;
begin
  Result := True;
  if CurPageID = wpReady then
  begin
    if ((CerebroElegido() = 'api') or (CerebroElegido() = 'ambos')) and (Trim(KeyPage.Values[0]) = '') then
    begin
      MsgBox('Pega tu clave API para continuar (o elige cerebro local).', mbError, MB_OK);
      Result := False;
      exit;
    end;
    Respuestas := 'brain=' + CerebroElegido() + #13#10
      + 'provider=' + ProveedorElegido() + #13#10
      + 'key=' + KeyPage.Values[0] + #13#10;
    SaveStringToFile(ExpandConstant('{tmp}\mag-answers.txt'), Respuestas, False);
  end;
  if CurPageID = wpFinished then
  begin
    // Prueba fresca: el marcador lo escribe esta misma instalación al final.
    // Un mag.exe viejo no cuela.
    if not FileExists(ExpandConstant('{app}\instalar-ok.txt')) then
    begin
      WizardForm.FinishedHeadingLabel.Caption := 'La instalación no se completó';
      WizardForm.FinishedLabel.Caption := 'Algo falló a mitad del proceso y el programa no quedó instalado. Vuelve a instalar sin cerrar ninguna ventana hasta el final. Detalle técnico en install.log de la carpeta de datos.';
      MsgBox('La instalación no se completó: el programa no quedó instalado. Vuelve a instalar sin cerrar ninguna ventana hasta el final.', mbError, MB_OK);
      Result := False;
      exit;
    end;
  end;
end;
