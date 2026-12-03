[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$SettingsPath,

    [switch]$Remove
)

# Structured PreToolUse registration of the MxAgile control-plane adapter in Claude settings.
# Ownership: only hook entries whose command contains $Marker are FRAMEWORK_OWNED_GENERATED;
# every other entry is preserved untouched. Unparseable settings are UNKNOWN and never rewritten.

$ErrorActionPreference = 'Stop'
$Marker = '.mxagile/tools/control-plane/enforcement.py'
$Matcher = 'Write|Edit|MultiEdit|NotebookEdit|Bash|Task|Agent|mcp__.*'

function Write-Status { param([string]$Status, [string]$Detail) [ordered]@{ status = $Status; settings = $SettingsPath; detail = $Detail } | ConvertTo-Json -Compress }

function Test-OwnedCommand {
    param([object]$Hook, [object]$Registration)
    if ($null -eq $Hook -or -not $Hook.PSObject.Properties['command']) { return $false }
    $command = [string]$Hook.command
    return ($command.Contains($Registration.Marker) -and (-not $Registration.Operation -or $command -match '\bsession-start\b'))
}

function Test-OwnedGroup {
    param([object]$Group, [object]$Registration)
    if ($null -eq $Group) { return $false }
    $hooks = $Group.PSObject.Properties['hooks']
    if (-not $hooks -or $hooks.Value -isnot [System.Array]) { return $false }
    return @($hooks.Value | Where-Object { Test-OwnedCommand $_ $Registration }).Count -gt 0
}

$settings = $null
if (Test-Path -LiteralPath $SettingsPath -PathType Leaf) {
    $original = [System.IO.File]::ReadAllText($SettingsPath)
    try { $settings = ConvertFrom-Json -InputObject $original -ErrorAction Stop } catch {
        Write-Status 'UNKNOWN_OWNERSHIP' 'settings.json is not valid JSON; not modified.'; exit 3
    }
    if ($settings -isnot [System.Management.Automation.PSCustomObject]) {
        Write-Status 'UNKNOWN_OWNERSHIP' 'settings.json is not a JSON object; not modified.'; exit 3
    }
} elseif ($Remove) {
    Write-Status 'NOT_REGISTERED' 'settings.json absent.'; exit 0
} else {
    $settings = [pscustomobject]@{}
    $original = $null
}

