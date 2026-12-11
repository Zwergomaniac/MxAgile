<#
.SYNOPSIS
    Writes a durable MxAgile Context Epoch checkpoint.

.DESCRIPTION
    Reads actual repository identity, branch, commit and dirty state.
    Optionally reads planning/lifecycle/process-state.yaml for current phase.
    Preserves existing evidence from prior checkpoint when -PreserveEvidence is set.
    Writes atomically: temp file first, validate required fields, then rename.
    Does not store secrets, credentials, or sensitive values.

    Primary operational store: .concord/context-epoch.yaml (gitignored).
    Explicit handoff copy:     planning/lifecycle/context-epoch.yaml  (git-tracked).
    Use -WriteHandoffCopy to create the handoff copy intentionally.

.PARAMETER ProjectRoot
    Absolute path to the project root.

.PARAMETER MissionId
    Unique mission identifier, e.g. MISSION-2026-W01-CTX.

.PARAMETER MissionObjective
    One-sentence mission goal.

.PARAMETER MissionStatus
    active | paused | interrupted | complete | failed

.PARAMETER Wave
    MxAgile wave, e.g. W01. Auto-detected from process-state.yaml if omitted.

.PARAMETER CurrentPhase
    MxAgile lifecycle phase. Auto-detected from process-state.yaml if omitted.

.PARAMETER EpochId
    Current epoch identifier, e.g. EPOCH-001.

.PARAMETER RolloverReason
    Why this epoch was started (initial_epoch | manual_rollover | ...).

.PARAMETER NextAction
    Human-readable description of the next safe action.

.PARAMETER NextActionSafe
    True if the next action can run without additional confirmation.

.PARAMETER NextChecklistItem
    Specific checklist item to resume from, e.g. W01-03.

.PARAMETER HotContextSummary
    1-3 sentence HOT context summary. Must not contain COLD evidence.

.PARAMETER VerifiedClaimsYaml
    Optional pre-formatted YAML block (list items, 2-space indent) for verified claims.

.PARAMETER FailedClaimsYaml
    Optional pre-formatted YAML block for failed claims.

.PARAMETER UnverifiedClaimsYaml
    Optional pre-formatted YAML block for unverified claims.

.PARAMETER DecisionsYaml
    Optional pre-formatted YAML block for decisions.

.PARAMETER PreserveEvidence
    If set, reads existing checkpoint and carries forward its evidence arrays.
    Parameters VerifiedClaimsYaml/FailedClaimsYaml/UnverifiedClaimsYaml/DecisionsYaml
    override specific sections; the rest are inherited from the existing checkpoint.

.PARAMETER ExpectedHead
    Bound HEAD-transition postcondition. The canonical runner also supplies its EpochId,
    Wave, phase and matching RESYNC_REQUIRED receipt; this is not a generic HEAD override.

.PARAMETER ExpectedCheckpointSha256
    Compare-and-swap precondition for the prior operational checkpoint. A write-ahead
    receipt records the exact new checkpoint hash before atomic replacement.

.PARAMETER WriteHandoffCopy
    Also writes planning/lifecycle/context-epoch.yaml (git-tracked handoff copy).
#>

[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)]
    [string]$ProjectRoot,

    [string]$MissionId          = "",
    [string]$MissionObjective   = "MxAgile mission",
    [string]$MissionStatus      = "active",
    [string]$Wave               = "",
    [string]$CurrentPhase       = "",
    [string]$EpochId            = "EPOCH-001",
    [string]$RolloverReason     = "initial_epoch",
    [string]$NextAction         = "Re-sync and resume",
    [bool]$NextActionSafe       = $false,
    [string]$NextChecklistItem  = "",
    [string]$HotContextSummary  = "",

    [string]$VerifiedClaimsYaml   = "",
    [string]$FailedClaimsYaml     = "",
    [string]$UnverifiedClaimsYaml = "",
    [string]$DecisionsYaml        = "",
    [string]$ArtifactsYaml        = "",
    [string]$AdditionalArtifactsYaml = "",

    [string]$ExpectedHead = "",
    [string]$ExpectedCheckpointSha256 = "",
    [string]$FinalizationId = "",
    [switch]$PreserveEvidence,
    [switch]$WriteHandoffCopy
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

