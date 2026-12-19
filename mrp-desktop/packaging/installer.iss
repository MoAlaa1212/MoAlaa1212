; Windows installer for ReThinking MRP (Inno Setup 6).
; Build: iscc /DAppVersion=0.5.1 packaging\installer.iss   (after packaging\build_exe.py)
; Output: dist\MRP-Setup.exe
;
; Installs for the current user (no admin rights needed) into
; %LOCALAPPDATA%\Programs\MRP, adds "MRP" shortcuts with the ReThinking emblem to the
; desktop and Start menu, and registers an uninstaller. The database lives separately in
; %LOCALAPPDATA%\MRP, so uninstalling or updating keeps your data.

#ifndef AppVersion
  #define AppVersion "0.5.1"
#endif

[Setup]
AppId={{6E0C1F3A-5B7D-4C2E-9A61-7D2B8E4F1A90}
AppName=MRP
AppVersion={#AppVersion}
AppVerName=MRP {#AppVersion}
AppPublisher=ReThinking
DefaultDirName={localappdata}\Programs\MRP
DefaultGroupName=MRP
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=MRP-Setup
SetupIconFile=..\src\mrp_app\ui\assets\emblem.ico
UninstallDisplayIcon={app}\MRP.exe
UninstallDisplayName=MRP
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\MRP\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userdesktop}\MRP"; Filename: "{app}\MRP.exe"; IconFilename: "{app}\MRP.exe"; Tasks: desktopicon
Name: "{userprograms}\MRP"; Filename: "{app}\MRP.exe"; IconFilename: "{app}\MRP.exe"

[Run]
Filename: "{app}\MRP.exe"; Description: "Start MRP now"; Flags: nowait postinstall skipifsilent
