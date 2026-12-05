; Recast installer (Inno Setup 6). build_exe.bat compiles it after building dist\Recast.
; Installs for the current user (no admin needed for Recast itself), offers the free helper programs Recast
; uses and installs the missing ones with winget (Windows may ask permission for some), adds the right-click
; menu, then opens Recast.

#define AppVersion "1.0.2"

[Setup]
AppId={{866B86CD-85BD-4ECD-8EF2-8764A4C84189}
AppName=Recast
AppVersion={#AppVersion}
AppVerName=Recast {#AppVersion}
AppPublisher=Recast
AppPublisherURL=https://github.com/Ahany1440/Recast
DefaultDirName={localappdata}\Programs\Recast
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=RecastSetup
SetupIconFile=..\assets\icon.ico
WizardStyle=modern
WizardImageFile=wizard-large.png,wizard-large@2x.png
WizardSmallImageFile=wizard-small.png,wizard-small@2x.png
UninstallDisplayIcon={app}\Recast.exe
UninstallDisplayName=Recast
Compression=lzma2/max
SolidCompression=yes
VersionInfoDescription=Recast setup
VersionInfoProductName=Recast
VersionInfoCompany=Recast
VersionInfoVersion={#AppVersion}

[InstallDelete]
; an update replaces the whole app, so no file from an older version lingers
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Recast\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Run]
Filename: "{code:WingetPath}"; Parameters: "install --id JohnMacFarlane.Pandoc -e --silent --accept-package-agreements --accept-source-agreements"; StatusMsg: "Installing Pandoc..."; Flags: runhidden waituntilterminated; Check: WantTool(1)
Filename: "{code:WingetPath}"; Parameters: "install --id Gyan.FFmpeg -e --silent --accept-package-agreements --accept-source-agreements"; StatusMsg: "Installing FFmpeg..."; Flags: runhidden waituntilterminated; Check: WantTool(2)
Filename: "{code:WingetPath}"; Parameters: "install --id UB-Mannheim.TesseractOCR -e --silent --accept-package-agreements --accept-source-agreements"; StatusMsg: "Installing Tesseract OCR..."; Flags: runhidden waituntilterminated; Check: WantTool(3)
Filename: "{code:WingetPath}"; Parameters: "install --id OliverBetz.ExifTool -e --silent --accept-package-agreements --accept-source-agreements"; StatusMsg: "Installing ExifTool..."; Flags: runhidden waituntilterminated; Check: WantTool(4)
Filename: "{code:WingetPath}"; Parameters: "install --id TheDocumentFoundation.LibreOffice -e --silent --accept-package-agreements --accept-source-agreements"; StatusMsg: "Installing LibreOffice. It's a big download, so this can take several minutes..."; Flags: runhidden waituntilterminated; Check: WantTool(0)
Filename: "{app}\Recast.exe"; Parameters: "--install-menu"; StatusMsg: "Adding Recast to the right-click menu..."; Flags: runhidden waituntilterminated
Filename: "{app}\Recast.exe"; Description: "Open Recast"; Flags: postinstall nowait skipifsilent
Filename: "{app}\Recast.exe"; Flags: nowait; Check: IsUpdate

[UninstallRun]
Filename: "{app}\Recast.exe"; Parameters: "--uninstall-menu"; Flags: runhidden waituntilterminated; RunOnceId: "RemoveMenu"

[Messages]
; the Ready page only shows when there is nothing to ask, i.e. every helper program is already installed
WizardReady=Ready to install
FinishedHeadingLabel=Recast is ready
ReadyLabel1=Recast installs for you only (no admin rights needed) and adds itself to the right-click menu.
ReadyLabel2b=Everything Recast needs is already on this PC. Click Install.

[Code]
var
  ToolPage: TInputOptionWizardPage;
  ToolNames, ToolWhat: array[0..4] of String;
  ToolFound: array[0..4] of Boolean;
  Winget: String;

function FindWinget(): String;
begin
  Result := ExpandConstant('{localappdata}\Microsoft\WindowsApps\winget.exe');
  if not FileExists(Result) then
    Result := FileSearch('winget.exe', GetEnv('PATH'));
end;

function WingetPath(Param: String): String;
begin
  Result := Winget;
end;

{ True when Exe is on PATH or at one of the |-separated places. Keep these in step with SPECS in
  converters\tools.py, which is where Recast itself looks. }
function Installed(Exe, Places: String): Boolean;
var
  Place: String;
  I: Integer;
begin
  Result := FileSearch(Exe, GetEnv('PATH')) <> '';
  while (not Result) and (Places <> '') do
  begin
    I := Pos('|', Places);
    if I = 0 then
    begin
      Place := Places;
      Places := '';
    end else
    begin
      Place := Copy(Places, 1, I - 1);
      Delete(Places, 1, I);
    end;
    Result := FileExists(ExpandConstant(Place));
  end;
end;

{ winget's FFmpeg lives in Packages\Gyan.FFmpeg_<id>\ffmpeg-<version>\bin, with no PATH entry until a new sign-in }
function WingetFfmpeg(): Boolean;
var
  Pkg, Ver: TFindRec;
  Root: String;
begin
  Result := False;
  Root := ExpandConstant('{localappdata}\Microsoft\WinGet\Packages\');
  if FindFirst(Root + 'Gyan.FFmpeg*', Pkg) then
  try
    repeat
      if FindFirst(Root + Pkg.Name + '\*', Ver) then
      try
        repeat
          Result := FileExists(Root + Pkg.Name + '\' + Ver.Name + '\bin\ffmpeg.exe');
        until Result or not FindNext(Ver);
      finally
        FindClose(Ver);
      end;
    until Result or not FindNext(Pkg);
  finally
    FindClose(Pkg);
  end;
end;

function DetectTool(I: Integer): Boolean;
begin
  case I of
    0: Result := Installed('soffice.exe', '{commonpf64}\LibreOffice\program\soffice.exe|{commonpf32}\LibreOffice\program\soffice.exe');
    1: Result := Installed('pandoc.exe', '{localappdata}\Pandoc\pandoc.exe|{commonpf64}\Pandoc\pandoc.exe');
    2: Result := Installed('ffmpeg.exe', '{localappdata}\Microsoft\WinGet\Links\ffmpeg.exe|C:\ffmpeg\bin\ffmpeg.exe') or WingetFfmpeg();
    3: Result := Installed('tesseract.exe', '{commonpf64}\Tesseract-OCR\tesseract.exe|{localappdata}\Programs\Tesseract-OCR\tesseract.exe');
    4: Result := Installed('exiftool.exe', '{localappdata}\Programs\ExifTool\ExifTool.exe|{commonpf64}\ExifTool\ExifTool.exe');
  end;
end;

function IsUpdate(): Boolean;
begin
  Result := ExpandConstant('{param:UPDATE|0}') = '1';  { started by Recast's "Check for updates" }
end;

function WantTool(I: Integer): Boolean;
begin
  Result := (Winget <> '') and (not ToolFound[I]) and ToolPage.Values[I] and not IsUpdate();
end;

procedure InitializeWizard();
var
  I: Integer;
  Intro: String;
begin
  ToolNames[0] := 'LibreOffice';   ToolWhat[0] := 'Word, Excel and PowerPoint to and from PDF (big: about 350 MB)';
  ToolNames[1] := 'Pandoc';        ToolWhat[1] := 'Word, Markdown and web pages to each other';
  ToolNames[2] := 'FFmpeg';        ToolWhat[2] := 'Audio and video';
  ToolNames[3] := 'Tesseract OCR'; ToolWhat[3] := 'Reading text from scans';
  ToolNames[4] := 'ExifTool';      ToolWhat[4] := 'Removing metadata from photos';
  Winget := FindWinget();

  if Winget <> '' then
    Intro := 'Recast installs the ticked ones for you, with Windows'' own app installer. Windows may ask for ' +
             'permission for some of them.' + #13#10#13#10 + 'Untick what you don''t need. Without a program, Recast ' +
             'just turns off the formats it handles, and you can add it later.'
  else
    Intro := 'Windows'' app installer (winget) isn''t on this PC, so Recast can''t install these for you. ' +
             'Recast still works, and its Settings show how to get each one.';
  ToolPage := CreateInputOptionPage(wpWelcome, 'Helper programs', 'Free programs Recast uses for some formats',
                                    Intro, False, False);
  for I := 0 to 4 do
  begin
    ToolFound[I] := DetectTool(I);
    ToolPage.Add(ToolNames[I] + ': ' + ToolWhat[I]);
    ToolPage.Values[I] := ToolFound[I] or (Winget <> '');
    if ToolFound[I] then
      ToolPage.CheckListBox.ItemSubItem[I] := 'Already installed'
    else if Winget = '' then
      ToolPage.CheckListBox.ItemSubItem[I] := 'Missing';
    ToolPage.CheckListBox.ItemEnabled[I] := (not ToolFound[I]) and (Winget <> '');
    Log(Format('%s: found=%d', [ToolNames[I], Ord(ToolFound[I])]));
  end;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
var
  I: Integer;
begin
  Result := False;
  if PageID = ToolPage.ID then
  begin
    Result := True;  { nothing to ask when everything is already there }
    for I := 0 to 4 do
      if not ToolFound[I] then
        Result := False;
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  I: Integer;
  Failed: String;
begin
  if CurPageID = ToolPage.ID then
    WizardForm.NextButton.Caption := SetupMessage(msgButtonInstall);  { the Ready page is off, so this click installs }
  if CurPageID <> wpFinished then
    Exit;
  Failed := '';
  for I := 0 to 4 do
    if WantTool(I) and not DetectTool(I) then
    begin
      if Failed <> '' then
        Failed := Failed + ', ';
      Failed := Failed + ToolNames[I];
    end;
  WizardForm.FinishedLabel.Caption :=
    'Recast is installed. Right-click any file and choose Recast (on Windows 11, it''s under Show more options).';
  if Failed <> '' then
    WizardForm.FinishedLabel.Caption := WizardForm.FinishedLabel.Caption + #13#10#13#10 + 'These couldn''t be ' +
      'installed: ' + Failed + '. Recast works without them, and its Settings show how to install them later.';
end;
