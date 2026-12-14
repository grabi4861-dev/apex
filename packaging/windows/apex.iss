; Inno Setup script for APEX Desktop (Windows 10/11 x64)
; Build on Windows via: .\packaging\windows\build_windows.ps1

#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif

#define MyAppName "APEX"
#define MyAppPublisher "LinuxSujith"
#define MyAppExeName "APEX.exe"
#define MyAppURL "https://apex-six-xi.vercel.app"

[Setup]
AppId={{7B2E4E9C-1D6F-4C2B-9E8A-5A429A0B1C22}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/docs
DefaultDirName={localappdata}\APEX
DefaultGroupName=APEX
DisableProgramGroupPage=yes
OutputDir=..\..\dist
OutputBaseFilename=APEX-Setup-{#MyAppVersion}-win64
SetupIconFile=..\..\assets\apex_icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName=APEX — Autonomous Personal Executive
VersionInfoVersion={#MyAppVersion}.0
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription=APEX Autonomous Personal Executive Desktop Assistant
Compression=lzma
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"
Name: "startup"; Description: "Launch APEX automatically when signing into Windows"; GroupDescription: "Startup:"

[Files]
Source: "..\..\dist\win_stage\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\APEX"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall APEX"; Filename: "{uninstallexe}"
Name: "{autodesktop}\APEX"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "APEX"; ValueData: """{app}\{#MyAppExeName}"" --background"; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch APEX"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\APEX\run"
