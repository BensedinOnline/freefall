<#
Install the enhanced Freefall on Windows in one go:
- builds the Windows client into ~\freefall-enhanced\bin\freefall-windows.exe,
  where the MCP server's freefall_attach looks for it;
- with -Tray, adds the Start menu shortcut for the tray (Ctrl+Alt+Space);
  with -StartWithWindows, the tray also starts when you sign in;
- with -McpForClaude, registers the Freefall MCP server for Claude Code.

  powershell -ExecutionPolicy Bypass -File scripts\install-enhanced.ps1 -Tray -StartWithWindows -McpForClaude

Needs Rust (rustup, MSVC toolchain) and the Visual Studio C++ build tools.
The build goes to C:\ft: paths under clients\target can pass the 260-character
limit the linker has (clients\windows\README.md).
#>
param([switch]$Tray, [switch]$StartWithWindows, [switch]$McpForClaude)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo '.venv\Scripts\python.exe'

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
if ($Tray -or $StartWithWindows) {
    $mode = if ($StartWithWindows) { 'startup' } else { 'menu' }
    & $python -I -m freefall.cli tray --shortcuts $mode
    if ($LASTEXITCODE -ne 0) { throw "creating the tray shortcuts failed ($LASTEXITCODE)" }
}
if ($McpForClaude) {
    $freefall = Join-Path $repo '.venv\Scripts\freefall.exe'
    claude mcp add freefall --scope user -- $freefall mcp
    if ($LASTEXITCODE -ne 0) { "Claude Code MCP: already registered, or claude is not on PATH" }
}
