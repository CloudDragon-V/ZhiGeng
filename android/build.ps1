[CmdletBinding()]
param(
    [string]$JavaHome = $env:JAVA_HOME,
    [string]$SdkRoot = $env:ANDROID_SDK_ROOT,
    [string]$JsonJar,
    [switch]$Tests,
    [switch]$TestsOnly
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$root = [IO.Path]::GetFullPath($PSScriptRoot)
if (-not $JavaHome) { throw 'Set JAVA_HOME or pass -JavaHome pointing to a JDK.' }
if (-not $SdkRoot) { $SdkRoot = $env:ANDROID_HOME }
if (-not $SdkRoot) { throw 'Set ANDROID_SDK_ROOT, ANDROID_HOME or pass -SdkRoot.' }
$api = Join-Path $SdkRoot 'platforms\android-35\android.jar'
$tools = Join-Path $SdkRoot 'build-tools'
if (Test-Path -LiteralPath $tools -PathType Container) {
    $bt = Get-ChildItem -LiteralPath $tools -Directory |
        Where-Object { $_.Name -match '^\d+\.\d+\.\d+$' } |
        Sort-Object { [version]$_.Name } -Descending |
        Select-Object -First 1 -ExpandProperty FullName
    if (-not $bt) { throw 'Install a stable Android SDK Build Tools version.' }
} else {
    # Also accept the directories produced by unpacking both SDK archives directly.
    $api = Join-Path $SdkRoot 'android-35\android.jar'
    $bt = Join-Path $SdkRoot 'android-16'
}
$java = Join-Path $JavaHome 'bin\java.exe'
$javac = Join-Path $JavaHome 'bin\javac.exe'
$keytool = Join-Path $JavaHome 'bin\keytool.exe'
$aapt = Join-Path $bt 'aapt2.exe'
$align = Join-Path $bt 'zipalign.exe'
$dexer = Join-Path $bt 'lib\d8.jar'
$signer = Join-Path $bt 'lib\apksigner.jar'
foreach ($file in @($api,$java,$javac,$keytool,$aapt,$align,$dexer,$signer)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Build dependency missing: $file" }
}
if (-not (Test-Path -LiteralPath (Join-Path $root 'assets\index.html'))) { throw 'assets/index.html is required.' }
$manifest = [xml](Get-Content -LiteralPath (Join-Path $root 'AndroidManifest.xml') -Encoding UTF8 -Raw)
$version = $manifest.manifest.versionName
if ($version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid versionName in AndroidManifest.xml.' }
$output = Join-Path $root 'build'
$evidence = Join-Path $root 'verification'
$private = Join-Path $root '.private'
foreach ($dir in @($output,$evidence,$private)) { [void][IO.Directory]::CreateDirectory($dir) }
$workspace = Join-Path ([IO.Path]::GetTempPath()) ('ZhiGengAndroid-' + [Guid]::NewGuid().ToString('N'))
if ($workspace -match '[^\x00-\x7f]') { throw 'Android resource tools need an ASCII TEMP directory.' }
[void][IO.Directory]::CreateDirectory($workspace)
$log = Join-Path $evidence 'build.log'
$utf8 = [Text.UTF8Encoding]::new($false)
[IO.File]::WriteAllText($log, '', $utf8)
function Run([string]$Exe, [string[]]$Arguments) {
    $lines = & $Exe @Arguments 2>&1 | ForEach-Object { $_.ToString() }
    $code = $LASTEXITCODE
    if ($lines) { [IO.File]::AppendAllText($log, ($lines -join "`n") + "`n", $utf8) }
    if ($code -ne 0) { throw "Build tool failed ($code): $Exe. See $log" }
    return $lines
}
Copy-Item -LiteralPath $api -Destination (Join-Path $workspace 'android.jar')
$api = Join-Path $workspace 'android.jar'
Copy-Item -LiteralPath (Join-Path $root 'src'),(Join-Path $root 'res'),(Join-Path $root 'assets') -Destination $workspace -Recurse
Copy-Item -LiteralPath (Join-Path $root 'AndroidManifest.xml') -Destination $workspace
Copy-Item -LiteralPath (Join-Path $root '..\assets\reading_sources.json') -Destination (Join-Path $workspace 'assets')
Copy-Item -LiteralPath (Join-Path $root '..\assets\fonts\LXGWWenKaiGBScreen.ttf') -Destination (Join-Path $workspace 'assets\fonts')
foreach ($name in @('classes','dex','generated')) { [void][IO.Directory]::CreateDirectory((Join-Path $workspace $name)) }
$resources = Join-Path $workspace 'res.zip'
$unsigned = Join-Path $workspace 'unsigned.apk'
if (-not $TestsOnly) {
Run $aapt @('compile','--dir',(Join-Path $workspace 'res'),'-o',$resources) | Out-Null
Run $aapt @('link','-I',$api,'--manifest',(Join-Path $workspace 'AndroidManifest.xml'),'--java',(Join-Path $workspace 'generated'),'-A',(Join-Path $workspace 'assets'),'-o',$unsigned,$resources) | Out-Null
$sources = @(Get-ChildItem -LiteralPath (Join-Path $workspace 'src'),(Join-Path $workspace 'generated') -Recurse -File -Filter '*.java' | Select-Object -ExpandProperty FullName)
Run $javac (@('--release','8','-encoding','UTF-8','-classpath',$api,'-d',(Join-Path $workspace 'classes')) + $sources) | Out-Null
if ($JsonJar) {
    # The desktop JVM needs a JSON implementation before the Android SDK stubs.
    $jsonPath = (Resolve-Path -LiteralPath $JsonJar).Path
    $testOutput = Join-Path $workspace 'reader-tests'
    [void][IO.Directory]::CreateDirectory($testOutput)
    $classpath = (Join-Path $workspace 'classes') + ";$jsonPath;$api"
    Run $javac @('--release','8','-encoding','UTF-8','-cp',$classpath,'-d',$testOutput,(Join-Path $root 'tests\ReadingPipeline.java')) | Out-Null
    Run $java @('-cp',"$testOutput;$classpath",'cn.zhigeng.brief.ReadingPipeline') | Write-Output
}
$classes = @(Get-ChildItem -LiteralPath (Join-Path $workspace 'classes') -Recurse -File -Filter '*.class' | Select-Object -ExpandProperty FullName)
Run $java (@('-cp',$dexer,'com.android.tools.r8.D8','--release','--min-api','26','--lib',$api,'--output',(Join-Path $workspace 'dex')) + $classes) | Out-Null
}

# A new signing identity belongs only to this app; subsequent builds reuse it.
$keyStore = Join-Path $private 'zhigeng-android.p12'
$passwordFile = Join-Path $private 'signing-password.txt'
if ((Test-Path -LiteralPath $keyStore) -xor (Test-Path -LiteralPath $passwordFile)) { throw 'Restore the complete signing identity; refusing to replace either half.' }
if (-not (Test-Path -LiteralPath $keyStore)) {
    $bytes = New-Object byte[] 48
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $random.GetBytes($bytes) } finally { $random.Dispose() }
    [IO.File]::WriteAllText($passwordFile, [Convert]::ToBase64String($bytes), $utf8)
    [Array]::Clear($bytes,0,$bytes.Length)
    $owner = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    Run 'icacls.exe' @($private,'/inheritance:r','/grant:r',"*${owner}:(OI)(CI)F",'*S-1-5-18:(OI)(CI)F') | Out-Null
    Run $keytool @('-genkeypair','-keystore',$keyStore,'-storetype','PKCS12','-alias','zhigeng','-keyalg','RSA','-keysize','3072','-validity','10000','-dname','CN=ZhiGeng Android, O=Personal Software, C=CN','-storepass:file',$passwordFile,'-keypass:file',$passwordFile,'-noprompt') | Out-Null
}
Add-Type -AssemblyName System.IO.Compression.FileSystem
function Finish-Apk([string]$InputApk, [string]$DexFolder, [string]$FileName) {
    $zip = [IO.Compression.ZipFile]::Open($InputApk,[IO.Compression.ZipArchiveMode]::Update)
    try {
        # Normalize Windows resource-tool entries to Android ZIP separators.
        foreach ($entry in @($zip.Entries | Where-Object { $_.FullName.Contains('\') })) {
            $name = $entry.FullName.Replace('\','/')
            if ($zip.GetEntry($name)) { throw "Duplicate normalized entry $name" }
            $replacement = $zip.CreateEntry($name)
            $read = $entry.Open(); $write = $replacement.Open()
            try { $read.CopyTo($write) } finally { $read.Dispose(); $write.Dispose() }
            $entry.Delete()
        }
        foreach ($dex in Get-ChildItem -LiteralPath $DexFolder -File -Filter '*.dex') {
            [void][IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip,$dex.FullName,$dex.Name)
        }
    } finally { $zip.Dispose() }
    $aligned = Join-Path $workspace ($FileName + '.aligned')
    $signed = Join-Path $output $FileName
    Run $align @('-f','4',$InputApk,$aligned) | Out-Null
    Run $java @('-jar',$signer,'sign','--ks',$keyStore,'--ks-key-alias','zhigeng','--ks-pass',"file:$passwordFile",'--v4-signing-enabled','false','--out',$signed,$aligned) | Out-Null
    $signature = Run $java @('-jar',$signer,'verify','--verbose','--print-certs',$signed)
    [IO.File]::WriteAllLines((Join-Path $evidence ($FileName + '.signature.txt')),[string[]]$signature,$utf8)
    Run $align @('-c','4',$signed) | Out-Null
    return $signed
}
$apk = Join-Path $output "ZhiGeng-Android-$version.apk"
if (-not $TestsOnly) {
$apk = Finish-Apk $unsigned (Join-Path $workspace 'dex') "ZhiGeng-Android-$version.apk"
$badging = Run $aapt @('dump','badging',$apk)
[IO.File]::WriteAllLines((Join-Path $evidence 'apk-badging.txt'),[string[]]$badging,$utf8)
$zip = [IO.Compression.ZipFile]::OpenRead($apk)
try {
    $entries = @($zip.Entries | ForEach-Object { $_.FullName })
    foreach ($required in @('AndroidManifest.xml','classes.dex','assets/index.html','assets/fonts/LXGWWenKaiGBScreen.ttf','assets/fonts/LXGWWenKai-OFL.txt','assets/reading_sources.json')) { if ($required -notin $entries) { throw "Missing $required" } }
    if ($entries | Where-Object { $_ -match '\.(p12|jks|key|sqlite3|db)$|signing-password|(^|/)\.env' }) { throw 'Unexpected private data in APK.' }
    [IO.File]::WriteAllLines((Join-Path $evidence 'apk-entries.txt'),[string[]]$entries,$utf8)
} finally { $zip.Dispose() }
$result = [ordered]@{version=$version; package='cn.zhigeng.brief'; minimumApi=26; targetApi=35; apk=$apk; bytes=(Get-Item -LiteralPath $apk).Length; sha256=(Get-FileHash -LiteralPath $apk -Algorithm SHA256).Hash.ToLowerInvariant(); signatureVerified=$true; zipAligned=$true; buildWorkspace=$workspace}
[IO.File]::WriteAllText((Join-Path $evidence 'build.json'),($result | ConvertTo-Json),$utf8)
}
if (-not (Test-Path -LiteralPath $apk)) { throw 'Build the main APK before using -TestsOnly.' }
if ($Tests -or $TestsOnly) {
    $testFolder = Join-Path $workspace 'test'
    Copy-Item -LiteralPath (Join-Path $root 'test') -Destination $testFolder -Recurse
    $testClasses = Join-Path $workspace 'test-classes'; $testDex = Join-Path $workspace 'test-dex'
    [void][IO.Directory]::CreateDirectory($testClasses); [void][IO.Directory]::CreateDirectory($testDex)
    $testApk = Join-Path $workspace 'test.apk'
    Run $aapt @('link','-I',$api,'--manifest',(Join-Path $testFolder 'AndroidManifest.xml'),'-o',$testApk) | Out-Null
    Run $javac @('--release','8','-encoding','UTF-8','-classpath',$api,'-d',$testClasses,(Join-Path $testFolder 'AndroidSmoke.java')) | Out-Null
    $testFiles = @(Get-ChildItem -LiteralPath $testClasses -File -Recurse -Filter '*.class' | Select-Object -ExpandProperty FullName)
    Run $java (@('-cp',$dexer,'com.android.tools.r8.D8','--release','--min-api','26','--lib',$api,'--output',$testDex) + $testFiles) | Out-Null
    Finish-Apk $testApk $testDex 'ZhiGeng-Android-Smoke.apk' | Write-Output
}
Write-Output $apk