# A Python launcher can pass pwsh's module search path to Windows PowerShell.
# Bind native hash/security dependencies to this host, not an inherited edition.
foreach ($module in @('Microsoft.PowerShell.Utility', 'Microsoft.PowerShell.Security')) {
    Import-Module (Join-Path $PSHOME "Modules\$module\$module.psd1") -Scope Local -Force -ErrorAction Stop
}

$ProjectRoot = [System.IO.Path]::GetFullPath($ProjectRoot)
if (-not (Test-Path -LiteralPath $ProjectRoot -PathType Container)) {
    throw "ProjectRoot not found: $ProjectRoot"
}

$finalizationContext = $null
if ($FinalizationId) {
    $finalizationTool = Join-Path $ProjectRoot '.mxagile/tools/control-plane/commit_finalization.py'
    if (-not (Test-Path -LiteralPath $finalizationTool)) {
        $finalizationTool = Join-Path (Split-Path -Parent $PSScriptRoot) 'experiments/control-plane/commit_finalization.py'
    }
    $output = & python -B $finalizationTool --project-root $ProjectRoot checkpoint-preflight --id $FinalizationId --expected-head $ExpectedHead --before-hash $ExpectedCheckpointSha256 --phase $CurrentPhase
    if ($LASTEXITCODE -ne 0) { throw 'CF_CHECKPOINT_PREFLIGHT_FAILED' }
    $finalizationContext = ($output -join "`n") | ConvertFrom-Json
    if ($finalizationContext.state -ne 'READY_FOR_RESYNC') { throw 'CF_CHECKPOINT_PREFLIGHT_FAILED' }
}

function Test-MxAgileToolDigest {
    # Same identity as projection_io.digest_matches: raw SHA-256 (historical) or CRLF-folded text digest.
    param([string]$Path, $Expected)
    if (-not ($Expected -is [string]) -or -not $Expected) { return $false }
    $bytes = [IO.File]::ReadAllBytes($Path)
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $raw = -join ($sha.ComputeHash($bytes) | ForEach-Object { $_.ToString('x2') })
        if ($raw -eq $Expected) { return $true }
        $latin1 = [Text.Encoding]::GetEncoding(28591)  # byte-preserving 1:1 mapping
        $folded = $latin1.GetBytes($latin1.GetString($bytes).Replace("`r`n", "`n"))
        return ((-join ($sha.ComputeHash($folded) | ForEach-Object { $_.ToString('x2') })) -eq $Expected)
    } finally { $sha.Dispose() }
}

