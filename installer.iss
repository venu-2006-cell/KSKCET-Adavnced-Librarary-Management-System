[Setup]
AppName=KSKCET Library Management System
AppVersion=1.0
AppPublisher=KSKCET
DefaultDirName={pf}\KSKCET Library
DefaultGroupName=KSKCET Library

OutputBaseFilename=KSKCET_Library_Setup
OutputDir=Output

Compression=lzma
SolidCompression=yes

LicenseFile=LICENSE.txt
InfoBeforeFile=README.txt

SetupIconFile=icon.ico
UninstallDisplayIcon={app}\app.exe

WizardImageFile=campus.bmp
WizardImageStretch=yes

DisableProgramGroupPage=yes
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "dist\app\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "README.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "icon.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\KSKCET Library"; Filename: "{app}\app.exe"; WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"
Name: "{commondesktop}\KSKCET Library"; Filename: "{app}\app.exe"; WorkingDir: "{app}"; IconFilename: "{app}\icon.ico"
Name: "{group}\README"; Filename: "{app}\README.txt"

[Run]
Filename: "{app}\app.exe"; Description: "Launch KSKCET Library"; Flags: nowait postinstall skipifsilent
Filename: "{app}\README.txt"; Description: "View README"; Flags: postinstall shellexec skipifsilent