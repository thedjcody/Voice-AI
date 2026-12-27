$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
try {
    if (Test-Path -LiteralPath '.cargo-local\bin\cargo.exe') {
        $env:RUSTUP_HOME = Join-Path $PSScriptRoot '.rustup'
        $env:CARGO_HOME = Join-Path $PSScriptRoot '.cargo-local'
        $env:PATH = "$env:CARGO_HOME\bin;$env:PATH"
    }
    cargo test --release --locked
    if ($LASTEXITCODE -ne 0) {throw 'Tests failed'}
    cargo build --release --locked
    if ($LASTEXITCODE -ne 0) {throw 'Build failed'}
    Copy-Item -LiteralPath 'target\release\voice-ai.exe' -Destination 'Voice AI Rust.exe' -Force
} finally {
    Pop-Location
}