$atomicReplaceHelper = Join-Path $PSScriptRoot 'MxAgileAtomicReplace.ps1'
if (-not (Test-Path -LiteralPath $atomicReplaceHelper -PathType Leaf)) { throw 'ATOMIC_REPLACE_HELPER_UNAVAILABLE' }
$coreProvenancePath = Join-Path $ProjectRoot '.mxagile/state/core-provenance.json'
if (Test-Path -LiteralPath $coreProvenancePath -PathType Leaf) {
    $core = Get-Content -LiteralPath $coreProvenancePath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($core.PSObject.Properties.Name -contains 'artifact_contract') {
        if ($core.PSObject.Properties.Name -notcontains 'recovery_tools' -or
            $core.recovery_tools.PSObject.Properties.Name -notcontains 'MxAgileAtomicReplace.ps1' -or
            -not (Test-MxAgileToolDigest $atomicReplaceHelper $core.recovery_tools.'MxAgileAtomicReplace.ps1')) {
            throw 'RECOVERY_TOOL_INTEGRITY_FAILED: atomic Replace helper refused.'
        }
        $compatibilityTool = Join-Path $ProjectRoot '.mxagile/tools/project_compatibility.py'
        if (-not $core.artifact_contract -or -not (Test-Path -LiteralPath $compatibilityTool -PathType Leaf)) { throw 'CONTRACT_IDENTITY_NOT_OBSERVABLE: re-sync refused.' }
        if ($core.PSObject.Properties.Name -notcontains 'recovery_tools' -or
            -not (Test-MxAgileToolDigest $compatibilityTool $core.recovery_tools.'project_compatibility.py')) {
            throw 'RECOVERY_TOOL_INTEGRITY_FAILED: re-sync refused.'
        }
        $python = Get-Command python -ErrorAction SilentlyContinue
        if (-not $python) { $python = Get-Command python3 -ErrorAction SilentlyContinue }
        if (-not $python) { throw 'RESYNC_PREFLIGHT_UNAVAILABLE: Python required.' }
        $PSNativeCommandUseErrorActionPreference = $false
        # Windows PowerShell 5.1 drops empty native arguments. Omitted options preserve
        # the preflight's authoritative inference instead of consuming the next flag.
        $preflightArgs = @('-B', $compatibilityTool, 'resync-preflight', '--project-root', $ProjectRoot)
        foreach ($option in @(@('--mission-id', $MissionId), @('--wave', $Wave), @('--phase', $CurrentPhase))) {
            if ($FinalizationId -and $option[0] -eq '--phase') { continue }
            if (-not [string]::IsNullOrWhiteSpace($option[1])) { $preflightArgs += $option }
        }
        $preflightOutput = & $python.Source @preflightArgs
        $preflightExit = $LASTEXITCODE
        try {
            $preflight = ($preflightOutput -join "`n") | ConvertFrom-Json -ErrorAction Stop
            $properties = @($preflight.PSObject.Properties.Name)
            if ($null -eq $preflight -or $preflight -is [array] -or 'state' -notin $properties -or $preflight.state -isnot [string]) {
                throw 'Missing structured state.'
            }
        } catch {
            throw 'RESYNC_PREFLIGHT_INVALID_OUTPUT: Expected a structured preflight result; epoch unchanged.'
        }
        if ($preflightExit -ne 0 -or $preflight.state -ne 'READY_FOR_RESYNC') {
            $reasons = if ('reason_codes' -in $properties) { $preflight.reason_codes -join ', ' } else { 'PREFLIGHT_FAILED' }
            throw "RECONCILIATION_REQUIRED: $reasons"
        }
        if ('mission_id' -notin $properties -or $preflight.mission_id -isnot [string] -or [string]::IsNullOrWhiteSpace($preflight.mission_id) -or
            'wave_id' -notin $properties -or 'phase' -notin $properties) {
            throw 'RESYNC_PREFLIGHT_INVALID_OUTPUT: Ready result lacks its authoritative context; epoch unchanged.'
        }
        foreach ($field in @('wave_id', 'phase')) {
            if ($null -ne $preflight.$field -and $preflight.$field -isnot [string]) {
                throw "RESYNC_PREFLIGHT_INVALID_OUTPUT: Invalid context field $field; epoch unchanged."
            }
        }
        $MissionId = $preflight.mission_id
        $Wave = $preflight.wave_id
        $CurrentPhase = if ($FinalizationId) { $finalizationContext.phase } else { $preflight.phase }
    }
}

# ---------------------------------------------------------------------------
# Provision checkout-local runtime files without modifying tracked project configuration.
# ---------------------------------------------------------------------------
$runtimeHelper = Join-Path $PSScriptRoot 'local_runtime_exclusions.py'
if (-not (Test-Path -LiteralPath $runtimeHelper -PathType Leaf)) { throw 'LOCAL_RUNTIME_EXCLUSION_TOOL_MISSING' }
if ((Test-Path -LiteralPath $coreProvenancePath -PathType Leaf) -and
    $runtimeHelper -eq (Join-Path $ProjectRoot '.mxagile/tools/local_runtime_exclusions.py')) {
    if ($core.PSObject.Properties.Name -notcontains 'recovery_tools' -or
        $core.recovery_tools.PSObject.Properties.Name -notcontains 'local_runtime_exclusions.py' -or
        -not (Test-MxAgileToolDigest $runtimeHelper $core.recovery_tools.'local_runtime_exclusions.py')) {
        throw 'RECOVERY_TOOL_INTEGRITY_FAILED: local runtime provisioning refused.'
    }
}
$runtimeOutput = & python -B $runtimeHelper --project-root $ProjectRoot
if ($LASTEXITCODE -ne 0) { throw "LOCAL_CONCORD_RUNTIME_EXCLUSION_FAILED: $runtimeOutput" }

