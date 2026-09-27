; install-mag-online.iss — Setup PEQUEÑO online de MultiAgentG con Inno Setup 6.
;
; Gemelo de installer/mag.iss (mismo producto: mismo AppId y versión, misma
; UX de páginas). Diferencias: NO empaqueta nada (pesa ~1 MB); descarga el
; motor scripts/install-mag.ps1 de main (igual que F1 clona main) y lo
; ejecuta oculto; el ps1 detecta lo que falta y descarga+instala pieza a
; pieza (versiones pineadas y sha256 de installer/third_party.toml: nada
; flota a "latest"). Cada fase es una entrada [Run] con su StatusMsg en
; esta GUI y solo corre si la anterior dejó su marca (reanudable).
; MAG_STATUS_FILE lleva la marca de fin a {tmp}.
; Compilar: ISCC installer\install-mag-online.iss  →  installer\Output\setup-MultiAgentG-online-*.exe
; El exe NO se commitea (ver .gitignore).

#define AppVersion "6.2.56"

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
ArchitecturesAllowed=x64compatible
ShowLanguageDialog=no
DisableDirPage=no

[Messages]
FinishedHeadingLabel=MultiAgentG está listo
FinishedLabel=La instalación terminó. Usa el acceso "MultiAgentG Doctor" para comprobarlo.

[Files]
; Sin ficheros propios: el motor se descarga en [Code] a {tmp} y los
; accesos los deja el ps1 (F8) y el propio instalador de la app.

[Icons]
Name: "{group}\MultiAgentG"; Filename: "{%USERPROFILE}\MultiAgentG\.venv\Scripts\mag.exe"; Parameters: "server --app"; WorkingDir: "{%USERPROFILE}\MultiAgentG"; Comment: "Abrir MultiAgentG (un solo programa)"
Name: "{group}\MultiAgentG Doctor"; Filename: "{%USERPROFILE}\MultiAgentG\.venv\Scripts\mag.exe"; Parameters: "doctor"; WorkingDir: "{%USERPROFILE}\MultiAgentG"; Comment: "Chequeo del entorno (6 comprobaciones)"
Name: "{group}\Carpeta de instalación"; Filename: "{app}"; Comment: "Abrir la carpeta de instalación"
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
; Motor descargado en [Code]; sin MAG_LOCAL_SOURCE F1 clona main. Una entrada
; por fase: cada una enseña su StatusMsg en esta GUI y solo corre si la
; anterior dejó su marca (instalación reanudable). Todo oculto; fuera no
; sale ninguna otra ventana. MAG_STATUS_FILE lleva la marca de fin a {tmp}.
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; & '{tmp}\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F0"""; \
  Flags: runhidden waituntilterminated; \
  StatusMsg: "Paso 0 de 8: comprobando el equipo…"
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; & '{tmp}\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F1"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 1 de 8: preparando la carpeta…"; Check: CheckF1
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; & '{tmp}\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F2"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 2 de 8: instalando Python y uv…"; Check: CheckF2
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; & '{tmp}\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F3"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 3 de 8: instalando las piezas…"; Check: CheckF3
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; & '{tmp}\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F4"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 4 de 8: preparando la ventana…"; Check: CheckF4
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; & '{tmp}\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F5"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 5 de 8: instalando el cerebro local…"; Check: CheckF5
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; & '{tmp}\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F6"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 6 de 8: eligiendo tu cerebro…"; Check: CheckF6
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; & '{tmp}\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F7"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 7 de 8: probando que todo arranca…"; Check: CheckF7
Filename: "powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""$env:MAG_STATUS_FILE='{tmp}\mag-phase.txt'; & '{tmp}\install-mag.ps1' -AnswersFile '{tmp}\mag-answers.txt' -Phase F8"""; \
  Flags: runhidden waituntilterminated; StatusMsg: "Paso 8 de 8: construyendo la aplicación…"; Check: CheckF8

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
  DownloadPage: TDownloadWizardPage;

function SetTimer(hWnd: LongWord; nIDEvent, uElapse: LongWord; lpTimerFunc: LongWord): LongWord;
  external 'SetTimer@user32.dll stdcall';
function KillTimer(hWnd: LongWord; uIDEvent: LongWord): LongWord;
  external 'KillTimer@user32.dll stdcall';

function MarcaFase(const Marca: String): Boolean;
begin
  Result := FileExists(ExpandConstant('{localappdata}\MultiAgentG\.mag-install\' + Marca + '.ok'));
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

  DownloadPage := CreateDownloadPage(SetupMessage(msgWizardPreparing), SetupMessage(msgPreparingDesc), nil);
  DownloadPage.ShowBaseNameInsteadOfUrl := True;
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
    // Motor: se descarga de main (igual que F1 clona main); el ps1 verifica
    // cada pieza tercera contra el manifiesto pineado.
    DownloadPage.Clear;
    DownloadPage.Add(
      'https://raw.githubusercontent.com/gdesousa-dev/MultiAgentG/main/scripts/install-mag.ps1',
      'install-mag.ps1',
      ''
    );
    DownloadPage.Show;
    try
      try
        DownloadPage.Download;
      except
        MsgBox('No se pudo descargar el motor de instalación. Revisa tu conexión y reintenta.', mbError, MB_OK);
        Result := False;
        exit;
      end;
    finally
      DownloadPage.Hide;
    end;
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
