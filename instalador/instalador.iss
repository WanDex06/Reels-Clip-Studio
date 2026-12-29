; Lo ejecuta construir.ps1, que pasa Origen, Tools, Icono y la carpeta de salida
#define Nombre "Reels Clip Studio"
#define Version "2.0.0"
[Setup]
AppId={{6E0B4C7A-52E1-4C0B-9E57-2B8B7E5A41D3}
AppName={#Nombre}
AppVersion={#Version}
AppVerName={#Nombre} {#Version}
DefaultDirName={autopf}\ReelsClipStudio
DisableProgramGroupPage=yes
; Solo para este usuario: no pide administrador y yt-dlp puede actualizarse solo
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
AppMutex=ReelsClipStudioApp
SetupIconFile={#Icono}
UninstallDisplayIcon={app}\ReelsClipStudio.exe
OutputBaseFilename=ReelsClipStudio-Setup
WizardStyle=modern
SolidCompression=yes
#ifdef Rapido
Compression=lzma2/fast
#else
Compression=lzma2/normal
LZMADictionarySize=262144
LZMAUseSeparateProcess=yes
#endif
[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
[Tasks]
Name: "escritorio"; Description: "{cm:CreateDesktopIcon}"
[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
[Files]
Source: "{#Origen}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "{#Tools}\*"; DestDir: "{app}\tools"; Flags: ignoreversion
[Icons]
Name: "{autoprograms}\{#Nombre}"; Filename: "{app}\ReelsClipStudio.exe"
Name: "{autodesktop}\{#Nombre}"; Filename: "{app}\ReelsClipStudio.exe"; Tasks: escritorio
[Run]
Filename: "{app}\ReelsClipStudio.exe"; Description: "{cm:LaunchProgram,{#Nombre}}"; Flags: nowait postinstall skipifsilent
[UninstallDelete]
Type: files; Name: "{app}\tools\yt-dlp.exe*"
[Code]
const
  K = 'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
function TieneWebView2: Boolean;
var V: String;
begin
  Result := (RegQueryStringValue(HKLM32, 'SOFTWARE\' + K, 'pv', V) or RegQueryStringValue(HKCU, 'Software\' + K, 'pv', V)) and (V <> '') and (V <> '0.0.0.0');
end;
function InitializeSetup: Boolean;
begin
  Result := True;
  if not TieneWebView2 then
    SuppressibleMsgBox('Esta PC no tiene Microsoft Edge WebView2, que la app necesita para mostrar su ventana.' + #13#10 + 'Puedes seguir, pero instálalo desde el sitio de Microsoft antes de abrirla.', mbInformation, MB_OK, IDOK);
end;
