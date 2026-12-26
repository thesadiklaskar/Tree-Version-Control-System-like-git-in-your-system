#define MyAppName "TreeVCS"
#define MyAppVersion "2.0.0"
#define MyAppPublisher "Sadik Laskar"
#define MyAppURL "https://github.com/thesadiklaskar/Tree-Version-Control-System-like-git-in-your-system"
#define MyAppExeName "tree.exe"
#define MyAppOutputBaseFilename "tree_installer_v2.0.0"

[Setup]
; App Identification & Metadata
AppId={{A3D89E74-8422-4B2E-9FBA-4A8E0D1B2C3D}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion} — Built & Licensed by {#MyAppPublisher}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
AppCopyright=Copyright (C) 2026 {#MyAppPublisher}

; Windows File Properties
VersionInfoCompany={#MyAppPublisher}
VersionInfoCopyright=Copyright (C) 2026 {#MyAppPublisher}
VersionInfoDescription=TreeVCS Setup Installer — Built & Licensed by {#MyAppPublisher}
VersionInfoOriginalFileName={#MyAppOutputBaseFilename}.exe
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}
VersionInfoVersion=2.0.0.0

; Installation Directories, Terms & Output Options
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=..\TERMS_AND_POLICIES.txt
OutputDir=..\releases\v2.0.0
OutputBaseFilename={#MyAppOutputBaseFilename}
SetupIconFile=..\scripts\app_icon.ico
UninstallDisplayIcon={app}\app_icon.ico
Compression=lzma2
SolidCompression=no
WizardStyle=modern
ShowLanguageDialog=no
PrivilegesRequired=admin
ChangesEnvironment=yes
ChangesAssociations=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
WelcomeLabel1=Welcome to the {#MyAppName} Setup Wizard
WelcomeLabel2=This will install {#MyAppName} v{#MyAppVersion} on your computer.%n%nBuilt & Licensed by: {#MyAppPublisher}%nRepository: {#MyAppURL}%n%nTreeVCS automatically configures the `tree` CLI, `.treeignore` file icons, and seamless GitHub integration.%n%nClick Next to view the Terms, License, and Privacy Policy.
LicenseLabel=Please review the Terms, License, and Privacy Policy (Built & Licensed by {#MyAppPublisher}):

[Tasks]
Name: "modpath"; Description: "Add TreeVCS to System PATH (Required so 'tree' works globally in terminals)"; Flags: checkedonce
Name: "assocignore"; Description: "Associate .treeignore files with dedicated TreeVCS Ignore icon"; Flags: checkedonce
Name: "contextmenu"; Description: "Add 'Open TreeVCS Shell here' to folder right-click menu"; Flags: checkedonce

[Files]
Source: "..\build\dist_dir\tree\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\scripts\app_icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\scripts\treeignore_icon.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\TERMS_AND_POLICIES.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName} Interactive Shell"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\app_icon.ico"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"

[Registry]
; Register tree.exe in Windows App Paths
Root: HKLM; Subkey: "SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{#MyAppExeName}"; ValueType: string; ValueName: ""; ValueData: "{app}\{#MyAppExeName}"; Flags: uninsdeletekey
Root: HKLM; Subkey: "SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{#MyAppExeName}"; ValueType: string; ValueName: "Path"; ValueData: "{app}"; Flags: uninsdeletekey

; Register .treeignore file type and dedicated icon in Windows Explorer
Root: HKLM; Subkey: "SOFTWARE\Classes\.treeignore"; ValueType: string; ValueName: ""; ValueData: "TreeVCS.IgnoreFile"; Flags: uninsdeletevalue; Tasks: assocignore
Root: HKLM; Subkey: "SOFTWARE\Classes\.treeignore"; ValueType: string; ValueName: "PerceivedType"; ValueData: "text"; Flags: uninsdeletevalue; Tasks: assocignore
Root: HKLM; Subkey: "SOFTWARE\Classes\TreeVCS.IgnoreFile"; ValueType: string; ValueName: ""; ValueData: "TreeVCS Ignore File (.treeignore)"; Flags: uninsdeletekey; Tasks: assocignore
Root: HKLM; Subkey: "SOFTWARE\Classes\TreeVCS.IgnoreFile\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\treeignore_icon.ico,0"; Flags: uninsdeletekey; Tasks: assocignore
Root: HKLM; Subkey: "SOFTWARE\Classes\TreeVCS.IgnoreFile\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """notepad.exe"" ""%1"""; Flags: uninsdeletekey; Tasks: assocignore

; Explorer folder background context menu
Root: HKLM; Subkey: "SOFTWARE\Classes\Directory\Background\shell\TreeVCS"; ValueType: string; ValueName: ""; ValueData: "Open TreeVCS Shell here"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKLM; Subkey: "SOFTWARE\Classes\Directory\Background\shell\TreeVCS"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\app_icon.ico"; Flags: uninsdeletekey; Tasks: contextmenu
Root: HKLM; Subkey: "SOFTWARE\Classes\Directory\Background\shell\TreeVCS\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"""; Flags: uninsdeletekey; Tasks: contextmenu

[Code]
const
  EnvKey = 'SYSTEM\CurrentControlSet\Control\Session Manager\Environment';

function PathHasSegment(const PathList, Segment: string): Boolean;
var
  NormalizedList, NormalizedSeg: string;
begin
  NormalizedList := ';' + Lowercase(PathList) + ';';
  NormalizedSeg := ';' + Lowercase(Segment) + ';';
  Result := Pos(NormalizedSeg, NormalizedList) > 0;
end;

function RemovePathSegment(const PathList, Segment: string): string;
var
  P: Integer;
  Target, Work: string;
begin
  Work := ';' + PathList + ';';
  Target := ';' + Segment + ';';
  P := Pos(Lowercase(Target), Lowercase(Work));
  while P > 0 do
  begin
    Delete(Work, P, Length(Target) - 1);
    P := Pos(Lowercase(Target), Lowercase(Work));
  end;
  if (Length(Work) > 0) and (Work[1] = ';') then
    Delete(Work, 1, 1);
  if (Length(Work) > 0) and (Work[Length(Work)] = ';') then
    Delete(Work, Length(Work), 1);
  Result := Work;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  CurrentPath, AppDir, NewPath: string;
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('modpath') then
  begin
    AppDir := ExpandConstant('{app}');
    if RegQueryStringValue(HKEY_LOCAL_MACHINE, EnvKey, 'Path', CurrentPath) then
    begin
      if not PathHasSegment(CurrentPath, AppDir) then
      begin
        // Prepend {app} so TreeVCS `tree.exe` takes precedence over Windows System32\tree.com
        if CurrentPath <> '' then
          NewPath := AppDir + ';' + CurrentPath
        else
          NewPath := AppDir;
        RegWriteExpandStringValue(HKEY_LOCAL_MACHINE, EnvKey, 'Path', NewPath);
      end;
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  CurrentPath, AppDir, CleanPath: string;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    AppDir := ExpandConstant('{app}');
    if RegQueryStringValue(HKEY_LOCAL_MACHINE, EnvKey, 'Path', CurrentPath) then
    begin
      if PathHasSegment(CurrentPath, AppDir) then
      begin
        CleanPath := RemovePathSegment(CurrentPath, AppDir);
        RegWriteExpandStringValue(HKEY_LOCAL_MACHINE, EnvKey, 'Path', CleanPath);
      end;
    end;
  end;
end;
