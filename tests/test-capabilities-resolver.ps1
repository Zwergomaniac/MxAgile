<#
.SYNOPSIS
    Capability Resolver — Operational Tests

.DESCRIPTION
    Tests the Get-MxAgileCapabilities.ps1 resolver against temporary project
    roots with controlled configurations.

    Layer 0 (Static):
      A. Script syntax valid (no parse errors)
      B. Script exports expected parameters

    Layer 1 (Operational — uses temp git repos):
      C. No .mxagile dir produces error
      D. JSON output has framework_version field
      E. JSON output has capabilities array
      F. JSON output has upgrade_awareness field
      G. Capability with disabled config key reports enabled=false
      H. Capability with enabled config key reports enabled=true
      I. Capability with missing dependency reports unavailable=true
      J. Capability not unavailable AND enabled does NOT report active=true
      K. Capability available AND enabled reports active=true (no ext deps)
      L. -Capability filter returns only that capability
      M. Unknown -Capability id exits with error
      N. -CheckUpgrades with no discovery state file returns last_seen=null
      O. -UpdateDiscoveryState writes .concord/capability-discovery.yaml
      P. -CheckUpgrades after -UpdateDiscoveryState returns correct last_seen

    Tests use GUID temp directories. No network. No mxcli. No shared state.
#>

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$TestsDir  = $PSScriptRoot
$ScriptDir = Split-Path -Parent $TestsDir
$Resolver  = Join-Path (Join-Path $ScriptDir 'scripts') 'Get-MxAgileCapabilities.ps1'

$PassCount   = 0
$FailCount   = 0
$FailDetails = @()

function Assert-True {
    param([string]$TestName, [bool]$Condition, [string]$Message = '')
    if ($Condition) {
        Write-Host "  PASS: $TestName" -ForegroundColor Green
        $script:PassCount++
    } else {
        Write-Host "  FAIL: $TestName -- $Message" -ForegroundColor Red
        $script:FailCount++
        $script:FailDetails += "  FAIL: $TestName -- $Message"
    }
}

function Get-ConfigOverride {
    param([hashtable]$Map, [string]$Key, [string]$Default = 'false')
    if ($Map.ContainsKey($Key) -and $null -ne $Map[$Key]) { return $Map[$Key] } else { return $Default }
}

