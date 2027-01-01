# Build a per-user, embedded-cab Windows Installer with Windows' built-in tools.
param([Parameter(Mandatory=$true)][string]$Exe,
      [Parameter(Mandatory=$true)][string]$OutputPath)
$ErrorActionPreference='Stop'
$Exe=(Resolve-Path -LiteralPath $Exe).Path
$OutputPath=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
if(Test-Path -LiteralPath $OutputPath){throw "Output already exists: $OutputPath"}
if((Split-Path -Leaf $Exe) -cne 'MemoFlow.exe'){throw 'Expected MemoFlow.exe'}
$app=Get-Item -LiteralPath $Exe
if($app.VersionInfo.ProductVersion -ne '0.9.0'){throw 'Unexpected executable version'}
$cab=Join-Path $env:TEMP ("mf-"+[guid]::NewGuid()+".cab")
& makecab.exe /D CompressionType=MSZIP $Exe $cab | Out-Null
if($LASTEXITCODE){throw 'makecab failed'}
$installer=New-Object -ComObject WindowsInstaller.Installer
$db=$installer.OpenDatabase($OutputPath,3)
function Invoke-MemoSql([string]$sql){
    $view=$db.OpenView($sql.Replace('~',[char]96))
    $view.Execute()
    $view.Close()
}
function Add-MemoTable([string]$table,[string]$fields,[string]$key){
    Invoke-MemoSql "CREATE TABLE ~$table~ ($fields PRIMARY KEY $key)"
}
function Add-MemoRow([string]$table,[object[]]$values){
    $view=$db.OpenView(('SELECT * FROM ~'+$table+'~').Replace('~',[char]96))
    $view.Execute()
    $record=$installer.CreateRecord($values.Length)
    for($i=0;$i -lt $values.Length;$i++){
        $value=$values[$i]
        if($null -eq $value){continue}
        if($value -is [int]){$record.IntegerData($i+1)=$value}
        else{$record.StringData($i+1)=[string]$value}
    }
    $view.Modify(1,$record)
    $view.Close()
}

$summary=$db.SummaryInformation(12)
$summary.Property(2)='Installation Database'
$summary.Property(3)='MemoFlow v0.9.0'
$summary.Property(4)='MemoFlow'
$summary.Property(5)='Installer'
$summary.Property(7)='x64;1033'
$summary.Property(9)=[guid]::NewGuid().ToString('B').ToUpperInvariant()
$summary.Property(14)=500
$summary.Property(15)=10
$summary.Property(18)='MemoFlow Release'
$summary.Property(19)=2
$summary.Persist()

Add-MemoTable Property '~Property~ CHAR(72) NOT NULL, ~Value~ CHAR(0) NOT NULL LOCALIZABLE' '~Property~'
@{
 ProductCode='{6158EA0F-AD1A-41B7-9A3C-0ADDCC5A9B62}'
 UpgradeCode='{BDB0849C-E9A3-448B-86F4-B2910CCDC775}'
 ProductName='MemoFlow'; ProductVersion='0.9.0'; ProductLanguage='1033'
 SecureCustomProperties='MF_OLD;MF_NEW'
 Manufacturer='MemoFlow'; ARPNOMODIFY='1'; INSTALLLEVEL='1'
}.GetEnumerator() | ForEach-Object {Add-MemoRow Property @($_.Key,$_.Value)}

