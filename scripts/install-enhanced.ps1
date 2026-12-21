<#
Build the enhanced Windows client and install it where the MCP server's
freefall_attach looks for it: ~\freefall-enhanced\bin\freefall-windows.exe.

  powershell -ExecutionPolicy Bypass -File scripts\install-enhanced.ps1

Needs Rust (rustup, MSVC toolchain) and the Visual Studio C++ build tools.
The build goes to C:\ft: paths under clients\target can pass the 260-character
limit the linker has (clients\windows\README.md).
#>
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$env:Path = "$env:USERPROFILE\.cargo\bin;" + $env:Path
if (-not $env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR = 'C:\ft' }
Push-Location (Join-Path $repo 'clients')
try {
    cargo build --release -p freefall-windows --locked
    if ($LASTEXITCODE -ne 0) { throw "cargo build failed ($LASTEXITCODE)" }
} finally { Pop-Location }
$bin = Join-Path $env:USERPROFILE 'freefall-enhanced\bin'
New-Item -ItemType Directory -Force $bin | Out-Null
Copy-Item (Join-Path $env:CARGO_TARGET_DIR 'release\freefall-windows.exe') $bin -Force
"installed: $bin\freefall-windows.exe"