$hooksProperty = $settings.PSObject.Properties['hooks']
if ($hooksProperty -and $hooksProperty.Value -isnot [System.Management.Automation.PSCustomObject]) {
    Write-Status 'UNKNOWN_OWNERSHIP' 'hooks is not an object; not modified.'; exit 3
}
if (-not $hooksProperty) {
    if ($Remove) { Write-Status 'NOT_REGISTERED' 'no hooks.'; exit 0 }
    $settings | Add-Member -NotePropertyName hooks -NotePropertyValue ([pscustomobject]@{})
    $hooksProperty = $settings.PSObject.Properties['hooks']
}
$commands = [pscustomobject]@{ PreToolUse = ''; PostToolUse = ''; SessionStart = '' }
if (-not $Remove) {
    if (-not [System.IO.Path]::IsPathRooted($SettingsPath) -or $SettingsPath -match '^[A-Za-z]:(?![\\/])' -or
        ([System.IO.Path]::DirectorySeparatorChar -eq '\' -and $SettingsPath -match '^[\\/](?![\\/])')) {
        Write-Status 'UNKNOWN_OWNERSHIP' 'Absolute canonical settings path required; not modified.'; exit 3
    }
    $settingsFile = [System.IO.FileInfo]::new([System.IO.Path]::GetFullPath($SettingsPath))
    if ($settingsFile.Name -ne 'settings.json' -or $settingsFile.Directory.Name -ne '.claude') {
        Write-Status 'UNKNOWN_OWNERSHIP' 'Canonical .claude/settings.json binding required; not modified.'; exit 3
    }
    $projectRoot = $settingsFile.Directory.Parent.FullName
    $generate = 'import json,sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);from project_compatibility import control_plane_hook_commands;print(json.dumps(control_plane_hook_commands(Path(sys.argv[2]))))'
    $generated = & python -I -B -c $generate $PSScriptRoot $projectRoot
    $generateExit = $LASTEXITCODE
    if ($generateExit -ne 0) {
        Write-Status 'UNKNOWN_OWNERSHIP' 'Canonical launcher generation failed; settings not modified.'; exit 3
    }
    $commands = $generated | ConvertFrom-Json -ErrorAction Stop
}
$registrations = @(
    [pscustomobject]@{ Name = 'PreToolUse'; Marker = $Marker; Operation = ''; Group = [pscustomobject]@{
        matcher = $Matcher; hooks = @([pscustomobject]@{ type = 'command'; command = $commands.PreToolUse; timeout = 60 }) } },
    [pscustomobject]@{ Name = 'PostToolUse'; Marker = $Marker; Operation = ''; Group = [pscustomobject]@{
        matcher = 'Write|Edit|MultiEdit'; hooks = @([pscustomobject]@{ type = 'command'; timeout = 60;
            command = $commands.PostToolUse }) } },
    [pscustomobject]@{ Name = 'SessionStart'; Marker = '.mxagile/tools/framework_update_recovery.py'; Operation = 'session-start'; Group = [pscustomobject]@{
        hooks = @([pscustomobject]@{ type = 'command'; timeout = 15;
            command = $commands.SessionStart }) } }
)
$ownedCount = 0
$foreignCount = 0
foreach ($registration in $registrations) {
    $event = $hooksProperty.Value.PSObject.Properties[$registration.Name]
    if ($event -and $event.Value -isnot [System.Array]) {
        Write-Status 'UNKNOWN_OWNERSHIP' "$($registration.Name) is not an array; not modified."; exit 3
    }
    $foreign = @(if ($event) { $event.Value | Where-Object { -not (Test-OwnedGroup $_ $registration) } })
    $ownedBefore = @(if ($event) { $event.Value | Where-Object { Test-OwnedGroup $_ $registration } })
    foreach ($group in $ownedBefore) {
        if (@($group.hooks | Where-Object { -not (Test-OwnedCommand $_ $registration) }).Count -gt 0) {
            Write-Status 'UNKNOWN_OWNERSHIP' "$($registration.Name) mixes MxAgile with foreign hooks; not modified."; exit 3
        }
    }
    $ownedCount += $ownedBefore.Count
    $foreignCount += $foreign.Count
    if ($Remove) {
        if ($ownedBefore.Count -eq 0) { continue }
        if ($foreign.Count -gt 0) { $event.Value = $foreign } else { $hooksProperty.Value.PSObject.Properties.Remove($registration.Name) }
    } else {
        $desired = @($registration.Group) + $foreign
        if ($event) { $event.Value = $desired } else { $hooksProperty.Value | Add-Member -NotePropertyName $registration.Name -NotePropertyValue $desired }
    }
}
if ($Remove -and $ownedCount -eq 0) { Write-Status 'NOT_REGISTERED' 'no MxAgile entry.'; exit 0 }
$status = if ($Remove) { 'REMOVED' } elseif ($ownedCount -eq 0) { 'REGISTERED' } else { 'CURRENT' }

$json = (ConvertTo-Json -InputObject $settings -Depth 100) + [Environment]::NewLine
if ($null -ne $original -and $json -eq $original) { Write-Status $status 'unchanged'; exit 0 }
if ($status -eq 'CURRENT') { $status = 'UPDATED' }
$directory = Split-Path -Parent $SettingsPath
if (-not (Test-Path -LiteralPath $directory)) { New-Item -ItemType Directory -Path $directory -Force | Out-Null }
$temporary = "$SettingsPath.$([guid]::NewGuid().ToString('N')).tmp"
[System.IO.File]::WriteAllText($temporary, $json, [System.Text.UTF8Encoding]::new($false))
Move-Item -LiteralPath $temporary -Destination $SettingsPath -Force
Write-Status $status "MxAgile entries first; $foreignCount foreign hook group(s) preserved."
exit 0
