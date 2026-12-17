param(
    [string]$PythonRoot = (Join-Path $env:ProgramFiles 'Freefall\brain\python'),
    [string]$Cargo = 'cargo',
    [string]$Toolchain = '',
    [switch]$WithSpeech
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path -Parent $PSScriptRoot
$Output = Join-Path $Repo 'build\windows-patched'
$Target = Join-Path $Repo 'build\windows-patched-target'
$PythonRuntime = Join-Path $Output 'python-runtime'
if (-not (Test-Path -LiteralPath (Join-Path $PythonRoot 'pythonw.exe'))) {
    throw 'Provide the path to the Freefall 0.2.0 Windows Python runtime with -PythonRoot.'
}

$CargoArguments = @()
if ($Toolchain) { $CargoArguments += "+$Toolchain" }
$CargoArguments += @('build', '--locked', '--release', '--manifest-path', (Join-Path $Repo 'clients\Cargo.toml'),
                    '--target-dir', $Target, '-p', 'freefall-windows', '--bin', 'freefall-windows')
& $Cargo @CargoArguments
if ($LASTEXITCODE -ne 0) { throw 'The Windows client build failed.' }

New-Item -ItemType Directory -Path $Output, $PythonRuntime -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $Target 'release\freefall-windows.exe') -Destination $Output -Force
Get-ChildItem -LiteralPath $PythonRoot -Force | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination $PythonRuntime -Recurse -Force
}

function Receive-VerifiedFile([string]$Url, [string]$Path, [string]$Sha256) {
    if ((Test-Path -LiteralPath $Path) -and (Get-FileHash -LiteralPath $Path).Hash -eq $Sha256) { return }
    $Download = "$Path.download"
    Invoke-WebRequest -Uri $Url -OutFile $Download
    if ((Get-FileHash -LiteralPath $Download).Hash -ne $Sha256) {
        throw "Checksum mismatch for $Url"
    }
    Move-Item -LiteralPath $Download -Destination $Path -Force
}

if ($WithSpeech) {
    $Speech = Join-Path $Output 'speech'
    New-Item -ItemType Directory -Path $Speech -Force | Out-Null
    $Archive = Join-Path $Speech 'whisper-bin-x64.zip'
    Receive-VerifiedFile 'https://github.com/ggml-org/whisper.cpp/releases/download/v1.8.2/whisper-bin-x64.zip' `
        $Archive 'b1514ebc099765e39fa37eb780b92a140a94c86bb0b3b3d98226b38825979732'
    Expand-Archive -LiteralPath $Archive -DestinationPath $Speech -Force
    Receive-VerifiedFile 'https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.bin' `
        (Join-Path $Speech 'ggml-base.bin') '60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe'
    & (Join-Path $PythonRuntime 'python.exe') -B -m pip install --disable-pip-version-check --no-deps `
        --only-binary=:all: --target (Join-Path $Output 'python') 'sounddevice==0.5.6'
    if ($LASTEXITCODE -ne 0) { throw 'The optional microphone dependency could not be installed.' }
}

Write-Output (Join-Path $Repo 'Freefall-Windows.cmd')
