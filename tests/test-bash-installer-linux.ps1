[CmdletBinding()]
param()

# Bash installer on Linux/macOS: install-mxagile.sh -> mxagile-setup.ps1 -> install-core.ps1
# into a disposable fixture project. Pins the Linux projection path fix, the project-independent
# control-plane registration and the persisted default control-plane mode.
# mxcli is a local stub: this suite verifies installation plumbing, not real mxcli behavior.
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$failures = 0
$checks = 0

function Assert-True {
    param([bool]$Condition, [string]$Message)
    $script:checks++
    if ($Condition) { Write-Host "PASS: $Message" } else { Write-Host "FAIL: $Message"; $script:failures++ }
}

if ($IsWindows -or $PSVersionTable.PSEdition -ne 'Core') {
    Write-Host 'NOT_RUN: bash installer suite requires Linux or macOS (unavailable is not a pass).'
    exit 0
}
$bash = Get-Command bash -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $bash) {
    Write-Host 'NOT_RUN: bash is not available (unavailable is not a pass).'
    exit 0
}

$fixture = Join-Path ([IO.Path]::GetTempPath()) ("mxagile-bash-installer-" + [guid]::NewGuid().ToString('N'))
$projectRoot = Join-Path $fixture 'project with spaces'
New-Item -ItemType Directory -Path $projectRoot -Force | Out-Null
try {
    New-Item -ItemType File -Path (Join-Path $projectRoot 'project.mpr') | Out-Null
    & git -C $projectRoot init -q
    & git -C $projectRoot -c user.name=fixture -c user.email=fixture@mxagile.invalid add project.mpr
    & git -C $projectRoot -c user.name=fixture -c user.email=fixture@mxagile.invalid commit -qm 'fixture project'
    $stub = Join-Path $projectRoot 'mxcli'
    Set-Content -LiteralPath $stub -Value "#!/bin/sh`necho 'mxcli version v0.0.0-stub'`nexit 0" -NoNewline
    & chmod +x $stub

    $log = Join-Path $fixture 'install.log'
    & $bash.Source (Join-Path $repoRoot 'install-mxagile.sh') -ProjectRoot $projectRoot -DistributionSource $repoRoot -NonInteractive *> $log
    $exit = $LASTEXITCODE
    $text = Get-Content -LiteralPath $log -Raw
    Assert-True ($exit -eq 0) "bash installer exits 0 (exit $exit)"
    Assert-True ($text -notmatch 'MakeRelativeUri|relative URI') 'projection generator computes relative paths on Linux'

    $settingsPath = Join-Path $projectRoot '.claude/settings.json'
    Assert-True (Test-Path -LiteralPath $settingsPath -PathType Leaf) 'Claude settings registered'
    if (Test-Path -LiteralPath $settingsPath -PathType Leaf) {
        $settings = Get-Content -LiteralPath $settingsPath -Raw
        Assert-True ($settings -match 'enforcement\.py') 'control-plane PreToolUse hook registered'
        Assert-True (-not $settings.Contains($projectRoot)) 'registration embeds no absolute project root'
    }
    $provenancePath = Join-Path $projectRoot '.mxagile/state/core-provenance.json'
    if (Test-Path -LiteralPath $provenancePath -PathType Leaf) {
        $provenance = Get-Content -LiteralPath $provenancePath -Raw | ConvertFrom-Json
        Assert-True ($provenance.control_plane_mode -eq 'advisory') "default control-plane mode persisted as advisory (got '$($provenance.control_plane_mode)')"
    } else {
        Assert-True $false 'core provenance written'
    }
    Assert-True ($text -match 'CONTROL_PLANE_HOOK: .*(mode advisory|INACTIVE_NO_PYTHON)') 'installer reports the effective control-plane state'
    if ($exit -ne 0 -or $failures -gt 0) { Write-Host ($text -split "`n" | Select-Object -Last 40 | Out-String) }
} finally {
    Remove-Item -LiteralPath $fixture -Recurse -Force -ErrorAction SilentlyContinue
}

Write-Host "Checks: $checks, Failures: $failures"
if ($failures -gt 0) { exit 1 }
exit 0
