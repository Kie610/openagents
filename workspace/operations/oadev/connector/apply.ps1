<#
OAdev fork, prototype 8: put the turn-gate hook into the installed agent launcher.

  powershell -ExecutionPolicy Bypass -File apply.ps1 [-LauncherDir <dir>] [-DryRun]

What it does (idempotent; safe to run twice):
  1. checks base.js has exactly one "await this._handleMessage(current);" line
  2. keeps a pristine copy: base.js.oadev-backup (first run only) + a timestamped copy
  3. copies oadev-turn-gate.js next to base.js and rewrites that one line
     (marked "oadev-turn-gate")
  4. node --check base.js; on failure the pristine copy is put back
  5. writes the opt-in flag ~/.openagents/oadev-turn-gate.on

It does NOT restart the daemon: adapters run inside it, so the hook takes
effect only after a full daemon restart (from the OpenAgents launcher). That
restart stops every agent on this host for a few seconds — do it at a
planned moment. Undo with revert.ps1.
A launcher update replaces base.js and silently drops the hook; run this
again (the backend shows enforced=false for agents without it).
#>
param(
  [string]$LauncherDir = (Join-Path $env:USERPROFILE ".openagents\nodejs\node_modules\@openagents-org\agent-launcher"),
  [string]$Node = (Join-Path $env:USERPROFILE ".openagents\nodejs\node.exe"),
  [switch]$DryRun
)
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$module = Join-Path $here "..\..\..\..\packages\agent-connector\src\adapters\oadev-turn-gate.js"
$adapters = Join-Path $LauncherDir "src\adapters"
$base = Join-Path $adapters "base.js"
if (-not (Test-Path $base)) { throw "base.js not found: $base" }
if (-not (Test-Path $module)) { throw "hook module not found: $module" }
$version = (Get-Content (Join-Path $LauncherDir "package.json") -Raw | ConvertFrom-Json).version
$text = [IO.File]::ReadAllText($base)
$nl = if ($text.Contains("`r`n")) { "`r`n" } else { "`n" }
$hooked = $text.Contains("oadev-turn-gate")

if (-not $hooked) {
  $pattern = '(?m)^(?<indent>[ \t]*)await this\._handleMessage\(current\);[ \t]*\r?$'
  $found = [regex]::Matches($text, $pattern)
  if ($found.Count -ne 1) { throw "expected exactly one _handleMessage(current) line, found $($found.Count) (launcher $version)" }
  $indent = $found[0].Groups["indent"].Value
  $replacement = "$indent// oadev-turn-gate (OAdev fork, prototype 8): wait while a workflow approval holds this channel$nl" +
                 "$indent" + 'if (await require("./oadev-turn-gate").waitTurn(this, channel, current, generation)) await this._handleMessage(current);'
  $patched = [regex]::Replace($text, $pattern, [System.Text.RegularExpressions.MatchEvaluator]{ param($m) $replacement })
}

if ($DryRun) {
  "launcher $version at $LauncherDir"
  if ($hooked) { "already hooked; would refresh the module and the flag" } else { "would hook base.js (indent '$indent') and copy the module" }
  return
}

$pristine = "$base.oadev-backup"
if (-not $hooked) {
  if (-not (Test-Path $pristine)) { Copy-Item $base $pristine }
  Copy-Item $base ("$base.oadev-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
}
Copy-Item $module (Join-Path $adapters "oadev-turn-gate.js") -Force
if (-not $hooked) { [IO.File]::WriteAllText($base, $patched) }

& $Node --check $base
if ($LASTEXITCODE -ne 0) {
  if (Test-Path $pristine) { Copy-Item $pristine $base -Force }
  throw "node --check failed; base.js restored from $pristine"
}
& $Node --check (Join-Path $adapters "oadev-turn-gate.js")
if ($LASTEXITCODE -ne 0) { throw "node --check failed on the hook module" }

$flag = Join-Path $env:USERPROFILE ".openagents\oadev-turn-gate.on"
@{ applied_at = (Get-Date).ToString("o"); launcher = $version } | ConvertTo-Json | Set-Content -Encoding utf8 $flag
"hooked launcher $version (" + $(if ($hooked) { "was already hooked" } else { "new" }) + "); flag $flag"
"Restart the agent daemon from the OpenAgents launcher to load it (all agents on this host pause a few seconds)."