# ---------------------------------------------------------------------------
# Helper: extract a YAML array block (e.g. verified:, failed:) from content
# ---------------------------------------------------------------------------
function Extract-YamlBlock {
    param([string]$content, [string]$key)
    if ([string]::IsNullOrEmpty($content)) { return "" }
    $lines = $content -split "`r?`n"
    $collecting = $false
    $indentless = $false
    $result = [System.Collections.Generic.List[string]]::new()
    foreach ($line in $lines) {
        if ($line -match "^${key}:\s*\[\]") { return "" }
        if ($line -match "^${key}:") {
            $collecting = $true
            continue
        }
        if ($collecting) {
            if ($line -match '^\S' -and $line -notmatch '^-(\s|$)') { break }
            if ($line -match '^-(\s|$)') { $indentless = $true }
            if (-not [string]::IsNullOrWhiteSpace($line)) {
                $result.Add($(if ($indentless) { '  ' + $line } else { $line }))
            }
        }
    }
    if ($result.Count -eq 0) { return "" }
    return ($result -join "`n")
}

# ---------------------------------------------------------------------------
# Helper: escape a value for a YAML double-quoted scalar
# ---------------------------------------------------------------------------
function Format-YamlStr {
    param([string]$val)
    if ([string]::IsNullOrEmpty($val)) { return '""' }
    $esc = $val -replace '\\', '\\' -replace '"', '\"' -replace "`n", '\n' -replace "`r", ''
    return """$esc"""
}

# ---------------------------------------------------------------------------
# Read git state (best-effort; never throws on missing git)
# ---------------------------------------------------------------------------
$branch      = "unknown"
$commit      = "unknown"
$workingTree = "unknown"
$repoId      = ""

# Git calls: use Continue locally so native-command stderr never throws.
$_savedEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'

$b = & git -C $ProjectRoot rev-parse --abbrev-ref HEAD 2>$null
if ($LASTEXITCODE -eq 0 -and $b) { $branch = ($b | Out-String).Trim() }

$c = & git -C $ProjectRoot rev-parse --short HEAD 2>$null
if ($LASTEXITCODE -eq 0 -and $c) { $commit = ($c | Out-String).Trim() }
if ($FinalizationId) {
    $commit = $finalizationContext.commit
    $MissionStatus = $finalizationContext.mission_status
}

$d = & git -C $ProjectRoot status --porcelain 2>$null
if ($LASTEXITCODE -eq 0) { $workingTree = if ($d) { "dirty" } else { "clean" } }

$r = & git -C $ProjectRoot remote get-url origin 2>$null
if ($LASTEXITCODE -eq 0 -and $r) { $repoId = ($r | Out-String).Trim() }

$ErrorActionPreference = $_savedEap

# ---------------------------------------------------------------------------
# Auto-detect phase and wave from process-state.yaml
# ---------------------------------------------------------------------------
$detectedPhase = if ([string]::IsNullOrEmpty($CurrentPhase)) { "unknown" } else { $CurrentPhase }
$detectedWave  = $Wave

$processStatePath = Join-Path $ProjectRoot "planning\lifecycle\process-state.yaml"
if ((([string]::IsNullOrEmpty($CurrentPhase)) -or ([string]::IsNullOrEmpty($Wave))) -and
    (Test-Path -LiteralPath $processStatePath)) {
    $psContent = Get-Content -LiteralPath $processStatePath -Raw -Encoding UTF8
    if ([string]::IsNullOrEmpty($Wave)) {
        $schemaParent = Split-Path $PSScriptRoot -Parent
        $waveSchemaPath = Join-Path $schemaParent 'schemas\task.schema.json'
        if (-not (Test-Path -LiteralPath $waveSchemaPath -PathType Leaf)) {
            $waveSchemaPath = Join-Path $schemaParent '.mxagile\schemas\task.schema.json'
        }
        $waveSchema = Get-Content -LiteralPath $waveSchemaPath -Raw -Encoding UTF8 | ConvertFrom-Json
        $wavePattern = $waveSchema.properties.wave_id.pattern.TrimStart('^').TrimEnd('$')
        if ($psContent -cmatch "(?m)^($wavePattern):") { $detectedWave = $Matches[1] }
    }
    $wk = if ([string]::IsNullOrEmpty($detectedWave)) { '' } else { $detectedWave }
    if ([string]::IsNullOrEmpty($CurrentPhase) -and
        $psContent -match "(?m)^\s+phase:\s+(discovery|refinement|ready|implementing|verifying|done)") {
        $detectedPhase = $Matches[1]
    }
}

