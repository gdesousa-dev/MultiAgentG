; install-mag.iss — Instalador Inno Setup profesional para MultiAgentG
; Similar a Devin Desktop: un solo .exe que descarga la app precompilada
; desde GitHub releases y la instala directamente.

#define AppName "MultiAgentG"
#define AppVersion "0.1.0"
#define AppPublisher "MultiAgentG"
#define AppURL "https://github.com/gdesousa-dev/MultiAgentG"
#define AppExeName "MultiAgentG.exe"
#define GitHubRepo "gdesousa-dev/MultiAgentG"

[Setup]
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
AppUpdatesURL={#AppURL}
DefaultDirName={localappdata}\MultiAgentG
DefaultGroupName={#AppName}
AllowNoIcons=yes
OutputBaseFilename=MultiAgentG-Setup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
InternalCompressLevel=max
UninstallDisplayIcon={app}\{#AppExeName}
PrivilegesRequired=lowest
; No requiere elevación (instala en LOCALAPPDATA del usuario)
CreateAppDir=yes

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "english"; MessagesFile: "compiler:Languages\English.isl"

[Files]
; La app precompilada se descarga desde GitHub releases
Source: "{tmp}\MultiAgentG_*.exe"; DestDir: "{app}"; Flags: external ignoreversion
; Icono
Source: "..\desktop-tauri\icons\icon.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; Icono en Desktop
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\icon.ico"; Comment: "MultiAgentG - Agente de ejecución de código en local"
; Icono en Start Menu
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"; IconFilename: "{app}\icon.ico"; Comment: "MultiAgentG - Agente de ejecución de código en local"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"

[Run]
; Abrir la aplicación al final (opcional)
Filename: "{app}\{#AppExeName}"; Description: "Ejecutar MultiAgentG"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
var
  DownloadPage: TDownloadWizardPage;

procedure InitializeWizard;
begin
  ; Crear página de descarga para la app precompilada
  DownloadPage := CreateDownloadPage(SetupMessage(msgWizardPreparing), SetupMessage(msgPreparingDesc), nil);
  DownloadPage.ShowBaseNameInsteadOfUrl := True;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  
  ; Antes de la instalación, descargar la app precompilada desde GitHub releases
  if CurPageID = wpReady then begin
    DownloadPage.Clear;
    
    ; Descargar la app precompilada desde GitHub releases
    DownloadPage.Add(
      'https://github.com/{#GitHubRepo}/releases/download/v{#AppVersion}/MultiAgentG_{#AppVersion}_x64-setup.exe',
      'MultiAgentG_{#AppVersion}_x64-setup.exe',
      ''
    );
    
    DownloadPage.Show;
    try
      try
        DownloadPage.Download;
        Result := True;
      except
        SuppressExceptionMsg;
        Result := False;
      end;
    finally
      DownloadPage.Hide;
    end;
  end;
end;
