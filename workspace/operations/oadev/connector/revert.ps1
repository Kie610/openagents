<#
OAdev fork, prototype 8: take the turn-gate hook out of the installed agent launcher.

  powershell -ExecutionPolicy Bypass -File revert.ps1 [-LauncherDir <dir>]

Removes the opt-in flag first (so the hook goes quiet within a minute even
before a restart), then puts back the pristine base.js kept by apply.ps1 and
deletes the hook module. Restart the daemon afterwards to unload it.
#>
param(
  [string]$LauncherDir = (Join-Path $env:USERPROFILE ".openagents\nodejs\node_modules\@openagents-org\agent-launcher"),
  [string]$Node = (Join-Path $env:USERPROFILE ".openagents\nodejs\node.exe")
)
$ErrorActionPreference = "Stop"
$flag = Join-Path $env:USERPROFILE ".openagents\oadev-turn-gate.on"
if (Test-Path $flag) { Remove-Item $flag -Force; "flag removed" }
$adapters = Join-Path $LauncherDir "src\adapters"
$base = Join-Path $adapters "base.js"
$pristine = "$base.oadev-backup"
if ([IO.File]::ReadAllText($base).Contains("oadev-turn-gate")) {
  if (-not (Test-Path $pristine)) { throw "no pristine copy at $pristine; restore base.js from the launcher package" }
  Copy-Item $pristine $base -Force
  & $Node --check $base
  if ($LASTEXITCODE -ne 0) { throw "restored base.js does not parse" }
  "base.js restored"
} else { "base.js has no hook" }
$mod = Join-Path $adapters "oadev-turn-gate.js"
if (Test-Path $mod) { Remove-Item $mod -Force; "hook module removed" }
"Restart the agent daemon from the OpenAgents launcher to unload it."