# ---------------------------------------------------------------------------
# Preserve existing evidence from prior checkpoint
# ---------------------------------------------------------------------------
$existingVerified   = $VerifiedClaimsYaml
$existingFailed     = $FailedClaimsYaml
$existingUnverified = $UnverifiedClaimsYaml
$existingDecisions  = $DecisionsYaml
$existingArtifacts  = $ArtifactsYaml

if ($PreserveEvidence) {
    $existingPaths = @(
        (Join-Path $ProjectRoot ".concord\context-epoch.yaml"),
        (Join-Path $ProjectRoot "planning\lifecycle\context-epoch.yaml")
    )
    foreach ($ep in $existingPaths) {
        if (Test-Path -LiteralPath $ep) {
            $ec = Get-Content -LiteralPath $ep -Raw -Encoding UTF8
            if ([string]::IsNullOrEmpty($existingVerified))   { $existingVerified   = Extract-YamlBlock $ec 'verified' }
            if ([string]::IsNullOrEmpty($existingFailed))     { $existingFailed     = Extract-YamlBlock $ec 'failed' }
            if ([string]::IsNullOrEmpty($existingUnverified)) { $existingUnverified = Extract-YamlBlock $ec 'unverified' }
            if ([string]::IsNullOrEmpty($existingDecisions))  { $existingDecisions  = Extract-YamlBlock $ec 'decisions' }
            if ([string]::IsNullOrEmpty($existingArtifacts))  { $existingArtifacts  = Extract-YamlBlock $ec 'artifacts' }
            break
        }
    }
}
if ($ExpectedHead) { $RolloverReason = "expected_head_transition" }
if ($ExpectedHead -and -not [string]::IsNullOrWhiteSpace($existingVerified)) {
    $existingUnverified = @($existingUnverified, $existingVerified | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }) -join "`n"
    $existingVerified = ""
}
if (-not [string]::IsNullOrWhiteSpace($AdditionalArtifactsYaml)) {
    $existingArtifacts = @($existingArtifacts, $AdditionalArtifactsYaml | Where-Object { -not [string]::IsNullOrWhiteSpace($_) }) -join "`n"
}

# ---------------------------------------------------------------------------
# Read config feature controls
# ---------------------------------------------------------------------------
$featureEnabled          = $false
$checkpointResumeEnabled = $false
$manualRolloverEnabled   = $false
$pressureRecsEnabled     = $false
$autoRolloverEnabled     = $false

$configPath = Join-Path $ProjectRoot ".mxagile\config.yaml"
if (Test-Path -LiteralPath $configPath) {
    $cfgRaw = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8
    if ($cfgRaw -match '(?m)^\s*enabled:\s*true')              { $featureEnabled          = $true }
    if ($cfgRaw -match '(?m)^\s*checkpoint_resume:\s*true')    { $checkpointResumeEnabled = $true }
    if ($cfgRaw -match '(?m)^\s*manual_rollover:\s*true')      { $manualRolloverEnabled   = $true }
    if ($cfgRaw -match '(?m)^\s*pressure_recommendations:\s*true') { $pressureRecsEnabled = $true }
    if ($cfgRaw -match '(?m)^\s*auto_rollover:\s*true')        { $autoRolloverEnabled     = $true }
}

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
if ([string]::IsNullOrEmpty($MissionId)) {
    $MissionId = "MISSION-$(Get-Date -Format 'yyyy-MM-dd')"
}
$now     = [DateTimeOffset]::UtcNow.ToString('o', [Globalization.CultureInfo]::InvariantCulture)
$today   = Get-Date -Format 'yyyy-MM-dd'

# YAML field helpers
$missionIdQ      = Format-YamlStr $MissionId
$missionObjQ     = Format-YamlStr $MissionObjective
$repoIdQ         = Format-YamlStr $repoId
$branchQ         = Format-YamlStr $branch
$commitQ         = Format-YamlStr $commit
$nextActionQ     = Format-YamlStr $NextAction
$hotSummaryQ     = Format-YamlStr $HotContextSummary
$checklistItemQ  = Format-YamlStr $NextChecklistItem
$safeStr         = if ($NextActionSafe) { 'true' } else { 'false' }
$featureEnabledStr     = if ($featureEnabled)          { 'true' } else { 'false' }
$cpResumeStr           = if ($checkpointResumeEnabled) { 'true' } else { 'false' }
$manualRolloverStr     = if ($manualRolloverEnabled)   { 'true' } else { 'false' }
$pressureRecsStr       = if ($pressureRecsEnabled)     { 'true' } else { 'false' }
$autoRolloverStr       = if ($autoRolloverEnabled)     { 'true' } else { 'false' }

