$ErrorActionPreference = 'Stop'
$compiler = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (!(Test-Path $compiler)) {
    choco install innosetup --version=6.4.3 -y --no-progress
    if ($LASTEXITCODE) { throw 'Inno Setup installation failed' }
}
# ISCC.exe file metadata can differ from the compiler version.
$probe = Join-Path $env:RUNNER_TEMP 'check-inno.iss'
@'
#if PREPROCVER < 0x06000000 || PREPROCVER >= 0x07000000
  #error Inno Setup 6 required
#endif
[Setup]
AppName=Compiler check
AppVersion=1.0
DefaultDirName={autopf}\CompilerCheck
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=.
OutputBaseFilename=check-inno
'@ | Set-Content -Encoding ascii $probe
& $compiler $probe
if ($LASTEXITCODE -or !(Test-Path "$env:RUNNER_TEMP\check-inno.exe")) {
    throw 'Inno Setup 6 compiler check failed'
}
