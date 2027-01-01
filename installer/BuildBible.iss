; The Windows installer of BuildBible. Built by tools/build_installer.py, which prepares {#Stage}:
;   app\     the program (src, catalog, skills and what they refer to)
;   python\  its own Python with the packages of installer/requirements.lock
; Nothing is installed for the whole computer: no administrator rights, no PATH, no file types.
#ifndef Stage
  #error Run tools/build_installer.py: it prepares the files and calls this script
#endif

#if Ver < EncodeVer(6,7,0)
  #error Inno Setup 6.7 or newer is needed: older ones cannot lay a picture under the whole window
#endif

#define Name "BuildBible"
#define Guid "6B0E6D0C-1F6B-4C1E-9C0B-6A0C6A3B9D52"
#define Site "https://github.com/WeLizard/Buildbible"
#define Pythonw "{app}\python\pythonw.exe"
#define Desktop "-I -m buildbible.desktop"

[Setup]
AppId={{{#Guid}}
AppName={#Name}
AppVersion={#AppVersion}
AppVerName={#Name} {#AppVersion}
AppPublisher=WeLizard
AppPublisherURL={#Site}
AppSupportURL={#Site}/issues
AppUpdatesURL={#Site}/releases
VersionInfoVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\{#Name}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
DisableWelcomePage=no
DisableProgramGroupPage=yes
OutputDir={#Output}
OutputBaseFilename={#Name}-Setup-{#AppVersion}
SetupIconFile={#Stage}\BuildBible.ico
UninstallDisplayIcon={app}\BuildBible.ico
UninstallDisplayName={#Name}
; the drafting sheet of the Studio lies under the whole window, the picture is part of it: installer/ground.py makes one for
; every scale of the screen, ShowGround puts the one of the page. Dark whatever Windows is set to, as the Studio itself is
WizardSizePercent=120
WizardStyle=modern dark hidebevels includetitlebar
WizardBackColor=#111a21
WizardBackImageFile={#Pages}\welcome-*.png
WizardImageFile=
WizardSmallImageFile=
#ifdef Fast
Compression=lzma2/fast
#else
Compression=lzma2/max
#endif
; ffmpeg.exe and ffprobe.exe are large and alike inside: a dictionary that holds the first one packs the second for almost nothing
LZMADictionarySize=131072
SolidCompression=yes
LZMAUseSeparateProcess=yes
; the byte code beside the modules is tied to the exact time of their files
TimeStampRounding=0
SetupMutex={#Name}Setup
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"; LicenseFile: "{#Pages}\license.ru.rtf"; InfoBeforeFile: "{#Pages}\about.ru.rtf"
Name: "en"; MessagesFile: "compiler:Default.isl"; LicenseFile: "{#Pages}\license.en.rtf"; InfoBeforeFile: "{#Pages}\about.en.rtf"

[Messages]
ru.WelcomeLabel1=Добро пожаловать в BuildBible
ru.WelcomeLabel2=Будет установлена версия {#AppVersion}.%n%nBuildBible сделана для общей работы человека и ИИ-инструментов. Вы задумываете игру, фильм, модель, музыку или программу. ИИ рисует, моделирует, пишет код и показывает результат. Вы смотрите, поправляете и решаете.%n%nВсё собрано на одном экране вашего компьютера. Работать можно и без ИИ.%n%nПрава администратора не нужны.
en.WelcomeLabel1=Welcome to BuildBible
en.WelcomeLabel2=Version {#AppVersion} will be installed.%n%nBuildBible is made for a person and AI tools working together. You have the idea of a game, a film, a model, music or a program. The AI draws, models, writes code and shows you the result. You look, correct and decide.%n%nIt is all on one screen of your own computer, and it works without AI too. The Studio itself speaks Russian for now.%n%nNo administrator rights are needed.
ru.InfoBeforeLabel=Коротко о программе: что в ней есть и где она хранит ваши данные.
ru.InfoBeforeClickLabel=Когда прочитаете, нажмите «Далее».
ru.WizardInfoBefore=О программе
en.WizardInfoBefore=About the program
en.InfoBeforeLabel=What it is and where it keeps your data.
ru.FinishedHeadingLabel=Готово, можно начинать
en.FinishedHeadingLabel=Ready to begin
ru.FinishedLabel=BuildBible установлена. Она открывается в браузере, а у часов появляется её значок: через него Студию можно открыть снова или закрыть.%n%nПри первом запуске Студия покажет первые шаги: где хранить проекты, что уже есть на компьютере и с чего начать.
en.FinishedLabel=BuildBible is installed. It opens in your browser, and its icon appears near the clock: use it to open the Studio again or to close it.%n%nAt the first start the Studio shows the first steps: where to keep projects, what is already on this computer and how to begin.

[CustomMessages]
ru.LookTitle=Что BuildBible посмотрит на этом компьютере
en.LookTitle=What BuildBible looks at on this computer
ru.LookSubtitle=Чтобы предложить подключить то, что у вас уже стоит.
en.LookSubtitle=To offer what you already have.
ru.DataTitle=Папка данных
en.DataTitle=Data folder
ru.DataSubtitle=Список проектов, оценки, журнал и файлы, сделанные в Студии.
en.DataSubtitle=The list of projects, marks, the journal and the files made in the Studio.
ru.DataText=Ваши проекты остаются в своих папках. Здесь BuildBible держит своё. Модели и ролики со временем занимают много места, поэтому можно выбрать другой диск.
en.DataText=Your projects stay where they are. This is the folder of BuildBible itself. Models and videos take a lot of space in time, so another drive may be a better place.
ru.DataNotEmpty=В этой папке уже лежат чужие файлы. Выберите пустую папку или создайте новую.
en.DataNotEmpty=This folder already holds other files. Choose an empty folder or create a new one.
ru.DataStays=(уже есть, останутся на месте)
en.DataStays=(already there, stays as it is)
ru.PhoneTitle=Доступ с телефона
en.PhoneTitle=Access from a phone
ru.PhoneSubtitle=Смотреть и оценивать результаты можно с Android и iPhone.
en.PhoneSubtitle=You can look at results and mark them from Android and iPhone.
ru.PhoneText=Студия ставится на телефон как приложение. Ей нужен адрес, который телефон откроет: через вашу частную сеть, бесплатный домен или собственный сервер. Способ выбирается в Студии, там же написано, что бесплатно и кто увидит адрес. Пока доступ не включён, Студию видно только на этом компьютере.
en.PhoneText=The Studio can be put on a phone as an app. It needs an address the phone can open: over your private network, a free domain or your own server. You choose the way in the Studio, which also says what is free and who can see the address. Until you turn it on, the Studio is visible on this computer only.
ru.PhoneLater=Пока не нужен (включить можно в любой день)
en.PhoneLater=Not now (it can be turned on any day)
ru.PhoneNow=Настроить сразу после установки
en.PhoneNow=Set it up right after the installation
ru.Autostart=Запускать вместе с Windows, не открывая браузер
en.Autostart=Start with Windows without opening the browser
ru.Launch=Открыть BuildBible
en.Launch=Open BuildBible
ru.Newer=На этом компьютере стоит более новая версия BuildBible: %1. Эта — %2.%n%nСтарую поверх новой ставить нельзя: она не поймёт данные новой. Скачайте свежую версию.
en.Newer=A newer version of BuildBible is installed on this computer: %1. This one is %2.%n%nAn older version cannot read the data of a newer one. Please download the latest version.
ru.StillRuns=BuildBible ещё работает, и закрыть её не получилось. Закройте её через значок у часов и повторите.
en.StillRuns=BuildBible is still running and could not be closed. Close it with the icon near the clock and try again.
ru.RemoveData=Удалить и данные BuildBible?%n%n%1%n%nЭто список проектов, оценки, журнал и файлы, сделанные в Студии. Вернуть их будет нельзя. Папки самих проектов останутся на месте.%n%nЕсли думаете поставить BuildBible снова, нажмите «Нет».
en.RemoveData=Delete the data of BuildBible too?%n%n%1%n%nThese are the list of projects, marks, the journal and the files made in the Studio. They cannot be restored. The folders of your projects stay.%n%nIf you may install BuildBible again, press No.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"
Name: "autostart"; Description: "{cm:Autostart}"; Flags: unchecked

[InstallDelete]
; the old version leaves nothing behind; the data folder is never touched
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\python"
Type: files; Name: "{userstartup}\{#Name}.lnk"; Tasks: not autostart

[Files]
; what the pages need comes first: the packed files are read in this order, and the program itself is large
Source: "{#Pages}\*.rtf"; Flags: dontcopy
Source: "{#Pages}\*.png"; Flags: dontcopy
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{#Pythonw}"; Parameters: "{#Desktop}"; WorkingDir: "{app}"; IconFilename: "{app}\BuildBible.ico"; Comment: "{#Name}"
Name: "{autodesktop}\{#Name}"; Filename: "{#Pythonw}"; Parameters: "{#Desktop}"; WorkingDir: "{app}"; IconFilename: "{app}\BuildBible.ico"; Tasks: desktopicon
Name: "{userstartup}\{#Name}"; Filename: "{#Pythonw}"; Parameters: "{#Desktop} --no-browser"; WorkingDir: "{app}"; IconFilename: "{app}\BuildBible.ico"; Tasks: autostart

[Run]
Filename: "{#Pythonw}"; Parameters: "{code:LaunchParameters}"; WorkingDir: "{app}"; Description: "{cm:Launch}"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; byte code and other traces of running; both folders hold only what this installer put there
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\python"
Type: dirifempty; Name: "{app}"

[Code]
var
  DataPage: TInputDirWizardPage;
  PhonePage: TInputOptionWizardPage;
  Look: TOutputMsgMemoWizardPage;
  Ground: String;
  Home: String;  { the folder of the program, known once the installation begins }

{ The same order as buildbible/storage/db.py: the named folder, the folder moved by its owner, the folder of the user. }
function UsualData: String;
begin
  Result := ExpandConstant('{localappdata}\{#Name}');
end;

function DataFolder: String;
var
  Moved: AnsiString;
begin
  Result := GetEnv('BUILDBIBLE_STATE_DIR');
  if Result <> '' then
    exit;
  Result := UsualData;
  if LoadStringFromFile(Result + '\state_dir.txt', Moved) and DirExists(Trim(UTF8Decode(Moved))) then
    Result := Trim(UTF8Decode(Moved));
end;

function HasData(const Folder: String): Boolean;
begin
  Result := FileExists(Folder + '\buildbible.db');
end;

function IsEmpty(const Folder: String): Boolean;
var
  Found: TFindRec;
begin
  Result := True;
  if FindFirst(Folder + '\*', Found) then
    try
      repeat
        if (Found.Name <> '.') and (Found.Name <> '..') then
          Result := False;
      until not (Result and FindNext(Found));
    finally
      FindClose(Found);
    end;
end;

{ BuildBible updates itself (onboarding/updates.py): the port on which its Studio works and is to open again, or an empty text. }
function OpenPort: String;
begin
  Result := '';
  if StrToIntDef(ExpandConstant('{param:OPEN|0}'), 0) > 0 then
    Result := ' --port ' + IntToStr(StrToIntDef(ExpandConstant('{param:OPEN|0}'), 0));
end;

{ Closes the Studio and what agents started from this folder; True when nothing of it runs any more. }
function StopStudio: Boolean;
var
  Code: Integer;
begin
  Result := True;
  if FileExists(ExpandConstant('{#Pythonw}')) and FileExists(ExpandConstant('{app}\app\src\buildbible\desktop.py')) then
    Result := Exec(ExpandConstant('{#Pythonw}'), '{#Desktop} --stop --all' + OpenPort, '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

function InitializeSetup: Boolean;
var
  Installed: String;
  Old, New: Int64;
begin
  Result := True;
  if RegQueryStringValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{{#Guid}}_is1', 'DisplayVersion', Installed)
     and StrToVersion(Installed, Old) and StrToVersion('{#AppVersion}', New) and (ComparePackedVersion(Old, New) > 0) then
  begin
    SuppressibleMsgBox(FmtMessage(CustomMessage('Newer'), [Installed, '{#AppVersion}']), mbError, MB_OK, IDOK);
    Result := False;
  end;
end;

{ At the beginning the lighthouse is being built, at the end it shines; the pages between have the sign in the corner. }
procedure ShowGround(const Name: String);
var
  Widths: TArrayOfInteger;
  Pictures: TArrayOfGraphic;
  I: Integer;
begin
  if Name = Ground then
    exit;
  Widths := [{#WindowWidths}];
  I := 0;
  while (I < GetArrayLength(Widths) - 1) and (Widths[I] < WizardForm.ClientWidth) do
    I := I + 1;
  ExtractTemporaryFile(Format('%s-%d.png', [Name, Widths[I]]));
  SetLength(Pictures, 1);
  Pictures[0] := TPngImage.Create;
  try
    Pictures[0].LoadFromFile(ExpandConstant(Format('{tmp}\%s-%d.png', [Name, Widths[I]])));
    WizardSetBackImage(Pictures, True, True, 255);
  finally
    Pictures[0].Free;
  end;
  Ground := Name;
end;

{ A text and a field lie on the sheet in its own ink ($bbggrr), not in the grey of the style. }
procedure InInk(const Memo: TMemo);
begin
  Memo.StyleElements := [seBorder];
  Memo.Color := $1B150D;
  Memo.Font.Color := $F3EFE8;
end;

procedure FieldInInk(const Field: TEdit);
begin
  Field.StyleElements := [seBorder];
  Field.Color := $1B150D;
  Field.Font.Color := $F3EFE8;
end;

{ A formatted text loses its form together with the style: it is read once more after that. }
procedure TextInInk(const Viewer: TRichEditViewer; const Name: String);
var
  Text: AnsiString;
begin
  InInk(Viewer);
  ExtractTemporaryFile(Name + '.' + ActiveLanguage + '.rtf');
  LoadStringFromFile(ExpandConstant('{tmp}\' + Name + '.') + ActiveLanguage + '.rtf', Text);
  Viewer.UseRichEdit := True;
  Viewer.RTFText := Text;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  case CurPageID of
    wpWelcome: ShowGround('welcome');
    wpFinished: ShowGround('finish');
  else
    ShowGround('page');
  end;
end;

procedure InitializeWizard;
begin
  Look := CreateOutputMsgMemoPage(wpInfoBefore, CustomMessage('LookTitle'), CustomMessage('LookSubtitle'), '', '');
  DataPage := CreateInputDirPage(wpSelectDir, CustomMessage('DataTitle'), CustomMessage('DataSubtitle'), CustomMessage('DataText'), False, '{#Name}');
  DataPage.Add('');
  DataPage.Values[0] := GetPreviousData('Data', DataFolder);
  PhonePage := CreateInputOptionPage(wpSelectTasks, CustomMessage('PhoneTitle'), CustomMessage('PhoneSubtitle'), CustomMessage('PhoneText'), True, False);
  PhonePage.Add(CustomMessage('PhoneLater'));
  PhonePage.Add(CustomMessage('PhoneNow'));
  PhonePage.SelectedValueIndex := 0;
  Ground := 'welcome';
  TextInInk(WizardForm.LicenseMemo, 'license');
  TextInInk(WizardForm.InfoBeforeMemo, 'about');
  TextInInk(Look.RichEditViewer, 'look');
  InInk(WizardForm.ReadyMemo);
  FieldInInk(WizardForm.DirEdit);
  FieldInInk(DataPage.Edits[0]);
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  { data that is already there stays where it is: moving it is the owner's business }
  Result := ((PageID = DataPage.ID) or (PageID = PhonePage.ID)) and HasData(DataFolder);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = DataPage.ID) and DirExists(DataPage.Values[0]) and not HasData(DataPage.Values[0]) and not IsEmpty(DataPage.Values[0])
     and (CompareText(DataPage.Values[0], UsualData) <> 0) then
  begin
    MsgBox(CustomMessage('DataNotEmpty'), mbError, MB_OK);
    Result := False;
  end;
end;

{ The last page before the installation names everything that was chosen, the data folder included. }
function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := MemoDirInfo + NewLine + NewLine + CustomMessage('DataTitle') + ':' + NewLine + Space;
  if HasData(DataFolder) then
    Result := Result + DataFolder + ' ' + CustomMessage('DataStays')
  else
    Result := Result + DataPage.Values[0];
  if MemoTasksInfo <> '' then
    Result := Result + NewLine + NewLine + MemoTasksInfo;
  if PhonePage.SelectedValueIndex = 1 then
    Result := Result + NewLine + NewLine + CustomMessage('PhoneTitle') + ':' + NewLine + Space + CustomMessage('PhoneNow');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Home := ExpandConstant('{app}');
  if not StopStudio then
    Result := CustomMessage('StillRuns');
end;

{ An update ends with an open Studio whatever happened: the new one, or the old one that tells what went wrong. }
procedure DeinitializeSetup;
var
  Code: Integer;
begin
  if (Home <> '') and (OpenPort <> '') and FileExists(Home + '\python\pythonw.exe') then
    Exec(Home + '\python\pythonw.exe', '{#Desktop} --no-browser' + OpenPort, Home, SW_HIDE, ewNoWait, Code);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  { a data folder given from outside is never written down: the note belongs to the usual starts of this person }
  if (CurStep = ssPostInstall) and (GetEnv('BUILDBIBLE_STATE_DIR') = '')
     and not HasData(DataFolder) and (CompareText(DataPage.Values[0], DataFolder) <> 0) then
    if ForceDirectories(DataPage.Values[0]) and ForceDirectories(UsualData) then
      SaveStringToFile(UsualData + '\state_dir.txt', UTF8Encode(DataPage.Values[0]), False);
end;

function LaunchParameters(Param: String): String;
begin
  Result := '{#Desktop}';
  if PhonePage.SelectedValueIndex = 1 then
    Result := Result + ' --open phone';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data, Named: String;
  Usual, Moved: Boolean;
  Code: Integer;
begin
  if CurUninstallStep = usUninstall then
  begin
    { agents must not go on calling a program that is gone }
    Exec(ExpandConstant('{#Pythonw}'), '{#Desktop} --forget-agents', '', SW_HIDE, ewWaitUntilTerminated, Code);
    StopStudio;
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    Data := DataFolder;
    Usual := GetEnv('BUILDBIBLE_STATE_DIR') = '';  { a folder given from outside has nothing to do with the usual one }
    Moved := Usual and (CompareText(Data, UsualData) <> 0);
    Named := Data;
    if Moved and HasData(UsualData) then
      Named := Named + #13#10 + UsualData;  { the copy that stayed behind when the data moved }
    if HasData(Data) and (Length(RemoveBackslash(Data)) > 3) then
      if (ExpandConstant('{param:REMOVEDATA|no}') = 'yes')
         or (SuppressibleMsgBox(FmtMessage(CustomMessage('RemoveData'), [Named]), mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES) then
      begin
        DelTree(Data, True, True, True);
        if Moved and HasData(UsualData) then
          DelTree(UsualData, True, True, True)
        else if Moved then
          DeleteFile(UsualData + '\state_dir.txt');
        if Usual then
          RemoveDir(UsualData);
      end;
  end;
end;