# Format evidence blocks (empty list vs. populated list)
function Format-ClaimsBlock {
    param([string]$yaml, [string]$key)
    if ([string]::IsNullOrEmpty($yaml)) {
        return "${key}: []"
    }
    # yaml is a pre-formatted block of list items
    return "${key}:`n$yaml"
}

$verifiedBlock   = Format-ClaimsBlock $existingVerified   'verified'
$failedBlock     = Format-ClaimsBlock $existingFailed     'failed'
$unverifiedBlock = Format-ClaimsBlock $existingUnverified 'unverified'
$decisionsBlock  = Format-ClaimsBlock $existingDecisions  'decisions'
$artifactsBlock  = Format-ClaimsBlock $existingArtifacts  'artifacts'

$waveStr = if ([string]::IsNullOrEmpty($detectedWave)) { '' } else { "`n  wave: $detectedWave" }
$checklistStr = ''
if (-not [string]::IsNullOrEmpty($NextChecklistItem)) {
    $checklistStr = "`n  checklist_item: $checklistItemQ"
}

# ---------------------------------------------------------------------------
# Build YAML content
# ---------------------------------------------------------------------------
$yaml = @"
schema_version: "1.0"

mission:
  id: $missionIdQ
  objective: $missionObjQ
  status: $MissionStatus
  started: "$today"$waveStr

scope:
  project: $(Format-YamlStr $ProjectRoot)

lifecycle:
  current_phase: $detectedPhase
  active_context_epoch: $EpochId
  interrupted: false

repository:
  repository_identity: $repoIdQ
  branch: $branchQ
  commit: $commitQ
  working_tree_state: $workingTree
  checkpoint_time: "$now"

$verifiedBlock

$failedBlock

$unverifiedBlock

$decisionsBlock

open_gates: []

user_overrides: []

$artifactsBlock

next_action:
  description: $nextActionQ
  safe_to_run: $safeStr
  prerequisites: []$checklistStr

context:
  epoch_id: $EpochId
  rollover_reason: $RolloverReason
  pressure_state: UNKNOWN
  context_token_source: unknown
  hot_context_summary: $hotSummaryQ
  epoch_started: "$now"
  feature_controls_at_checkpoint:
    enabled: $featureEnabledStr
    checkpoint_resume: $cpResumeStr
    manual_rollover: $manualRolloverStr
    pressure_recommendations: $pressureRecsStr
    auto_rollover: $autoRolloverStr
"@

# ---------------------------------------------------------------------------
# Write atomically: temp file -> validate -> rename
# ---------------------------------------------------------------------------
$concordDir = Join-Path $ProjectRoot ".concord"
if (-not (Test-Path -LiteralPath $concordDir -PathType Container)) {
    New-Item -ItemType Directory -Path $concordDir -Force | Out-Null
}

