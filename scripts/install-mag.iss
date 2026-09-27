; install-mag.iss — Instalador Inno Setup para MultiAgentG.
; Un solo .exe que descarga la app precompilada desde GitHub releases
; y ejecuta su instalador en silencio.
; Al publicar una versión nueva, subir AppVersion y la URL de descarga.

#define AppName "MultiAgentG"
#define AppVersion "0.1.0"
#define AppPublisher "MultiAgentG"
#define AppURL "https://github.com/gdesousa-dev/MultiAgentG"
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
UninstallDisplayIcon={uninstallexe}
PrivilegesRequired=lowest
; No requiere elevación (instala en LOCALAPPDATA del usuario)
CreateAppDir=yes

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Files]
; Sin ficheros propios: el instalador de la app se descarga a {tmp}
; en [Code] y se ejecuta en [Run]. Los accesos directos los crea
; el propio instalador de la app.

[Icons]
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"

[Run]
; Ejecuta el instalador de la app descargado en silencio y espera a que termine.
Filename: "{tmp}\MultiAgentG_{#AppVersion}_x64-setup.exe"; Parameters: "/S"; StatusMsg: "Instalando MultiAgentG..."; Flags: waituntilterminated

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
var
  DownloadPage: TDownloadWizardPage;

procedure InitializeWizard;
begin
  // Crear página de descarga para la app precompilada
  DownloadPage := CreateDownloadPage(SetupMessage(msgWizardPreparing), SetupMessage(msgPreparingDesc), nil);
  DownloadPage.ShowBaseNameInsteadOfUrl := True;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  
  // Antes de la instalación, descargar la app precompilada desde GitHub releases
  if CurPageID = wpReady then begin
    DownloadPage.Clear;
    
    // Descargar la app precompilada desde GitHub releases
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
        MsgBox('No se pudo descargar la app. Revisa tu conexion y reintenta.', mbError, MB_OK);
        Result := False;
        exit;
      end;
    finally
      DownloadPage.Hide;
    end;
  end;
end;
