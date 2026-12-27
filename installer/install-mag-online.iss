; install-mag-online.iss — Setup de MultiAgentG con Inno Setup 6.
;
; Instalador único del producto (mismo AppId siempre). Lleva dentro la ventana de
; la aplicación (MultiAgentG.exe, ya compilada) y el motor de instalación
; (scripts/install-mag.ps1 + installer/third_party.toml), así que lo que se
; instala es lo que se firmó: el script ya no se descarga de `main` (P-029).
; Pesa unos 4 MB. El resto sí se descarga, pieza a pieza, con versiones
; pineadas y sha256 de installer/third_party.toml: nada flota a «latest».
; Cada fase es una entrada [Run] con su StatusMsg en esta GUI y solo corre si la
; anterior dejó su marca (reanudable: volver a lanzar el setup).
; MAG_STATUS_FILE lleva la marca de fin a {tmp}.
;
; Compilar con scripts/build-setup.ps1 (compila la ventana con Rust, fija la
; versión del programa a un commit y llama a ISCC). A mano:
;   ISCC /DMagRef=<commit> /DDesktopExe=<ruta al exe> installer\install-mag-online.iss
; → installer\Output\setup-MultiAgentG-online-*.exe. El exe NO se commitea.

#define AppVersion "6.2.495"

; Commit o etiqueta que F1 deja en el equipo; sin él, una compilación de
; desarrollo sigue la rama principal.
#ifndef MagRef
  #define MagRef "main"
#endif
#define AppName "MultiAgentG"
; La ventana de escritorio compilada (cargo build --release en desktop-tauri).
#ifndef DesktopExe
  #define DesktopExe "..\desktop-tauri\target\release\multiagentg-desktop.exe"
#endif