$targetPath = Join-Path $concordDir "context-epoch.yaml"
$tmpPath    = Join-Path $concordDir ("context-epoch." + [Guid]::NewGuid().ToString('N') + ".tmp")
function Assert-ExpectedCheckpoint {
    $transitionPath = Join-Path $ProjectRoot '.mxagile\state\runs\head-transition.json'
    if (Test-Path -LiteralPath $transitionPath) {
        $transition = Get-Content -LiteralPath $transitionPath -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($transition.state -notin @('COMPLETED', 'ABORTED')) {
            if (-not $ExpectedHead -or $transition.state -ne 'RESYNC_REQUIRED' -or $transition.transition_id -ne $EpochId -or
                $transition.post_identity.head -ne $ExpectedHead -or $transition.epoch_sha256 -ne $ExpectedCheckpointSha256) {
                throw 'HEAD_TRANSITION_INCOMPLETE'
            }
        }
    }
    if ($FinalizationId) {
        & python -B $finalizationTool --project-root $ProjectRoot checkpoint-preflight --id $FinalizationId --expected-head $ExpectedHead --before-hash $ExpectedCheckpointSha256 --phase $CurrentPhase | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'CF_CHECKPOINT_PREFLIGHT_FAILED' }
    }
    if ($ExpectedHead) {
        $observedHead = (& git -C $ProjectRoot rev-parse HEAD | Out-String).Trim()
        if ($LASTEXITCODE -ne 0 -or $observedHead -ne $ExpectedHead) { throw 'HEAD_TRANSITION_POST_STATE_CHANGED' }
        & git -C $ProjectRoot ls-files -u | ForEach-Object { throw 'GIT_OPERATION_IN_PROGRESS' }
        foreach ($marker in @('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply', 'sequencer')) {
            $markerPath = (& git -C $ProjectRoot rev-parse --git-path $marker | Out-String).Trim()
            if (-not [System.IO.Path]::IsPathRooted($markerPath)) { $markerPath = Join-Path $ProjectRoot $markerPath }
            if (Test-Path -LiteralPath $markerPath) { throw 'GIT_OPERATION_IN_PROGRESS' }
        }
    }
    if ($ExpectedCheckpointSha256 -and ((Get-FileHash -LiteralPath $targetPath -Algorithm SHA256).Hash -ne $ExpectedCheckpointSha256)) {
        throw 'HEAD_TRANSITION_EPOCH_CHANGED'
    }
}
Assert-ExpectedCheckpoint
$resyncRunId = "RUN-$([Guid]::NewGuid().ToString('N').Substring(0, 12))"
function Write-ResyncEvent {
    param([string]$EventType)
    $writer = Join-Path $ProjectRoot '.mxagile/tools/control-plane/run_events.py'
    if (-not (Test-Path -LiteralPath $writer)) { $writer = Join-Path $PSScriptRoot 'run_events.py' }
    $python = Get-Command python -ErrorAction SilentlyContinue
    $git = Get-Command git -ErrorAction SilentlyContinue
    if (-not $python -or -not $git -or -not (Test-Path -LiteralPath $writer)) { return 'UNAVAILABLE' }
    & $git.Source -C $ProjectRoot check-ignore --quiet -- '.mxagile/state/runs/events-PROJECT_HISTORY-2099-12.jsonl' 2>$null
    if ($LASTEXITCODE -ne 0) { return 'STORE_NOT_IGNORED' }
    $requestPath = Join-Path $concordDir ([Guid]::NewGuid().ToString('N') + '.audit-request.tmp')
    try {
        $request = @{ event_type = $EventType; run_id = $resyncRunId; mission_id = $MissionId; wave_id = $(if ($detectedWave) { $detectedWave } else { $null });
            actor = 'lifecycle_resync'; host = 'mxagile'; payload = @{ epoch_id = $EpochId; rollover_reason = $RolloverReason; current_phase = $detectedPhase } }
        [System.IO.File]::WriteAllText($requestPath, ($request | ConvertTo-Json -Depth 8 -Compress), [System.Text.UTF8Encoding]::new($false))
        & $python.Source -B $writer --project-root $ProjectRoot append --request $requestPath | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Audit append failed' }
        return 'RECORDED'
    } catch {
        Write-Warning "Lifecycle event audit unavailable: $EventType"
        return 'UNAVAILABLE'
    } finally {
        if (Test-Path -LiteralPath $requestPath) { Remove-Item -LiteralPath $requestPath -Force }
    }
}
$auditStarted = Write-ResyncEvent 'lifecycle_resync_started'

$utf8NoBom = [System.Text.UTF8Encoding]::new($false)
[System.IO.File]::WriteAllText($tmpPath, $yaml, $utf8NoBom)

# Validate required fields exist in tmp before committing
$written = Get-Content -LiteralPath $tmpPath -Raw -Encoding UTF8
$requiredFields = @('schema_version', 'mission:', 'scope:', 'lifecycle:', 'repository:', 'context:')
foreach ($field in $requiredFields) {
    if ($written -notmatch [regex]::Escape($field)) {
        Remove-Item -LiteralPath $tmpPath -Force
        throw "Checkpoint validation failed: required field '$field' not found in output. Tmp file removed."
    }
}