function New-TempProjectRoot {
    param(
        [string]$Version = '1.5',
        [hashtable]$ConfigOverrides = @{}
    )
    $tempRoot = Join-Path $env:TEMP "mxagile-cap-test-$(New-Guid)"
    New-Item -ItemType Directory -Path $tempRoot | Out-Null

    $mxDir = Join-Path $tempRoot '.mxagile'
    New-Item -ItemType Directory -Path $mxDir | Out-Null

    # Minimal version.yaml
    $versionLines = @(
        "version: `"$Version`""
        'min_compatible: "1.0"'
        'updated: "2026-10-13"'
    )
    $versionLines | Set-Content -Path (Join-Path $mxDir 'version.yaml') -Encoding UTF8

    # Copy real capabilities.yaml
    $realCaps = Join-Path (Join-Path $ScriptDir '.mxagile') 'capabilities.yaml'
    if (Test-Path $realCaps) {
        Copy-Item $realCaps (Join-Path $mxDir 'capabilities.yaml')
    }

    # Build minimal config.yaml
    $configLines = @('# Test config')
    $configLines += 'context_lifecycle:'
    $configLines += "  enabled: $(Get-ConfigOverride $ConfigOverrides 'context_lifecycle.enabled')"
    $configLines += "  checkpoint_resume: $(Get-ConfigOverride $ConfigOverrides 'context_lifecycle.checkpoint_resume')"
    $configLines += "  manual_rollover: $(Get-ConfigOverride $ConfigOverrides 'context_lifecycle.manual_rollover')"
    $configLines += "  pressure_recommendations: $(Get-ConfigOverride $ConfigOverrides 'context_lifecycle.pressure_recommendations')"
    $configLines += "  auto_rollover: $(Get-ConfigOverride $ConfigOverrides 'context_lifecycle.auto_rollover')"
    $configLines += 'context_optimization:'
    $configLines += "  enabled: $(Get-ConfigOverride $ConfigOverrides 'context_optimization.enabled')"
    $configLines += '  rtk:'
    $configLines += "    enabled: $(Get-ConfigOverride $ConfigOverrides 'context_optimization.rtk.enabled')"
    $configLines += '  context_mode:'
    $configLines += "    enabled: $(Get-ConfigOverride $ConfigOverrides 'context_optimization.context_mode.enabled')"
    $configLines += 'graphify:'
    $configLines += "  enabled: $(Get-ConfigOverride $ConfigOverrides 'graphify.enabled')"
    $configLines | Set-Content -Path (Join-Path $mxDir 'config.yaml') -Encoding UTF8

    return $tempRoot
}

function Remove-TempProjectRoot {
    param([string]$Path)
    if ($Path -and (Test-Path $Path)) {
        Remove-Item -Recurse -Force $Path -ErrorAction SilentlyContinue
    }
}

function Invoke-WithOptionalToolsHidden {
    param([scriptblock]$Action)

    $originalPath = $env:PATH
    $emptyPath = Join-Path $env:TEMP "mxagile-empty-tool-path-$(New-Guid)"
    New-Item -ItemType Directory -Path $emptyPath -Force | Out-Null
    try {
        $env:PATH = $emptyPath
        $visible = @('rtk', 'context-mode' | Where-Object { Get-Command $_ -ErrorAction SilentlyContinue })
        if ($visible.Count -gt 0) { throw "Could not isolate optional tools from PATH: $($visible -join ', ')" }
        & $Action
    } finally {
        $env:PATH = $originalPath
        Remove-Item -LiteralPath $emptyPath -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# ---------------------------------------------------------------------------
Write-Host ""
Write-Host "=== Capability Resolver Tests ===" -ForegroundColor Cyan

# A. Script syntax valid
Assert-True 'A. Resolver script exists' (Test-Path $Resolver) "Not found: $Resolver"
if (Test-Path $Resolver) {
    $syntaxErrors = $null
    $null = [System.Management.Automation.Language.Parser]::ParseFile($Resolver, [ref]$null, [ref]$syntaxErrors)
    Assert-True 'A. No syntax errors' ($syntaxErrors.Count -eq 0) "Parse errors: $($syntaxErrors -join '; ')"
}

# B. Script has expected parameters
if (Test-Path $Resolver) {
    $resolverText = Get-Content $Resolver -Raw
    Assert-True 'B. Has -Format parameter' ($resolverText -match 'param.*Format' -or $resolverText -match '\[string\]\$Format') 'Missing -Format'
    Assert-True 'B. Has -Capability parameter' ($resolverText -match '\[string\]\$Capability') 'Missing -Capability'
    Assert-True 'B. Has -ProjectRoot parameter' ($resolverText -match '\[string\]\$ProjectRoot') 'Missing -ProjectRoot'
    Assert-True 'B. Has -CheckUpgrades switch' ($resolverText -match '\[switch\]\$CheckUpgrades') 'Missing -CheckUpgrades'
    Assert-True 'B. Has -UpdateDiscoveryState switch' ($resolverText -match '\[switch\]\$UpdateDiscoveryState') 'Missing -UpdateDiscoveryState'
}

# C. No .mxagile dir → error
$tmpNoMxagile = Join-Path $env:TEMP "mxagile-cap-test-no-dir-$(New-Guid)"
New-Item -ItemType Directory -Path $tmpNoMxagile | Out-Null
try {
    $exitCode = 0
    try {
        & $Resolver -Format json -ProjectRoot $tmpNoMxagile 2>&1 | Out-Null
        $exitCode = $LASTEXITCODE
    } catch {
        $exitCode = 1
    }
    Assert-True 'C. Missing .mxagile dir produces non-zero exit' ($exitCode -ne 0) "Expected non-zero exit, got $exitCode"
} finally {
    Remove-TempProjectRoot -Path $tmpNoMxagile
}

# D-F. JSON output structure
$tmpBasic = New-TempProjectRoot
try {
    $jsonOutput = & $Resolver -Format json -ProjectRoot $tmpBasic 2>&1
    $exitCode = $LASTEXITCODE
    Assert-True 'D. JSON output succeeds' ($exitCode -eq 0) "Exit code: $exitCode; output: $($jsonOutput | Select-Object -First 3 | Out-String)"

    if ($exitCode -eq 0) {
        $json = $jsonOutput | ConvertFrom-Json -ErrorAction SilentlyContinue
        Assert-True 'D. JSON has framework_version' ($null -ne $json.framework_version) 'framework_version missing'
        Assert-True 'E. JSON has capabilities array' ($null -ne $json.capabilities) 'capabilities missing'
        Assert-True 'E. capabilities array non-empty' ($json.capabilities.Count -gt 0) "capabilities count: $($json.capabilities.Count)"
        Assert-True 'F. JSON has upgrade_awareness' ($null -ne $json.upgrade_awareness) 'upgrade_awareness missing'
        Assert-True 'F. upgrade_awareness has last_seen_version' ($json.upgrade_awareness.PSObject.Properties.Name -contains 'last_seen_version') 'last_seen_version missing'
    }
} finally {
    Remove-TempProjectRoot -Path $tmpBasic
}

# G. Disabled config → enabled=false
$tmpDisabled = New-TempProjectRoot -ConfigOverrides @{ 'context_lifecycle.enabled' = 'false' }
try {
    $jsonOutput = & $Resolver -Format json -ProjectRoot $tmpDisabled 2>&1
    if ($LASTEXITCODE -eq 0) {
        $json = $jsonOutput | ConvertFrom-Json
        $clCap = $json.capabilities | Where-Object { $_.id -eq 'context_lifecycle' }
        Assert-True 'G. Disabled capability reports enabled=false' ($clCap -and $clCap.state.enabled -eq $false) "enabled was: $($clCap.state.enabled)"
    }
} finally {
    Remove-TempProjectRoot -Path $tmpDisabled
}

# H. Enabled config → enabled=true (context_lifecycle, no ext deps)
$tmpEnabled = New-TempProjectRoot -ConfigOverrides @{ 'context_lifecycle.enabled' = 'true' }
try {
    $jsonOutput = & $Resolver -Format json -ProjectRoot $tmpEnabled 2>&1
    if ($LASTEXITCODE -eq 0) {
        $json = $jsonOutput | ConvertFrom-Json
        $clCap = $json.capabilities | Where-Object { $_.id -eq 'context_lifecycle' }
        Assert-True 'H. Enabled capability reports enabled=true' ($clCap -and $clCap.state.enabled -eq $true) "enabled was: $($clCap.state.enabled)"
    }
} finally {
    Remove-TempProjectRoot -Path $tmpEnabled
}

# I. RTK capability reports unavailable when rtk is absent from an isolated PATH
$tmpRtkEnabled = New-TempProjectRoot -ConfigOverrides @{
    'context_optimization.enabled' = 'true'
    'context_optimization.rtk.enabled' = 'true'
}
try {
    Invoke-WithOptionalToolsHidden {
        Assert-True 'I0. RTK is absent from isolated PATH' ($null -eq (Get-Command rtk -ErrorAction SilentlyContinue)) 'RTK remained visible'
        $jsonOutput = & $Resolver -Format json -ProjectRoot $tmpRtkEnabled 2>&1
        if ($LASTEXITCODE -eq 0) {
            $json = $jsonOutput | ConvertFrom-Json
            $rtkCap = $json.capabilities | Where-Object { $_.id -eq 'rtk_optimization' }
            Assert-True 'I. RTK unavailable when not in PATH' ($rtkCap -and $rtkCap.state.unavailable -eq $true) "unavailable was: $($rtkCap.state.unavailable)"
            Assert-True 'I. RTK not active when unavailable' ($rtkCap -and $rtkCap.state.active -eq $false) "active was: $($rtkCap.state.active)"
        }
    }
} finally {
    Remove-TempProjectRoot -Path $tmpRtkEnabled
}

# J. Enabled+unavailable does NOT report active=true
$tmpJ = New-TempProjectRoot -ConfigOverrides @{
    'context_optimization.enabled' = 'true'
    'context_optimization.context_mode.enabled' = 'true'
}
try {
    Invoke-WithOptionalToolsHidden {
        Assert-True 'J0. Context Mode is absent from isolated PATH' ($null -eq (Get-Command 'context-mode' -ErrorAction SilentlyContinue)) 'Context Mode remained visible'
        $jsonOutput = & $Resolver -Format json -ProjectRoot $tmpJ 2>&1
        if ($LASTEXITCODE -eq 0) {
            $json = $jsonOutput | ConvertFrom-Json
            $cmCap = $json.capabilities | Where-Object { $_.id -eq 'context_mode_integration' }
            Assert-True 'J. Enabled+unavailable NOT active' ($cmCap -and $cmCap.state.active -eq $false) "active was: $($cmCap.state.active)"
        }
    }
} finally {
    Remove-TempProjectRoot -Path $tmpJ
}

# K. context_lifecycle enabled reports active=true (no ext deps required)
$tmpK = New-TempProjectRoot -ConfigOverrides @{ 'context_lifecycle.enabled' = 'true' }
try {
    $jsonOutput = & $Resolver -Format json -ProjectRoot $tmpK 2>&1
    if ($LASTEXITCODE -eq 0) {
        $json = $jsonOutput | ConvertFrom-Json
        $clCap = $json.capabilities | Where-Object { $_.id -eq 'context_lifecycle' }
        Assert-True 'K. context_lifecycle active when enabled' ($clCap -and $clCap.state.active -eq $true) "active was: $($clCap.state.active)"
    }
} finally {
    Remove-TempProjectRoot -Path $tmpK
}

# L. -Capability filter
$tmpL = New-TempProjectRoot
try {
    $jsonOutput = & $Resolver -Format json -ProjectRoot $tmpL -Capability 'context_lifecycle' 2>&1
    if ($LASTEXITCODE -eq 0) {
        $json = $jsonOutput | ConvertFrom-Json
        Assert-True 'L. Filter returns only requested capability' ($json.capabilities.Count -eq 1) "Count was: $($json.capabilities.Count)"
        Assert-True 'L. Returned capability has correct id' ($json.capabilities[0].id -eq 'context_lifecycle') "id was: $($json.capabilities[0].id)"
    }
} finally {
    Remove-TempProjectRoot -Path $tmpL
}

# A single query must not evaluate an unrelated delegation policy.
$tmpScopedPolicy = New-TempProjectRoot -ConfigOverrides @{ 'context_lifecycle.enabled' = 'true' }
try {
    Add-Content -LiteralPath (Join-Path $tmpScopedPolicy '.mxagile/config.yaml') -Value @(
        'agent_delegation:', '  enabled: false', '  model_escalation: invalid_fixture_value'
    )
    try {
        $scoped = & $Resolver -Format json -ProjectRoot $tmpScopedPolicy -Capability 'context_lifecycle' | ConvertFrom-Json
        Assert-True 'L1. Unrelated invalid policy does not block a single query' `
            ($scoped.capabilities.Count -eq 1 -and $scoped.capabilities[0].state.active) 'Independent capability did not resolve'
    } catch {
        Assert-True 'L1. Unrelated invalid policy does not block a single query' $false $_.Exception.Message
    }
    foreach ($requested in @('subagent_spawn', '')) {
        $policyError = $false
        try { $null = & $Resolver -Format json -ProjectRoot $tmpScopedPolicy -Capability $requested }
        catch { $policyError = $_.Exception.Message -match 'Invalid agent_delegation.model_escalation' }
        Assert-True "L2. Invalid requested/full-inventory policy still errors [$requested]" $policyError 'Expected original policy error'
    }
} finally {
    Remove-TempProjectRoot -Path $tmpScopedPolicy
}

