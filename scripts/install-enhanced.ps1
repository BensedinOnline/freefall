<#
Install the enhanced Freefall on Windows in one go:
- builds the Windows client into ~\freefall-enhanced\bin\freefall-windows.exe,
  where the MCP server's freefall_attach looks for it;
- with -Tray, adds the Start menu shortcut for the tray (Ctrl+Alt+Space);
  with -StartWithWindows, the tray also starts when you sign in;
- with -McpForClaude, registers the Freefall MCP server for Claude Code;
- on a fresh PC, first creates .venv with Freefall's Python packages
  (voice and on-device speech included). -SkipClient skips the Rust build.
Or double-click "Install Freefall.cmd" in the Freefall folder: all of it.

  powershell -ExecutionPolicy Bypass -File scripts\install-enhanced.ps1 -Tray -StartWithWindows -McpForClaude

Needs Rust (rustup, MSVC toolchain) and the Visual Studio C++ build tools.
The build goes to C:\ft: paths under clients\target can pass the 260-character
limit the linker has (clients\windows\README.md).
#>
param([switch]$Tray, [switch]$StartWithWindows, [switch]$McpForClaude, [switch]$SkipClient)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo '.venv\Scripts\python.exe'

# A fresh PC: the Python environment with the voice and on-device speech
# extras (Python 3.12 or 3.13 from python.org or the Microsoft Store).
if (-not (Test-Path $python)) {
    $py = Get-Command py -ErrorAction SilentlyContinue
    if ($py) { & py -3.13 -m venv (Join-Path $repo '.venv') } else { & python -m venv (Join-Path $repo '.venv') }
    if (-not (Test-Path $python)) { throw 'could not create .venv: install Python 3.13 first (python.org)' }
    & $python -m pip install --upgrade pip
    & $python -m pip install -e "$repo[voice,local-stt]"
    if ($LASTEXITCODE -ne 0) { throw "installing Freefall's Python packages failed ($LASTEXITCODE)" }
}
if ($SkipClient) { $env:FREEFALL_SKIP_CLIENT = '1' }

$env:Path = "$env:USERPROFILE\.cargo\bin;" + $env:Path
if (-not $env:CARGO_TARGET_DIR) { $env:CARGO_TARGET_DIR = 'C:\ft' }
$bin = Join-Path $env:USERPROFILE 'freefall-enhanced\bin'
if (-not $env:FREEFALL_SKIP_CLIENT) {
    if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
        throw 'Rust is needed to build the Windows client: install it from https://rustup.rs, then run this again'
    }
    Push-Location (Join-Path $repo 'clients')
    try {
        cargo build --release -p freefall-windows --locked
        if ($LASTEXITCODE -ne 0) { throw "cargo build failed ($LASTEXITCODE)" }
    } finally { Pop-Location }
    New-Item -ItemType Directory -Force $bin | Out-Null
    # The running client holds its exe: copy beside it and swap, so an update
    # never fails because a session is open.
    $target = Join-Path $bin 'freefall-windows.exe'
    Copy-Item (Join-Path $env:CARGO_TARGET_DIR 'release\freefall-windows.exe') "$target.new" -Force
    if (Test-Path $target) { Move-Item $target "$target.old" -Force -ErrorAction SilentlyContinue }
    Move-Item "$target.new" $target -Force
    Remove-Item "$target.old" -Force -ErrorAction SilentlyContinue
    "installed: $target"
}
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
