# Build the native Rust desktop application. No Python runtime is required.
param([switch]$Offline)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (Test-Path -LiteralPath '.cargo-local\bin\cargo.exe') {
        $env:RUSTUP_HOME = Join-Path $PSScriptRoot '.rustup'
        $env:CARGO_HOME = Join-Path $PSScriptRoot '.cargo-local'
        $env:PATH = "$env:CARGO_HOME\bin;$env:PATH"
    }
    $cargoFlags = @('--release', '--locked')
    if ($Offline) { $cargoFlags += '--offline' }
    cargo test @cargoFlags
    if ($LASTEXITCODE -ne 0) { throw 'Rust tests failed' }
    cargo build @cargoFlags
    if ($LASTEXITCODE -ne 0) { throw 'Rust build failed' }
    $source = Join-Path $PSScriptRoot 'target\release\voice-ai.exe'
    $destination = Join-Path $PSScriptRoot 'Voice AI Rust.exe'
    Copy-Item -LiteralPath $source -Destination $destination -Force
    if ((Get-FileHash -LiteralPath $source).Hash -ne (Get-FileHash -LiteralPath $destination).Hash) {
        throw 'Executable integrity check failed'
    }
    Write-Host ('Built Voice AI ' + (Get-Item -LiteralPath $destination).VersionInfo.ProductVersion)
} finally {
    Pop-Location
}