[Setup]
AppId={{D0334E99-01AA-4BAE-A882-61C4C96FE09D}
AppName=MultiAgentG
AppVersion={#AppVersion}
AppPublisher=MultiAgentG
DefaultDirName={localappdata}\MultiAgentG\setup
OutputDir=Output
OutputBaseFilename=setup-MultiAgentG-online-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
PrivilegesRequired=lowest
; El mismo mutex que toma la ventana: con ella abierta el setup lo avisa y espera.
AppMutex=Local\MultiAgentG.Desktop
ArchitecturesAllowed=x64compatible
ShowLanguageDialog=no
DisableDirPage=no

[Messages]
FinishedHeadingLabel=MultiAgentG está listo
FinishedLabel=La instalación terminó. Usa el acceso "MultiAgentG Doctor" para comprobarlo.

[Files]
; La ventana de la aplicación, ya compilada. Nada se compila en el equipo del
; usuario (P-025).
Source: "{#DesktopExe}"; DestDir: "{app}"; DestName: "MultiAgentG.exe"; Flags: ignoreversion
; El motor de instalación va dentro del setup, no se descarga (P-029).
Source: "..\scripts\install-mag.ps1"; DestDir: "{app}\motor"; Flags: ignoreversion
Source: "third_party.toml"; DestDir: "{app}\motor"; Flags: ignoreversion

[Icons]
Name: "{group}\MultiAgentG"; Filename: "{app}\MultiAgentG.exe"; WorkingDir: "{app}"; Comment: "Abrir MultiAgentG"
Name: "{group}\MultiAgentG Doctor"; Filename: "{%USERPROFILE}\MultiAgentG\.venv\Scripts\mag.exe"; Parameters: "doctor"; WorkingDir: "{%USERPROFILE}\MultiAgentG"; Comment: "Chequeo del entorno (6 comprobaciones)"
Name: "{group}\Carpeta de instalación"; Filename: "{app}"; Comment: "Abrir la carpeta de instalación"
Name: "{group}\Desinstalar"; Filename: "{uninstallexe}"
Name: "{autodesktop}\MultiAgentG"; Filename: "{app}\MultiAgentG.exe"; WorkingDir: "{app}"; Tasks: escritorio; Comment: "Abrir MultiAgentG"

[Registry]
; Deep link mag://: abre la ventana de la aplicación instalada.
Root: HKCU; Subkey: "Software\Classes\mag"; ValueType: string; ValueName: ""; ValueData: "URL:MultiAgentG"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\mag"; ValueType: string; ValueName: "URL Protocol"; ValueData: ""; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\mag\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\MultiAgentG.exe"""; Flags: uninsdeletekey

[Tasks]
Name: escritorio; Description: "Crear acceso directo en el escritorio"; GroupDescription: "Accesos directos:"; Flags: checkedonce

[Run]
; El motor va dentro del setup ({app}\motor); sin MAG_LOCAL_SOURCE F1 clona el
; repositorio y lo deja en MAG_RELEASE_REF. Una entrada
; por fase: cada una enseña su StatusMsg en esta GUI y solo corre si la
; anterior dejó su marca (instalación reanudable). Todo oculto; fuera no
; sale ninguna otra ventana. MAG_STATUS_FILE lleva la marca de fin a {tmp}.
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; $env:MAG_APP_EXE='{app}\MultiAgentG.exe'; $env:MAG_RELEASE_REF='{#MagRef}'; & '{app}\motor\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F0"""; \
  Flags: runhidden waituntilterminated; \
  StatusMsg: "Paso 0 de 8: comprobando el equipo…"
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; $env:MAG_APP_EXE='{app}\MultiAgentG.exe'; $env:MAG_RELEASE_REF='{#MagRef}'; & '{app}\motor\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F1"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 1 de 8: preparando la carpeta…"; Check: CheckF1
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; $env:MAG_APP_EXE='{app}\MultiAgentG.exe'; $env:MAG_RELEASE_REF='{#MagRef}'; & '{app}\motor\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F2"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 2 de 8: instalando Python y uv…"; Check: CheckF2
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; $env:MAG_APP_EXE='{app}\MultiAgentG.exe'; $env:MAG_RELEASE_REF='{#MagRef}'; & '{app}\motor\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F3"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 3 de 8: instalando las piezas…"; Check: CheckF3
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; $env:MAG_APP_EXE='{app}\MultiAgentG.exe'; $env:MAG_RELEASE_REF='{#MagRef}'; & '{app}\motor\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F4"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 4 de 8: preparando la ventana…"; Check: CheckF4
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; $env:MAG_APP_EXE='{app}\MultiAgentG.exe'; $env:MAG_RELEASE_REF='{#MagRef}'; & '{app}\motor\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F5"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 5 de 8: instalando el cerebro local…"; Check: CheckF5
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; $env:MAG_APP_EXE='{app}\MultiAgentG.exe'; $env:MAG_RELEASE_REF='{#MagRef}'; & '{app}\motor\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F6"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 6 de 8: eligiendo tu cerebro…"; Check: CheckF6
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; $env:MAG_APP_EXE='{app}\MultiAgentG.exe'; $env:MAG_RELEASE_REF='{#MagRef}'; & '{app}\motor\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F7"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 7 de 8: probando que todo arranca…"; Check: CheckF7
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; $env:MAG_APP_EXE='{app}\MultiAgentG.exe'; $env:MAG_RELEASE_REF='{#MagRef}'; & '{app}\motor\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F8"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 8 de 8: dejando la aplicación lista…"; Check: CheckF8

[UninstallDelete]
; El desinstalador quita {app}; RepoDir/StateDir solo si el usuario
; acepta borrar sus configuraciones personales (ver [Code]).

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
    Parte := '';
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
  // /UPGRADE=1: es una actualización, no una desinstalación: el desinstalador
  // no pregunta ni toca las configuraciones del usuario (P-036).
  if Desinstalador <> '' then
    Exec(RemoveQuotes(Desinstalador), '/SILENT /NORESTART /UPGRADE=1', '', SW_HIDE, ewWaitUntilTerminated, Codigo);
end;

// --- El servicio de segundo plano (`mag service`) ---
// Ejecuta el programa que se va a cambiar o a borrar y usa la carpeta de estado:
// se para antes de tocar nada y, si no se deja, no se toca nada. `mag service
// stop` solo para el servicio que arrancó el usuario; con la ventana o un
// `mag server` abiertos se niega, y entonces los tiene que cerrar él.
var
  ServicioParado: Boolean;

function MagInstalado(): String;
begin
  Result := ExpandConstant('{%USERPROFILE}\MultiAgentG\.venv\Scripts\mag.exe');
end;

function OrdenAlServicio(const Orden, Carpeta: String; var Texto: String): Integer;
var
  Salida: String;
  Contenido: AnsiString;
begin
  Texto := '';
  Salida := ExpandConstant('{tmp}\mag-servicio.txt');
  if not Exec(ExpandConstant('{cmd}'), '/d /s /c "set "MULTIAGENTG_HOME=' + Carpeta + '" && "' + MagInstalado() + '" service ' + Orden + ' > "' + Salida + '" 2>&1"', '', SW_HIDE, ewWaitUntilTerminated, Result) then
    Result := -1;
  if LoadStringFromFile(Salida, Contenido) then
    Texto := Trim(String(Contenido));
  DeleteFile(Salida);
end;

function PararServicioDe(const Carpeta: String; var Motivo: String): Boolean;
begin
  if (OrdenAlServicio('status', Carpeta, Motivo) = 0) and (Motivo = 'running') then
    ServicioParado := True;
  // Una versión sin `mag service` sale con 2, y un programa roto con lo que sea:
  // ninguno de los dos tiene un servicio que parar. El que se niega lo dice.
  Result := (OrdenAlServicio('stop', Carpeta, Motivo) = 0) or (Pos('error: ', Motivo) = 0);
end;

function PararServicio(var Motivo: String): Boolean;
var
  Carpeta, Elegida: String;
begin
  Result := True;
  Motivo := '';
  if not FileExists(MagInstalado()) then
    exit;
  Carpeta := ExpandConstant('{%USERPROFILE}\.multiagentg');
  Result := PararServicioDe(Carpeta, Motivo);
  Elegida := GetEnv('MULTIAGENTG_HOME');
  if Result and (Elegida <> '') and (CompareText(Elegida, Carpeta) <> 0) then
    Result := PararServicioDe(Elegida, Motivo);
end;
// --- Fin del servicio ---

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Motivo: String;
begin
  Result := '';
  if not PararServicio(Motivo) then
    Result := 'MultiAgentG está en marcha y no se ha cambiado nada. Ciérralo y vuelve a intentarlo.' + #13#10#13#10 + Motivo;
end;

function InitializeUninstall(): Boolean;
var
  Motivo: String;
begin
  // También en silencio y con /UPGRADE=1: sin esto el servicio seguía vivo sobre
  // un programa borrado, y ya no había orden que lo parara.
  Result := PararServicio(Motivo);
  if (not Result) and (not UninstallSilent) then
    MsgBox('MultiAgentG está en marcha y no se ha desinstalado nada. Ciérralo y vuelve a intentarlo.' + #13#10#13#10 + Motivo, mbError, MB_OK);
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
      Exec(RemoveQuotes(Desinstalador), '/SILENT /NORESTART /UPGRADE=1', '', SW_HIDE, ewWaitUntilTerminated, Codigo);
  end;
end;

procedure DeinitializeSetup();
begin
  // P-030: el asistente guarda la clave del proveedor en {tmp}\mag-answers.txt
  // desde que se contesta hasta que F6 la consume; F6 (el motor) borra el
  // fichero al terminar, bien o mal. Si la instalación aborta antes de F6 o el
  // proceso muere, la clave no puede quedarse en claro: se borra también al
  // salir del setup.
  DeleteFile(ExpandConstant('{tmp}\mag-answers.txt'));
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Estado, Repo, Motivo: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    // Una actualización llama al desinstalador anterior con /UPGRADE=1: no se
    // pregunta nada y no se toca ni un fichero del usuario (P-036). Un
    // desinstalador silencioso (winget, un administrador) tampoco pregunta: el
    // cuadro de Sí/No no se suprime ni con /SUPPRESSMSGBOXES y dejaría el
    // desinstalador esperando a nadie; en silencio, lo del usuario se queda.
    if (ExpandConstant('{param:UPGRADE|0}') = '1') or UninstallSilent then
      exit;
    Estado := ExpandConstant('{%USERPROFILE}\.multiagentg');
    Repo := ExpandConstant('{%USERPROFILE}\MultiAgentG');
    if MsgBox('¿Borrar también tus configuraciones personales (cerebros, hooks, skills, MCPs, claves)?' + #13#10 + 'No = se guardan para la próxima instalación.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
    begin
      // Pudo arrancarse mientras se desinstalaba: su carpeta no se borra debajo.
      if not PararServicio(Motivo) then
      begin
        MsgBox('MultiAgentG está en marcha: tus configuraciones se han conservado.' + #13#10#13#10 + Motivo, mbError, MB_OK);
        exit;
      end;
      DelTree(Estado, True, True, True);
      // La carpeta del programa solo si la creó el instalador (F1 le deja una
      // marca): `MultiAgentG` en el perfil puede ser un clon del usuario.
      if FileExists(Repo + '\.mag-instalado-por-el-setup') then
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

function SetTimer(hWnd: LongWord; nIDEvent, uElapse: LongWord; lpTimerFunc: LongWord): LongWord;
  external 'SetTimer@user32.dll stdcall';
function KillTimer(hWnd: LongWord; uIDEvent: LongWord): LongWord;
  external 'KillTimer@user32.dll stdcall';

function MarcaFase(const Marca: String): Boolean;
begin
  Result := FileExists(ExpandConstant('{%USERPROFILE}\.multiagentg\.mag-install\' + Marca + '.ok'));
end;

function CheckF1: Boolean;
begin
  Result := MarcaFase('f0');
end;

function CheckF2: Boolean;
begin
  Result := MarcaFase('f1-repo');
end;

function CheckF3: Boolean;
begin
  Result := MarcaFase('f2-python-uv');
end;

function CheckF4: Boolean;
begin
  Result := MarcaFase('f3-sync');
end;

function CheckF5: Boolean;
begin
  Result := MarcaFase('f4-node-ui');
end;

function CheckF6: Boolean;
begin
  Result := MarcaFase('f5-ollama');
end;

function CheckF7: Boolean;
begin
  Result := MarcaFase('f6-wizard');
end;

function CheckF8: Boolean;
begin
  Result := MarcaFase('f7-smoke');
end;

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
  if (CurPageID = wpFinished) and ServicioParado then
    WizardForm.FinishedLabel.Caption := WizardForm.FinishedLabel.Caption + #13#10#13#10 + 'El servicio en segundo plano se paró para actualizar. Arráncalo otra vez con: mag service start';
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
    // Prueba fresca: el marcador lo escribe esta misma instalación al final
    // (ps1 con MAG_STATUS_FILE, en {tmp}). Un mag.exe viejo no cuela.
    if not FileExists(ExpandConstant('{tmp}\instalar-ok.txt')) then
    begin
      WizardForm.FinishedHeadingLabel.Caption := 'La instalación no se completó';
      WizardForm.FinishedLabel.Caption := 'Algo falló a mitad del proceso y el programa no quedó instalado. Vuelve a instalar sin cerrar ninguna ventana hasta el final. Detalle técnico en install.log de la carpeta de datos.';
      MsgBox('La instalación no se completó: el programa no quedó instalado. Vuelve a instalar sin cerrar ninguna ventana hasta el final.', mbError, MB_OK);
      Result := False;
      exit;
    end;
  end;
end;