. $atomicReplaceHelper
$publishLock = $null
try {
    $publishLock = Enter-MxAgileEpochPublishLock $ProjectRoot
    Assert-ExpectedCheckpoint
    $attemptDirectory = Join-Path $ProjectRoot '.concord/atomic-replace-attempts'
    [IO.Directory]::CreateDirectory($attemptDirectory) | Out-Null
    $attemptId = [Guid]::NewGuid().ToString('N')
    $replaceWitness = {
        Assert-ExpectedCheckpoint
        Get-MxAgileLifecycleReplaceWitness -Root $ProjectRoot -Identity "$EpochId/$FinalizationId/$CurrentPhase/$ExpectedHead"
    }
    if (($EpochId -match '^HEADTX-[a-f0-9]{32}$' -or $FinalizationId) -and $ExpectedHead -and $ExpectedCheckpointSha256) {
        if ($FinalizationId) {
            $gitDirectory = (& git -C $ProjectRoot rev-parse --absolute-git-dir | Out-String).Trim()
            if ($LASTEXITCODE -ne 0) { throw 'CF_GIT_DIRECTORY_UNAVAILABLE' }
            $receiptPath = Join-Path $gitDirectory "mxagile-commit-finalization\$FinalizationId\checkpoint-$CurrentPhase.json"
        } else {
            $receiptPath = Join-Path $ProjectRoot '.mxagile\state\runs\head-transition-checkpoint.json'
        }
        $receiptTmp = $receiptPath + '.' + [Guid]::NewGuid().ToString('N') + '.tmp'
        $receipt = @{ transition_id = $EpochId; head = $(if ($FinalizationId) { $finalizationContext.commit } else { $ExpectedHead }); before_sha256 = $ExpectedCheckpointSha256;
            after_sha256 = (Get-FileHash -LiteralPath $tmpPath -Algorithm SHA256).Hash.ToLowerInvariant() }
        try {
            [System.IO.File]::WriteAllText($receiptTmp, ($receipt | ConvertTo-Json -Compress), $utf8NoBom)
            if (Test-Path -LiteralPath $receiptPath) {
                Invoke-MxAgileAtomicReplace -Source $receiptTmp -Target $receiptPath -Witness $replaceWitness -EvidencePath (Join-Path $attemptDirectory "$attemptId-receipt.jsonl")
            }
            else { [System.IO.File]::Move($receiptTmp, $receiptPath) }
        } finally {
            if (Test-Path -LiteralPath $receiptTmp) { Remove-Item -LiteralPath $receiptTmp -Force }
        }
    }
    if (Test-Path -LiteralPath $targetPath) {
        Invoke-MxAgileAtomicReplace -Source $tmpPath -Target $targetPath -Witness $replaceWitness -EvidencePath (Join-Path $attemptDirectory "$attemptId-epoch.jsonl")
    } else {
        [System.IO.File]::Move($tmpPath, $targetPath)
    }
} finally {
    if ($publishLock) { $publishLock.Dispose() }
    if (Test-Path -LiteralPath $tmpPath) { Remove-Item -LiteralPath $tmpPath -Force }
}

Write-Host "Checkpoint written: $targetPath" -ForegroundColor Green
$auditCompleted = Write-ResyncEvent 'lifecycle_resync_completed'
# Keep native CLI audit reporting off the success stream used by PowerShell wrappers.
Write-Host (@{ checkpoint_state = 'WRITTEN'; audit = @{ started = $auditStarted; completed = $auditCompleted } } | ConvertTo-Json -Compress)

# ---------------------------------------------------------------------------
# Optional: handoff copy to planning/lifecycle/
# ---------------------------------------------------------------------------
if ($WriteHandoffCopy) {
    $handoffDir = Join-Path $ProjectRoot "planning\lifecycle"
    if (-not (Test-Path -LiteralPath $handoffDir -PathType Container)) {
        New-Item -ItemType Directory -Path $handoffDir -Force | Out-Null
    }
    $handoffPath = Join-Path $handoffDir "context-epoch.yaml"
    [System.IO.File]::WriteAllText($handoffPath, $yaml, $utf8NoBom)
    Write-Host "Handoff copy written: $handoffPath" -ForegroundColor Cyan
}