# Retain the upgrade family and replace earlier versions only (exclusive upper bound).
Add-MemoTable Upgrade '~UpgradeCode~ CHAR(38) NOT NULL, ~VersionMin~ CHAR(20), ~VersionMax~ CHAR(20), ~Language~ CHAR(255), ~Attributes~ LONG NOT NULL, ~Remove~ CHAR(255), ~ActionProperty~ CHAR(72) NOT NULL' '~UpgradeCode~, ~VersionMin~, ~VersionMax~, ~Language~, ~Attributes~'
$family='{BDB0849C-E9A3-448B-86F4-B2910CCDC775}'
Add-MemoRow Upgrade @($family,'0.0.0','0.9.0',$null,256,$null,'MF_OLD')
Add-MemoRow Upgrade @($family,'0.9.0',$null,$null,258,$null,'MF_NEW')
Add-MemoTable LaunchCondition '~Condition~ CHAR(255) NOT NULL, ~Description~ CHAR(255) NOT NULL LOCALIZABLE' '~Condition~'
Add-MemoRow LaunchCondition @('Installed OR NOT MF_NEW','A newer version of MemoFlow is already installed.')
Add-MemoTable Directory '~Directory~ CHAR(72) NOT NULL, ~Directory_Parent~ CHAR(72), ~DefaultDir~ CHAR(255) NOT NULL LOCALIZABLE' '~Directory~'
Add-MemoRow Directory @('TARGETDIR',$null,'SourceDir')
Add-MemoRow Directory @('LocalAppDataFolder','TARGETDIR','.')
Add-MemoRow Directory @('ProgramsDir','LocalAppDataFolder','Programs')
Add-MemoRow Directory @('INSTALLDIR','ProgramsDir','MemoFlow')
Add-MemoRow Directory @('ProgramMenuFolder','TARGETDIR','.')
Add-MemoTable Feature '~Feature~ CHAR(38) NOT NULL, ~Feature_Parent~ CHAR(38), ~Title~ CHAR(64) LOCALIZABLE, ~Description~ CHAR(255) LOCALIZABLE, ~Display~ SHORT, ~Level~ SHORT NOT NULL, ~Directory_~ CHAR(72), ~Attributes~ SHORT NOT NULL' '~Feature~'
Add-MemoRow Feature @('Main',$null,'MemoFlow','MemoFlow Desktop',1,1,'INSTALLDIR',0)
Add-MemoTable Component '~Component~ CHAR(72) NOT NULL, ~ComponentId~ CHAR(38), ~Directory_~ CHAR(72) NOT NULL, ~Attributes~ SHORT NOT NULL, ~Condition~ CHAR(255), ~KeyPath~ CHAR(72)' '~Component~'
Add-MemoRow Component @('App','{279B2559-A2D9-4DF8-A527-599EEDCCED4F}','INSTALLDIR',260,$null,'AppKey')
Add-MemoTable Registry '~Registry~ CHAR(72) NOT NULL, ~Root~ SHORT NOT NULL, ~Key~ CHAR(255) NOT NULL LOCALIZABLE, ~Name~ CHAR(255) LOCALIZABLE, ~Value~ CHAR(0) LOCALIZABLE, ~Component_~ CHAR(72) NOT NULL' '~Registry~'
Add-MemoRow Registry @('AppKey',1,'Software\MemoFlow','InstallDir','[INSTALLDIR]','App')
Add-MemoTable FeatureComponents '~Feature_~ CHAR(38) NOT NULL, ~Component_~ CHAR(72) NOT NULL' '~Feature_~, ~Component_~'
Add-MemoRow FeatureComponents @('Main','App')
Add-MemoTable File '~File~ CHAR(72) NOT NULL, ~Component_~ CHAR(72) NOT NULL, ~FileName~ CHAR(255) NOT NULL LOCALIZABLE, ~FileSize~ LONG NOT NULL, ~Version~ CHAR(72), ~Language~ CHAR(20), ~Attributes~ SHORT, ~Sequence~ SHORT NOT NULL' '~File~'
Add-MemoRow File @('MemoFlow.exe','App','MemoFlow.exe',[int]$app.Length,'0.9.0.0','1033',16384,1)
Add-MemoTable Media '~DiskId~ SHORT NOT NULL, ~LastSequence~ SHORT NOT NULL, ~DiskPrompt~ CHAR(64) LOCALIZABLE, ~Cabinet~ CHAR(255), ~VolumeLabel~ CHAR(32), ~Source~ CHAR(72)' '~DiskId~'
Add-MemoRow Media @(1,1,$null,'#MemoFlow.cab',$null,$null)
Add-MemoTable Shortcut '~Shortcut~ CHAR(72) NOT NULL, ~Directory_~ CHAR(72) NOT NULL, ~Name~ CHAR(128) NOT NULL LOCALIZABLE, ~Component_~ CHAR(72) NOT NULL, ~Target~ CHAR(72) NOT NULL, ~Arguments~ CHAR(255), ~Description~ CHAR(255) LOCALIZABLE, ~Hotkey~ SHORT, ~Icon_~ CHAR(72), ~IconIndex~ SHORT, ~ShowCmd~ SHORT, ~WkDir~ CHAR(72)' '~Shortcut~'
Add-MemoRow Shortcut @('AppShortcut','ProgramMenuFolder','MemoFlow','App','[#MemoFlow.exe]',$null,'MemoFlow v0.9.0',$null,$null,$null,1,'INSTALLDIR')

$sequence='~Action~ CHAR(72) NOT NULL, ~Condition~ CHAR(255), ~Sequence~ SHORT'
Add-MemoTable InstallExecuteSequence $sequence '~Action~'
Add-MemoTable InstallUISequence $sequence '~Action~'
Add-MemoTable AdminExecuteSequence $sequence '~Action~'
Add-MemoTable AdminUISequence $sequence '~Action~'
foreach($table in 'InstallExecuteSequence','InstallUISequence','AdminExecuteSequence','AdminUISequence'){
    Add-MemoRow $table @('CostInitialize',$null,800)
    Add-MemoRow $table @('FileCost',$null,900)
    Add-MemoRow $table @('CostFinalize',$null,1000)
    if($table.EndsWith('UISequence')){Add-MemoRow $table @('ExecuteAction',$null,1300)}
    else {
        Add-MemoRow $table @('InstallValidate',$null,1400)
        Add-MemoRow $table @('InstallInitialize',$null,1500)
        Add-MemoRow $table @('InstallFiles',$null,4000)
        Add-MemoRow $table @('InstallFinalize',$null,6600)
    }
}
foreach($table in 'InstallUISequence','InstallExecuteSequence'){
    Add-MemoRow $table @('FindRelatedProducts',$null,25)
    Add-MemoRow $table @('LaunchConditions',$null,100)
}
Add-MemoRow InstallExecuteSequence @('RemoveExistingProducts','MF_OLD',1510)
Add-MemoRow AdminExecuteSequence @('InstallAdminPackage',$null,3900)
@{
 ProcessComponents=1600;UnpublishFeatures=1800;RemoveRegistryValues=2600;RemoveShortcuts=3200
 RemoveFiles=3500;CreateShortcuts=4500;WriteRegistryValues=5000;RegisterUser=6000
 RegisterProduct=6100;PublishFeatures=6300;PublishProduct=6400
}.GetEnumerator() | ForEach-Object {Add-MemoRow InstallExecuteSequence @($_.Key,$null,$_.Value)}
$view=$db.OpenView('INSERT INTO ~_Streams~ (~Name~, ~Data~) VALUES (?, ?)'.Replace('~',[char]96))
$stream=$installer.CreateRecord(2)
$stream.StringData(1)='MemoFlow.cab'
$stream.SetStream(2,$cab)
$view.Execute($stream)
$view.Close()
$db.Commit()
Remove-Item -LiteralPath $cab
Write-Output $OutputPath
