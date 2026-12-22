; Instalador de Windows sin permisos de administrador. Uso: iscc /DVersion=1.2.0 packaging\windows.iss
[Setup]
AppId={{6B0D2C5E-6B7A-4B0C-9C39-3B1D6B2F5A10}
AppName=Impresión
AppVersion={#Version}
AppPublisherURL=https://github.com/nfabondano/impresion
DefaultDirName={localappdata}\Programs\Impresion
DefaultGroupName=Impresión
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=Impresion-Windows
UninstallDisplayIcon={app}\Impresion.exe
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Files]
Source: "..\dist\impresion\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Impresión"; Filename: "{app}\Impresion.exe"
Name: "{autodesktop}\Impresión"; Filename: "{app}\Impresion.exe"

[Run]
Filename: "{app}\Impresion.exe"; Description: "Abrir Impresión"; Flags: nowait postinstall skipifsilent
