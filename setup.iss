[Setup]
AppName=KSKCET Library Management System
AppVersion=1.1.1
DefaultDirName={pf}\KSKCET Library
DefaultGroupName=KSKCET Library
OutputBaseFilename=KSKCET_Library_Setup
Compression=lzma
SolidCompression=yes
LicenseFile=LICENSE.txt
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\app.exe

[Files]
Source: "dist\KSKCET_Library\*"; DestDir: "{app}"; Flags: recursesubdirs

[Icons]
Name: "{group}\KSKCET Library"; Filename: "{app}\app.exe"
Name: "{commondesktop}\KSKCET Library"; Filename: "{app}\app.exe"

[Run]
Filename: "{app}\app.exe"; Description: "Launch KSKCET Library"; Flags: nowait postinstall skipifsilent