# Registered transitive prerequisites retain their existing enablement semantics.
foreach ($enabled in @('false', 'true')) {
    $tmpRequires = New-TempProjectRoot -ConfigOverrides @{
        'context_lifecycle.enabled' = $enabled
        'context_lifecycle.checkpoint_resume' = 'true'
        'context_lifecycle.manual_rollover' = 'true'
    }
    try {
        $scoped = & $Resolver -Format json -ProjectRoot $tmpRequires -Capability 'MANUAL_ROLLOVER' | ConvertFrom-Json
        $inventory = & $Resolver -Format json -ProjectRoot $tmpRequires | ConvertFrom-Json
        $fullTarget = $inventory.capabilities | Where-Object { $_.id -eq 'manual_rollover' }
        Assert-True "L3. Case-insensitive query retains one canonical output [$enabled]" `
            ($scoped.capabilities.Count -eq 1 -and $scoped.capabilities[0].id -ceq 'manual_rollover') 'Incorrect requested output'
        Assert-True "L3. Transitive prerequisite state matches inventory [$enabled]" `
            (($scoped.capabilities[0].state | ConvertTo-Json -Compress) -ceq ($fullTarget.state | ConvertTo-Json -Compress)) 'Prerequisite state changed'
        Assert-True "L3. Disabled transitive prerequisite cannot activate target [$enabled]" `
            ($scoped.capabilities[0].state.active -eq ($enabled -eq 'true')) 'Transitive prerequisite was skipped'
    } finally {
        Remove-TempProjectRoot -Path $tmpRequires
    }
}

$tmpProbe = New-TempProjectRoot
try {
    Invoke-WithOptionalToolsHidden {
        $probeLog = Join-Path $tmpProbe 'unrelated-probe.txt'
        function rtk { Add-Content -LiteralPath $probeLog -Value 'version'; 'rtk 999.0.0' }
        try {
            $scoped = & $Resolver -Format json -ProjectRoot $tmpProbe -Capability 'context_lifecycle' `
                -ResolveOperatingMode -CheckUpgrades -UpdateDiscoveryState | ConvertFrom-Json
            Assert-True 'L4. Single query does not execute unrelated dependency probe' (-not (Test-Path $probeLog)) 'Unrelated RTK probe ran'
            Assert-True 'L4. Combined optional outputs remain present' `
                ($scoped.capabilities.Count -eq 1 -and $scoped.operating_mode.mode -eq 'CLOSED-AUTONOM' -and
                 $null -ne $scoped.upgrade_awareness -and (Test-Path (Join-Path $tmpProbe '.concord/capability-discovery.yaml'))) 'Optional output/state contract changed'
            $inventory = & $Resolver -Format json -ProjectRoot $tmpProbe | ConvertFrom-Json
            $registryCount = @(Select-String -LiteralPath (Join-Path $tmpProbe '.mxagile/capabilities.yaml') -Pattern '^  - id:').Count
            Assert-True 'L4. Explicit inventory still resolves all entries and dependency probe' `
                ($inventory.capabilities.Count -eq $registryCount -and (Test-Path $probeLog)) 'Full inventory was narrowed'
            Remove-Item -LiteralPath $probeLog -Force
            $unknownError = $false
            try { $null = & $Resolver -Format json -ProjectRoot $tmpProbe -Capability 'nonexistent_capability_xyz' }
            catch { $unknownError = $_.Exception.Message -match 'Unknown capability:.*Known IDs:.*context_lifecycle' }
            Assert-True 'L4. Unknown ID errors before unrelated discovery with known IDs retained' `
                ($unknownError -and -not (Test-Path $probeLog)) 'Unknown query performed unrelated discovery or lost error details'
        } finally {
            Remove-Item Function:rtk -Force
        }
    }
} finally {
    Remove-TempProjectRoot -Path $tmpProbe
}

# Requested Context Mode still uses real cache-only health without execution evidence.
$tmpEmptyCache = New-TempProjectRoot -ConfigOverrides @{ 'context_optimization.context_mode.enabled' = 'true' }
$emptyCachePreviousHarness = $env:MXAGILE_HARNESS
try {
    $env:MXAGILE_HARNESS = 'claude_code'
    $fixtureHome = Join-Path $tmpEmptyCache 'isolated-home'
    $plugin = Join-Path $tmpEmptyCache 'plugin'
    $pluginRegistry = Join-Path $fixtureHome '.claude/plugins'
    New-Item -ItemType Directory -Path $plugin,$pluginRegistry -Force | Out-Null
    @{ name = 'context-mode'; version = '1.0.169' } | ConvertTo-Json |
        Set-Content -LiteralPath (Join-Path $plugin 'package.json') -Encoding UTF8
    @{ enabledPlugins = @{ 'context-mode@context-mode' = $true } } | ConvertTo-Json |
        Set-Content -LiteralPath (Join-Path $fixtureHome '.claude/settings.json') -Encoding UTF8
    @{ plugins = @{ 'context-mode@context-mode' = @(@{ scope = 'user'; installPath = $plugin; version = '1.0.169' }) } } |
        ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $pluginRegistry 'installed_plugins.json') -Encoding UTF8
    $beforeFiles = @(Get-ChildItem -LiteralPath $tmpEmptyCache -Recurse -File | ForEach-Object {
        "$($_.FullName):$((Get-FileHash -LiteralPath $_.FullName).Hash)"
    } | Sort-Object)
    $scoped = & $Resolver -Format json -ProjectRoot $tmpEmptyCache -Capability 'context_mode_integration' `
        -Harness claude_code -HomeDir $fixtureHome | ConvertFrom-Json
    $capability = $scoped.capabilities[0]
    $health = $capability.integration.dependency_health
    Assert-True 'L5. Requested health is produced by canonical cache-only assessment' `
        ($scoped.capabilities.Count -eq 1 -and $health.PSObject.Properties['check_execution'] -and
         $health.check_execution -eq 'EXECUTED' -and $health.installed_version -eq '1.0.169') 'Canonical producer was unavailable or bypassed'
    Assert-True 'L5. Empty cache is UNKNOWN, not up-to-date or a performed update check' `
        ($null -eq $health.latest_known_version -and $null -eq $health.update_available -and
         $health.update_check_status -eq 'UNKNOWN' -and $health.update_check_source -eq 'NONE' -and
         $health.update_check_decision -eq 'DUE' -and $health.summary -match 'update=UNKNOWN') 'Unknown release metadata was promoted'
    Assert-True 'L5. Missing health/execution proof cannot activate or authorize requested route' `
        (-not $capability.state.active -and -not $capability.integration.usable -and
         -not $health.route_allowed -and $null -eq $health.executable) 'Unobserved route was authorized'
    $deferredCheck = @($health.next_actions | Where-Object { $_.action -eq 'CHECK_RELEASE_METADATA' })
    Assert-True 'L5. Required metadata check remains deferred until recovery/freshness' `
        ($deferredCheck.Count -eq 1 -and $deferredCheck[0].after -eq 'RECOVERY_AND_FRESHNESS' -and $deferredCheck[0].required) 'Deferred check contract was lost'
    $afterFiles = @(Get-ChildItem -LiteralPath $tmpEmptyCache -Recurse -File | ForEach-Object {
        "$($_.FullName):$((Get-FileHash -LiteralPath $_.FullName).Hash)"
    } | Sort-Object)
    Assert-True 'L5. Cache-only request leaves fixture bytes unchanged and cache absent' `
        (($beforeFiles -join "`n") -ceq ($afterFiles -join "`n") -and
         -not (Test-Path (Join-Path $tmpEmptyCache '.mxagile/state/runs/dependency-update-cache.json'))) 'Read-only assessment wrote state'
} finally {
    $env:MXAGILE_HARNESS = $emptyCachePreviousHarness
    Remove-TempProjectRoot -Path $tmpEmptyCache
}

# M. Unknown capability id exits with error
$tmpM = New-TempProjectRoot
try {
    $exitCode = 0
    try {
        $null = & $Resolver -Format json -ProjectRoot $tmpM -Capability 'nonexistent_capability_xyz' 2>&1
        $exitCode = $LASTEXITCODE
    } catch { $exitCode = 1 }
    Assert-True 'M. Unknown capability id exits non-zero' ($exitCode -ne 0) "Expected non-zero exit"
} finally {
    Remove-TempProjectRoot -Path $tmpM
}

# N. CheckUpgrades with no discovery state → last_seen=null
$tmpN = New-TempProjectRoot
try {
    $jsonOutput = & $Resolver -Format json -ProjectRoot $tmpN -CheckUpgrades 2>&1
    if ($LASTEXITCODE -eq 0) {
        $json = $jsonOutput | ConvertFrom-Json
        Assert-True 'N. No discovery state - last_seen_version is null' ($null -eq $json.upgrade_awareness.last_seen_version) "Got: $($json.upgrade_awareness.last_seen_version)"
    }
} finally {
    Remove-TempProjectRoot -Path $tmpN
}

# O. UpdateDiscoveryState writes .concord/capability-discovery.yaml
$tmpO = New-TempProjectRoot
try {
    $null = & $Resolver -Format json -ProjectRoot $tmpO -UpdateDiscoveryState 2>&1
    $discoveryFile = Join-Path (Join-Path $tmpO '.concord') 'capability-discovery.yaml'
    Assert-True 'O. discovery state file created' (Test-Path $discoveryFile) "File not found: $discoveryFile"
    if (Test-Path $discoveryFile) {
        $discoveryText = Get-Content $discoveryFile -Raw
        Assert-True 'O. discovery state has last_seen_framework_version' ($discoveryText -match 'last_seen_framework_version') 'Missing field'
    }
} finally {
    Remove-TempProjectRoot -Path $tmpO
}

# P. CheckUpgrades after UpdateDiscoveryState returns correct last_seen
$tmpP = New-TempProjectRoot -Version '1.4'
try {
    # Write a discovery state with version 1.4
    $concordDir = Join-Path $tmpP '.concord'
    New-Item -ItemType Directory -Path $concordDir | Out-Null
    @'
last_seen_framework_version: "1.4"
updated: "2026-10-13T00:00:00Z"
'@ | Set-Content -Path (Join-Path $concordDir 'capability-discovery.yaml') -Encoding UTF8

    # Now resolver is at 1.4, last seen 1.4 -- no new capabilities
    $jsonOutput = & $Resolver -Format json -ProjectRoot $tmpP -CheckUpgrades 2>&1
    if ($LASTEXITCODE -eq 0) {
        $json = $jsonOutput | ConvertFrom-Json
        Assert-True 'P. last_seen_version read correctly' ($json.upgrade_awareness.last_seen_version -eq '1.4') "Got: $($json.upgrade_awareness.last_seen_version)"
    }
} finally {
    Remove-TempProjectRoot -Path $tmpP
}

# Q. Builder Kit install, harness availability, and live delegation are separate facts
$tmpBuilder = New-TempProjectRoot
$previousHarness = $env:MXAGILE_HARNESS
$previousClaude = $env:CLAUDECODE
$previousOpenCodeSession = $env:OPENCODE_SESSION_ID
$previousOpenCodeUrl = $env:OPENCODE_BASE_URL
try {
    $env:MXAGILE_HARNESS = 'vscode_copilot'
    $env:CLAUDECODE = ''
    $env:OPENCODE_SESSION_ID = ''
    $env:OPENCODE_BASE_URL = ''
    $emptyOutput = & $Resolver -Format json -ProjectRoot $tmpBuilder -Harness vscode_copilot -ResolveBuilderKit 2>&1
    $emptyResult = $emptyOutput | ConvertFrom-Json
    Assert-True 'Q1. absent Builder Kit manifest reports not installed' ($emptyResult.builder_kit.installed -eq $false) 'installed should be false'
    Assert-True 'Q1. absent harness agent reports unavailable' ($emptyResult.builder_kit.agent_available_for_harness -eq $false) 'agent should be unavailable'
    Assert-True 'Q1. delegation is unknown until current session agent inventory is observed' ($null -eq $emptyResult.builder_kit.agent_delegable) 'delegability was inferred'

    $agentPath = Join-Path $tmpBuilder '.github/agents/mendix-page-designer-html-mode.agent.md'
    New-Item -ItemType Directory -Path (Split-Path -Parent $agentPath) -Force | Out-Null
    @'
---
name: mendix-page-designer-html-mode
description: Fixture Builder Kit agent
---
'@ | Set-Content -Path $agentPath -Encoding UTF8
    $agentOnlyOutput = & $Resolver -Format json -ProjectRoot $tmpBuilder -Harness vscode_copilot -ResolveBuilderKit `
        -BuilderAgentObserved -BuilderAgentObservedName 'mendix-page-designer-html-mode' 2>&1
    $agentOnlyResult = $agentOnlyOutput | ConvertFrom-Json
    Assert-True 'Q2a. an agent file without Kit manifest is not delegable' `
        ($agentOnlyResult.builder_kit.agent_available_for_harness -eq $true -and $agentOnlyResult.builder_kit.agent_delegable -eq $false) 'missing manifest did not block delegation'
    $manifestDirectory = Join-Path $tmpBuilder '.mendix-page-designer-html-mode'
    New-Item -ItemType Directory -Path $manifestDirectory -Force | Out-Null
    @{
        kit = 'mendix-ui-builder-kit'
        agent = 'mendix-page-designer-html-mode'
        version = '9.8.7'
        tools = @('copilot')
        scope = 'project'
        files = @{ '.github/agents/mendix-page-designer-html-mode.agent.md' = 'fixture-hash' }
    } | ConvertTo-Json -Depth 5 | Set-Content -Path (Join-Path $manifestDirectory 'manifest.json') -Encoding UTF8
    $adapterDirectory = Join-Path $tmpBuilder '.mxagile/adapters/copilot'
    New-Item -ItemType Directory -Path $adapterDirectory -Force | Out-Null
    Copy-Item (Join-Path $ScriptDir '.mxagile/adapters/copilot/agent-delegation-vscode.yaml') `
        (Join-Path $adapterDirectory 'agent-delegation-vscode.yaml')

    $unobservedOutput = & $Resolver -Format json -ProjectRoot $tmpBuilder -Harness vscode_copilot -ResolveBuilderKit 2>&1
    $unobservedResult = $unobservedOutput | ConvertFrom-Json
    Assert-True 'Q2. valid manifest reports kit version' ($unobservedResult.builder_kit.installed -eq $true -and $unobservedResult.builder_kit.version -eq '9.8.7') 'kit version not resolved'
    Assert-True 'Q2. project agent is available for current harness' ($unobservedResult.builder_kit.agent_available_for_harness -eq $true -and $unobservedResult.builder_kit.agent_source -eq 'project') 'agent availability not resolved'
    Assert-True 'Q2. installed and available do not imply delegable' ($null -eq $unobservedResult.builder_kit.agent_delegable) 'delegability inferred without observation'

    $observedOutput = & $Resolver -Format json -ProjectRoot $tmpBuilder -Harness vscode_copilot -ResolveBuilderKit `
        -BuilderAgentObserved -BuilderAgentObservedName 'mendix-page-designer-html-mode' 2>&1
    $observedResult = $observedOutput | ConvertFrom-Json
    Assert-True 'Q3. observed exact agent cannot bypass unknown main-model authority' `
        ($observedResult.builder_kit.agent_delegable -eq $false -and $observedResult.builder_kit.delegation_reason -match 'MAIN_PROFILE_UNKNOWN') $observedResult.builder_kit.delegation_reason
    $authorizedOutput = & $Resolver -Format json -ProjectRoot $tmpBuilder -Harness vscode_copilot -ResolveBuilderKit `
        -BuilderAgentObserved -BuilderAgentObservedName 'mendix-page-designer-html-mode' `
        -MainProfile MID -ModelProfile MID -ExplicitUserModelRequest -RequestedChildModel 'fixture-model' `
        -UserModelAuthority 'user:builder-model' -AvailableChildModels @('fixture-model') 2>&1
    $authorizedResult = $authorizedOutput | ConvertFrom-Json
    Assert-True 'Q3b. explicit host-supported model authority enables the observed Builder agent and preserves evidence' `
        ($authorizedResult.builder_kit.agent_delegable -eq $true -and $authorizedResult.builder_kit.delegation_integration.requested_profile -eq 'MID' -and $authorizedResult.builder_kit.delegation_integration.escalation.escalation_authority -eq 'explicit_user_model') $authorizedResult.builder_kit.delegation_reason

    $env:MXAGILE_HARNESS = ''
    $unknownHarnessOutput = & $Resolver -Format json -ProjectRoot $tmpBuilder -Harness auto -ResolveBuilderKit `
        -BuilderAgentObserved -BuilderAgentObservedName 'mendix-page-designer-html-mode' 2>&1
    $unknownHarnessResult = $unknownHarnessOutput | ConvertFrom-Json
    Assert-True 'Q4. exact agent observation without attested harness remains unknown' `
        ($null -eq $unknownHarnessResult.builder_kit.agent_available_for_harness -and $null -eq $unknownHarnessResult.builder_kit.agent_delegable) 'unknown harness was coerced to true or false'
} finally {
    $env:MXAGILE_HARNESS = $previousHarness
    $env:CLAUDECODE = $previousClaude
    $env:OPENCODE_SESSION_ID = $previousOpenCodeSession
    $env:OPENCODE_BASE_URL = $previousOpenCodeUrl
    Remove-TempProjectRoot -Path $tmpBuilder
}

# ---------------------------------------------------------------------------
Write-Host ""
Write-Host "=== Results ===" -ForegroundColor Cyan
Write-Host "  PASS: $PassCount" -ForegroundColor Green
if ($FailCount -gt 0) {
    Write-Host "  FAIL: $FailCount" -ForegroundColor Red
    $FailDetails | ForEach-Object { Write-Host $_ -ForegroundColor Red }
    exit 1
} else {
    Write-Host "  All tests passed." -ForegroundColor Green
    exit 0
}
