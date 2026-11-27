<#
.SYNOPSIS
    Capability discovery routing + resolver distribution contract

.DESCRIPTION
    Static: startup uses a short cache-only Context Mode dependency exception;
    other optional capabilities stay lazy. Install/startup scripts never invoke the full resolver.
    E2E (GUID temp project, real install-core.ps1): fresh install and existing-project update
    distribute .mxagile/tools/Get-MxAgileCapabilities.ps1 and
    .mxagile/tools/check-studio-pro-status.ps1; the installed resolver is reachable,
    never executes context-mode, and repeated update is idempotent while project-owned
    files are preserved.

    No network is required by this test itself; install-core may skip network-dependent steps.
#>

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Scripts  = Join-Path $RepoRoot 'scripts'
$Installer = Join-Path $Scripts 'install-core.ps1'
$ResolverSrc = Join-Path $Scripts 'Get-MxAgileCapabilities.ps1'
$EpochReaderSrc = Join-Path $Scripts 'Read-MxAgileEpochCheckpoint.ps1'
$DelegationResultSaverSrc = Join-Path $Scripts 'Save-MxAgileDelegationResult.ps1'
$DelegationResultReaderSrc = Join-Path $Scripts 'Get-MxAgileDelegationResult.ps1'
$RoutingDecisionSaverSrc = Join-Path $Scripts 'Save-MxAgileRoutingDecision.ps1'
$MxcliResolverSrc = Join-Path $Scripts 'Resolve-MxAgileMxcli.ps1'
$StudioProDetectorSrc = Join-Path $Scripts 'check-studio-pro-status.ps1'
$ProjectStatusSrc = Join-Path $Scripts 'build_project_status.py'
$ProjectBoardServerSrc = Join-Path $Scripts 'serve_project_board.py'
$CapabilityPolicySrc = Join-Path $RepoRoot '.mxagile/policies/capability-discovery.md'

$PassCount = 0; $FailCount = 0; $FailDetails = @()
function Assert-True {
    param([string]$TestName, [bool]$Condition, [string]$Message = '')
    if ($Condition) { Write-Host "  PASS: $TestName" -ForegroundColor Green; $script:PassCount++ }
    else { Write-Host "  FAIL: $TestName -- $Message" -ForegroundColor Red; $script:FailCount++; $script:FailDetails += "  FAIL: $TestName -- $Message" }
}

$Temps = @()
function New-TempDir { $p = Join-Path $env:TEMP "mxagile-disc-$(New-Guid)"; New-Item -ItemType Directory -Path $p | Out-Null; $script:Temps += $p; return $p }

function Read-FixtureProvenance {
    param([string]$Root)
    $document = Get-Content (Join-Path $Root '.mxagile/state/core-provenance.json') -Raw | ConvertFrom-Json
    $result = @{}
    foreach ($property in $document.PSObject.Properties) { $result[$property.Name] = $property.Value }
    return $result
}

function Invoke-FixtureUpdate {
    param([string]$Root, [string]$Case, [switch]$CompletionOnly)
    if ($CompletionOnly) {
        $provenance = Read-FixtureProvenance $Root
        $script:CompletionOutput = @(Invoke-PostUpdateCompatibility -Root $Root -ToolsDir (Join-Path $Root '.mxagile/tools') -CoreProvenance $provenance 6>&1)
    } else {
        $script:CompletionOutput = @(& pwsh -NoProfile -Command "& '$Installer' -ProjectRoot '$Root' -IsUpdate `$true" 2>&1)
        Assert-True "$Case framework update succeeds" ($LASTEXITCODE -eq 0) "exit=$LASTEXITCODE"
    }
    $result = Get-Content (Join-Path $Root '.mxagile/state/last-update-result.json') -Raw | ConvertFrom-Json
    $provenance = Get-Content (Join-Path $Root '.mxagile/state/core-provenance.json') -Raw | ConvertFrom-Json
    Assert-True "$Case handoff belongs to this install" ($result.installed_at -eq $provenance.installed_at -and $result.framework.commit -eq $provenance.commit) 'stale handoff'
    Assert-True "$Case automatically executes read-only Doctor" ($result.doctor.executed -and $result.doctor.report.read_only) 'Doctor not executed'
    return $result
}

Write-Host ""
Write-Host "=== Capability Discovery Routing & Distribution Tests ===" -ForegroundColor Cyan

try {
# --- Static: routing rule ---------------------------------------------------
Write-Host "--- Routing rule ---" -ForegroundColor Yellow
$inject = Get-Content (Join-Path $Scripts 'apply-project-agent-instructions.ps1') -Raw
$m = [regex]::Match($inject, '(?s)\$MxAgileStartupBlock = @''\r?\n(.*?)\r?\n''@')
Assert-True 'startup block extractable' $m.Success 'block not found'
$block = $m.Groups[1].Value
$rule = [regex]::Match($block, '(?s)7\. \*\*Dependency health.*?(?=\r?\n8\.)').Value
Assert-True 'rule 7 present and routes to capability-discovery policy' ($rule -match 'capability-discovery\.md') 'rule/policy ref missing'
Assert-True 'other optional capabilities stay lazy, not startup' ($rule -match 'Optional tools on demand\.') $rule
Assert-True 'required tools need current discovery/execution, available update is non-blocking' (($rule -match 'needs current discovery/executable evidence') -and ($rule -match 'not a Delivery blocker')) $rule
Assert-True 'dependency startup exception is cache-only and external checks follow recovery' (($rule -match 'cache-only') -and ($rule -match 'After steps 0–1 MUST show summary \(UNKNOWN/STALE\); installed/required \+ check due:') -and ($rule -match '24h TTL')) $rule
Assert-True 'rule is short (<= 6 lines)' (($rule -split "`n").Count -le 6) "lines=$(($rule -split "`n").Count)"
Assert-True 'Context Mode explanation stays within narrow dependency exception' ($block.Replace($rule, '') -notmatch '(?i)context[- _]mode|ctx_') 'Context Mode leaked outside dependency rule'
Assert-True 'startup does not demand a full capability scan' ($block -notmatch '(?i)at startup.*Get-MxAgile|run capability discovery') 'full startup discovery instruction'
Assert-True 'update requests route to mandatory Doctor completion contract' (($block -match 'update-contract\.md') -and ($block -match 'without another question') -and ($block -match 'last-update-result\.json') -and ($block -match 'NOT_VERIFIED')) 'update completion routing missing'

# nothing in installer/startup scripts invokes the resolver
$invokers = Get-ChildItem $Scripts -Filter *.ps1 -File | Where-Object { $_.Name -ne 'Get-MxAgileCapabilities.ps1' } |
    Where-Object { (Get-Content $_.FullName -Raw) -match '(?m)^\s*(&|\.)\s*.*Get-MxAgileCapabilities' }
Assert-True 'no script invokes the resolver automatically' (@($invokers).Count -eq 0) (($invokers | ForEach-Object Name) -join ', ')

$policy = Get-Content (Join-Path $RepoRoot '.mxagile/policies/capability-discovery.md') -Raw
Assert-True 'policy names installed resolver path and lazy -Capability use' (($policy -match '\.mxagile/tools/Get-MxAgileCapabilities\.ps1') -and ($policy -match '-Capability <id>') -and ($policy -match 'Never run it at startup')) 'policy incomplete'
Assert-True 'policy maps large-raw-data tasks to context_mode_integration' ($policy -match 'Large raw data.*context_mode_integration') 'task mapping missing'
Assert-True 'policy gives compact answer template using integration.guidance' (($policy -match 'integration\.guidance') -and ($policy -match 'normal MxAgile fallback')) 'template missing'
$resolverOrder = $policy.IndexOf('Get-MxAgileCapabilities.ps1')
$concordOrder = $policy.IndexOf('concord_discover')
Assert-True 'G1. MxAgile resolver precedes Concord discovery guidance' (($resolverOrder -ge 0) -and ($concordOrder -gt $resolverOrder)) 'resolver ordering missing'
Assert-True 'G1/G2. Concord discovery is not treated as Context Mode capability evidence' (($policy -match 'must not replace or precede') -and ($policy -match 'Concord discovery')) 'Concord substitution warning missing'
Assert-True 'Mendix host capabilities are not treated as operation support' (($policy -match 'not support for a particular model operation') -and ($policy -match 'current session')) 'operation-level discovery missing'
Assert-True 'Mendix operation taxonomy distinguishes page, flow, navigation, security, model, JS, HTML and validation/sync' (($policy -match '(?s)page\.read.*page\.write') -and ($policy -match '(?s)microflow\.read.*microflow\.write') -and ($policy -match '(?s)nanoflow\.read.*nanoflow\.write') -and ($policy -match '(?s)navigation\.mutate.*security\.mutate.*domain_model\.mutate') -and ($policy -match '(?s)javascript_action\.mutate.*html_first_asset\.write.*runtime\.validate.*model\.validate.*model\.sync')) 'operation taxonomy incomplete'
Assert-True 'Unsupported semantic paths are marked for the run and not retried with guessed names' (($policy -match '(?s)unsupported.*unknown document type.*operation not supported') -and ($policy -match '(?s)record that tool/operation/document-type outcome in the current\s+run''s routing notes and mark that operation path `UNSUPPORTED` for this run') -and ($policy -match '(?s)do not retry an\s+equivalent operation with guessed names')) 'tool-failure learning missing'
Assert-True 'policy separates live tool inventory, health and task-required operations' (($policy -match '-ContextModeToolsObserved') -and ($policy -match '-ContextModeRequiredTools') -and ($policy -match 'Never reuse health from an earlier session')) 'runtime contract incomplete'
Assert-True 'policy requires host-attested harness and fails closed on mismatch' (($policy -match 'MXAGILE_HARNESS') -and ($policy -match 'harness_ambiguous') -and ($policy -match 'never pass a guessed')) 'harness attestation rules missing'
Assert-True 'policy separates Concord source and terminal origin from harness' (($policy -match 'Concord under Claude remains') -and ($policy -match 'Windows Terminal') -and ($policy -match 'Studio-Pro-integrated terminal')) 'Concord/terminal semantics missing'
Assert-True 'policy defines task-specific hooks and self-service action classes' (($policy -match 'ContextModeHooksRequired') -and ($policy -match 'REQUIRES_USER_APPROVAL') -and ($policy -match 'REQUIRES_RESTART') -and ($policy -match 'UNSUPPORTED')) 'action routing incomplete'
Assert-True 'large-source fallback explicitly forbids direct full read' (($policy -match 'NOT_VERIFIABLE_FOR_CM_TEST') -and ($policy -match 'leave the large source unread')) 'large-source fallback missing'

# --- E2E: fresh install -------------------------------------------------------------
Write-Host "--- Fresh install ---" -ForegroundColor Yellow
$proj = New-TempDir
New-Item -ItemType File -Path (Join-Path $proj 'project.mpr') | Out-Null
$freshOutput = @(& pwsh -NoProfile -File $Installer -ProjectRoot $proj 2>&1)
Assert-True 'fresh install exit 0' ($LASTEXITCODE -eq 0) "exit $LASTEXITCODE"
Assert-True 'fresh install separates Core installation and compatibility' (($freshOutput -join "`n") -match 'FRAMEWORK_INSTALLED' -and ($freshOutput -join "`n") -match 'PROJECT_COMPATIBILITY') 'separate results missing'
$freshCompletion = Get-Content (Join-Path $proj '.mxagile/state/last-update-result.json') -Raw | ConvertFrom-Json
Assert-True 'fresh install exposes structured Doctor handoff' ($freshCompletion.framework.update_successful -and $freshCompletion.doctor.executed -and $null -ne $freshCompletion.doctor.report) 'handoff absent'
$freshGitignore = Get-Content (Join-Path $proj '.gitignore') -Raw
Assert-True 'fresh install ignores project-local Context Mode runtime roots' (($freshGitignore -match '(?m)^\.context-mode/\r?$') -and ($freshGitignore -match '(?m)^\.github/context-mode/\r?$')) 'runtime roots missing from .gitignore'
$tool = Join-Path $proj '.mxagile/tools/Get-MxAgileCapabilities.ps1'
$epochReader = Join-Path $proj '.mxagile/tools/Read-MxAgileEpochCheckpoint.ps1'
$resultSaver = Join-Path $proj '.mxagile/tools/Save-MxAgileDelegationResult.ps1'
$resultReader = Join-Path $proj '.mxagile/tools/Get-MxAgileDelegationResult.ps1'
$routingDecisionSaver = Join-Path $proj '.mxagile/tools/Save-MxAgileRoutingDecision.ps1'
$mxcliResolver = Join-Path $proj '.mxagile/tools/Resolve-MxAgileMxcli.ps1'
$detector = Join-Path $proj '.mxagile/tools/check-studio-pro-status.ps1'
$statusBuilder = Join-Path $proj '.mxagile/tools/build_project_status.py'
$boardServer = Join-Path $proj '.mxagile/tools/serve_project_board.py'
$doctor = Join-Path $proj '.mxagile/tools/project_compatibility.py'
$requirements = Join-Path $proj '.mxagile/tools/requirements.txt'
$statusSchema = Join-Path $proj '.mxagile/schemas/project-status.schema.json'
$boardIndex = Join-Path $proj '.mxagile/board/index.html'
$boardStyles = Join-Path $proj '.mxagile/board/styles.css'
$boardScript = Join-Path $proj '.mxagile/board/board.js'
$contextAdapter = Join-Path $proj '.mxagile/adapters/copilot/context-mode-cli.yaml'
$contextIntegration = Join-Path $proj '.mxagile/integrations/context-mode.yaml'
$capabilityPolicy = Join-Path $proj '.mxagile/policies/capability-discovery.md'
Assert-True 'capability discovery policy included in fresh install' ((Test-Path $capabilityPolicy) -and ((Get-FileHash $capabilityPolicy).Hash -eq (Get-FileHash $CapabilityPolicySrc).Hash)) 'policy missing or hash differs'
Assert-True 'resolver distributed to .mxagile/tools' (Test-Path $tool) 'tool missing'
Assert-True 'distributed resolver equals source' ((Test-Path $tool) -and ((Get-FileHash $tool).Hash -eq (Get-FileHash $ResolverSrc).Hash)) 'hash differs'
Assert-True 'checkpoint reader dependency distributed to .mxagile/tools' ((Test-Path $epochReader) -and ((Get-FileHash $epochReader).Hash -eq (Get-FileHash $EpochReaderSrc).Hash)) 'reader missing or hash differs'
Assert-True 'delegation result saver distributed to .mxagile/tools' ((Test-Path $resultSaver) -and ((Get-FileHash $resultSaver).Hash -eq (Get-FileHash $DelegationResultSaverSrc).Hash)) 'saver missing or hash differs'
Assert-True 'delegation result reader distributed to .mxagile/tools' ((Test-Path $resultReader) -and ((Get-FileHash $resultReader).Hash -eq (Get-FileHash $DelegationResultReaderSrc).Hash)) 'reader missing or hash differs'
Assert-True 'routing decision writer distributed to .mxagile/tools' ((Test-Path $routingDecisionSaver) -and ((Get-FileHash $routingDecisionSaver).Hash -eq (Get-FileHash $RoutingDecisionSaverSrc).Hash)) 'routing writer missing or hash differs'
Assert-True 'status builder distributed to .mxagile/tools' ((Test-Path $statusBuilder) -and ((Get-FileHash $statusBuilder).Hash -eq (Get-FileHash $ProjectStatusSrc).Hash)) 'builder missing or hash differs'
Assert-True 'status schema distributed with canonical Core payload' ((Test-Path $statusSchema) -and ((Get-FileHash $statusSchema).Hash -eq (Get-FileHash (Join-Path $RepoRoot '.mxagile/schemas/project-status.schema.json')).Hash)) 'schema missing or hash differs'
Assert-True 'loopback board server distributed to .mxagile/tools' ((Test-Path $boardServer) -and ((Get-FileHash $boardServer).Hash -eq (Get-FileHash $ProjectBoardServerSrc).Hash)) 'board server missing or hash differs'
Assert-True 'Compatibility Doctor distributed to tools' ((Test-Path $doctor) -and ((Get-FileHash $doctor).Hash -eq (Get-FileHash (Join-Path $Scripts 'project_compatibility.py')).Hash)) 'Doctor missing or hash differs'
Assert-True 'Python requirements distributed to tools' ((Test-Path $requirements) -and ((Get-FileHash $requirements).Hash -eq (Get-FileHash (Join-Path $RepoRoot 'requirements.txt')).Hash)) 'requirements missing or hash differs'
Assert-True 'read-only board UI distributed with canonical Core payload' ((Test-Path $boardIndex) -and ((Get-FileHash $boardIndex).Hash -eq (Get-FileHash (Join-Path $RepoRoot '.mxagile/board/index.html')).Hash)) 'board UI missing or hash differs'
Assert-True 'board CSS distributed with canonical Core payload' ((Test-Path $boardStyles) -and ((Get-FileHash $boardStyles).Hash -eq (Get-FileHash (Join-Path $RepoRoot '.mxagile/board/styles.css')).Hash)) 'board CSS missing or hash differs'
Assert-True 'board JavaScript distributed with canonical Core payload' ((Test-Path $boardScript) -and ((Get-FileHash $boardScript).Hash -eq (Get-FileHash (Join-Path $RepoRoot '.mxagile/board/board.js')).Hash)) 'board JavaScript missing or hash differs'
Assert-True 'mxcli runtime resolver distributed to .mxagile/tools' (Test-Path $mxcliResolver) 'mxcli resolver missing'
Assert-True 'distributed mxcli runtime resolver equals source' ((Test-Path $mxcliResolver) -and ((Get-FileHash $mxcliResolver).Hash -eq (Get-FileHash $MxcliResolverSrc).Hash)) 'mxcli resolver hash differs'
Assert-True 'Context Mode Copilot adapter included in fresh install' (Test-Path $contextAdapter) 'adapter missing'
Assert-True 'installed adapter equals canonical adapter' ((Test-Path $contextAdapter) -and ((Get-FileHash $contextAdapter).Hash -eq (Get-FileHash (Join-Path $RepoRoot '.mxagile/adapters/copilot/context-mode-cli.yaml')).Hash)) 'adapter hash differs'
Assert-True 'Context Mode integration contract included in fresh install' (Test-Path $contextIntegration) 'integration contract missing'
Assert-True 'installed integration contract equals canonical source' ((Test-Path $contextIntegration) -and ((Get-FileHash $contextIntegration).Hash -eq (Get-FileHash (Join-Path $RepoRoot '.mxagile/integrations/context-mode.yaml')).Hash)) 'integration contract hash differs'
Assert-True 'Studio Pro detector distributed to .mxagile/tools' (Test-Path $detector) 'detector missing'
Assert-True 'distributed detector equals canonical source' ((Test-Path $detector) -and ((Get-FileHash $detector).Hash -eq (Get-FileHash $StudioProDetectorSrc).Hash)) 'hash differs'
$detectorResult = (& $detector -Json -TimeoutSeconds 30 | ConvertFrom-Json)
Assert-True 'installed detector resolves project root by default' ($detectorResult.projectPath -eq (Join-Path $proj 'project.mpr')) "projectPath=$($detectorResult.projectPath)"
Assert-True 'no scripts/ directory created in project' (-not (Test-Path (Join-Path $proj 'scripts'))) 'project-owned scripts/ touched'
Assert-True 'startup did not run resolver (no discovery state)' (-not (Test-Path (Join-Path $proj '.concord/capability-discovery.yaml'))) 'discovery state written'
foreach ($f in 'AGENTS.md', 'CLAUDE.md', '.github/copilot-instructions.md') {
    $p = Join-Path $proj $f
    if (Test-Path $p) {
        $t = Get-Content $p -Raw
        Assert-True "$f carries cache-only dependency exception and lazy optional capabilities" (($t -match 'Dependency health') -and ($t -match 'cache-only') -and ($t -match 'Optional tools on demand\.')) 'dependency scope missing'
        Assert-True "$f routes update completion to compatibility contract" (($t -match 'update-contract\.md') -and ($t -match 'last-update-result\.json')) 'update route missing'
    }
}
$prov = Get-Content (Join-Path $proj '.mxagile/state/core-provenance.json') -Raw | ConvertFrom-Json
Assert-True 'provenance lists project-distributed resolver' (@($prov.distribution.project_distributed) -contains '.mxagile/tools/Get-MxAgileCapabilities.ps1') 'provenance missing resolver entry'
Assert-True 'provenance lists checkpoint reader dependency' (@($prov.distribution.project_distributed) -contains '.mxagile/tools/Read-MxAgileEpochCheckpoint.ps1') 'provenance missing checkpoint reader entry'
Assert-True 'provenance lists delegated result saver' (@($prov.distribution.project_distributed) -contains '.mxagile/tools/Save-MxAgileDelegationResult.ps1') 'provenance missing result saver entry'
Assert-True 'provenance lists delegated result reader' (@($prov.distribution.project_distributed) -contains '.mxagile/tools/Get-MxAgileDelegationResult.ps1') 'provenance missing result reader entry'
Assert-True 'provenance lists routing decision writer' (@($prov.distribution.project_distributed) -contains '.mxagile/tools/Save-MxAgileRoutingDecision.ps1') 'provenance missing routing decision writer entry'
Assert-True 'provenance lists project-distributed mxcli runtime resolver' (@($prov.distribution.project_distributed) -contains '.mxagile/tools/Resolve-MxAgileMxcli.ps1') 'provenance missing mxcli resolver entry'
Assert-True 'provenance lists project-distributed detector' (@($prov.distribution.project_distributed) -contains '.mxagile/tools/check-studio-pro-status.ps1') 'provenance missing detector entry'
Assert-True 'provenance lists project-distributed status builder' (@($prov.distribution.project_distributed) -contains '.mxagile/tools/build_project_status.py') 'provenance missing status builder entry'
Assert-True 'provenance lists project-distributed board server' (@($prov.distribution.project_distributed) -contains '.mxagile/tools/serve_project_board.py') 'provenance missing board server entry'
Assert-True 'provenance lists Doctor' (@($prov.distribution.project_distributed) -contains '.mxagile/tools/project_compatibility.py') 'provenance missing Doctor entry'
Assert-True 'provenance lists opt-in Board smoke' (@($prov.distribution.project_distributed) -contains '.mxagile/tools/board_smoke.py') 'provenance missing Board smoke entry'
Assert-True 'provenance lists the derived project timeline builder' (@($prov.distribution.project_distributed) -contains '.mxagile/tools/build_project_timeline.py') 'provenance missing timeline builder entry'
$installedTimeline = Join-Path $proj '.mxagile/tools/build_project_timeline.py'
Assert-True 'fresh install distributes the timeline builder unchanged' ((Test-Path $installedTimeline) -and ((Get-FileHash $installedTimeline).Hash -eq (Get-FileHash (Join-Path $Scripts 'build_project_timeline.py')).Hash)) 'build_project_timeline.py missing or different'
Assert-True 'fresh install distributes the timeline schema' (Test-Path (Join-Path $proj '.mxagile/schemas/project-timeline.schema.json')) 'project-timeline.schema.json missing'
$installedBoardSmoke = Join-Path $proj '.mxagile/tools/board_smoke.py'
Assert-True 'fresh install distributes the Board smoke unchanged' ((Test-Path $installedBoardSmoke) -and ((Get-FileHash $installedBoardSmoke).Hash -eq (Get-FileHash (Join-Path $Scripts 'board_smoke.py')).Hash)) 'board_smoke.py missing or different'
Assert-True 'fresh install neither runs nor offers the Board smoke' (($freshOutput -join "`n") -notmatch 'Board Smoke:') 'smoke mentioned on first install'

# installed agent reaches resolver (default project root = installed project) and gets guidance
$bin = New-TempDir
$marker = Join-Path $bin 'executed.marker'
Set-Content (Join-Path $bin 'context-mode.cmd') "@echo executed> `"$marker`"`r`n@echo 1.0.169" -Encoding ASCII
$savedPath = $env:PATH
$savedEnv = @{}
foreach ($n in 'MXAGILE_HARNESS','CLAUDECODE','OPENCODE_SESSION_ID','OPENCODE_BASE_URL') { $savedEnv[$n] = [Environment]::GetEnvironmentVariable($n); [Environment]::SetEnvironmentVariable($n, $null) }
try {
    $env:PATH = $bin
    [Environment]::SetEnvironmentVariable('MXAGILE_HARNESS', 'opencode')
    $homeDir = New-TempDir
    $json = & $tool -Capability context_mode_integration -Format json -Harness opencode -HomeDir $homeDir | ConvertFrom-Json
    $i = $json.capabilities[0].integration
    Assert-True 'installed resolver resolves the installed project root' ($json.project_root -eq $proj) "root=$($json.project_root)"
    Assert-True 'targeted discovery returns harness-specific guidance' (($i.status -eq 'installed_not_configured') -and (($i.guidance -join ' ') -match 'opencode\.json')) "status=$($i.status)"
    Assert-True 'discovery never executes context-mode' (-not (Test-Path $marker)) 'context-mode executed'
    Assert-True 'unusable Context Mode does not block (fallback intact)' (($i.usable -eq $false) -and ($i.fallback.blocks_mxagile -eq $false) -and ($LASTEXITCODE -eq 0)) 'blocked'
    $loaded = & $tool -Capability context_mode_integration -Format json -Harness opencode -HomeDir $homeDir -ContextModeToolsObserved -ContextModeTools ctx_doctor -ContextModeRequiredTools ctx_doctor | ConvertFrom-Json
    $loadedIntegration = $loaded.capabilities[0].integration
    Assert-True 'installed resolver accepts current-session runtime evidence' (($loadedIntegration.loaded -eq $true) -and ($loadedIntegration.loaded_tools -contains 'ctx_doctor') -and ($loadedIntegration.status -eq 'loaded_unconfigured')) "status=$($loadedIntegration.status)"
    $json2 = & $tool -Capability context_lifecycle -Format json | ConvertFrom-Json
    Assert-True 'small-task capability query does not touch Context Mode' ((-not (Test-Path $marker)) -and (@($json2.capabilities).Count -eq 1)) 'probe happened'
} finally {
    $env:PATH = $savedPath
    foreach ($n in $savedEnv.Keys) { [Environment]::SetEnvironmentVariable($n, $savedEnv[$n]) }
}

# --- E2E: existing-project update + idempotence ---------------------------------------------
Write-Host "--- Existing project update ---" -ForegroundColor Yellow
$oldSessionInstructions = $block -replace '(?s)8\. \*\*Install/update.*?(?=\r?\n9\. \*\*Findings)', "8. MxAgile update: compare installed commit with upstream.`n`n"
Set-Content $tool '# tampered' -Encoding UTF8
Set-Content $detector '# tampered' -Encoding UTF8
Set-Content $statusBuilder '# tampered' -Encoding UTF8
Set-Content $boardServer '# tampered' -Encoding UTF8
Set-Content $installedBoardSmoke '# tampered' -Encoding UTF8
Set-Content $doctor '# tampered' -Encoding UTF8
Set-Content $contextAdapter '# tampered' -Encoding UTF8
Set-Content $contextIntegration '# tampered' -Encoding UTF8
Set-Content $capabilityPolicy '# tampered' -Encoding UTF8
Set-Content (Join-Path $proj '.mxagile/tools/stale.ps1') '# stale' -Encoding UTF8
New-Item -ItemType Directory -Path (Join-Path $proj 'scripts') | Out-Null
Set-Content (Join-Path $proj 'scripts/mine.ps1') '# project-owned' -Encoding UTF8
$projectGitignore = Join-Path $proj '.gitignore'
Set-Content $projectGitignore "# project-owned`ncustom-runtime/`n" -Encoding UTF8
$processDir = Join-Path $proj 'planning/lifecycle'
New-Item -ItemType Directory -Path $processDir -Force | Out-Null
$invalidProcess = Join-Path $processDir 'process-state.yaml'
Set-Content $invalidProcess 'waves: invalid: fixture-value' -Encoding UTF8
$beforeProcess = (Get-FileHash $invalidProcess).Hash
$updateOutput = @(& pwsh -NoProfile -Command "& '$Installer' -ProjectRoot '$proj' -IsUpdate `$true" 2>&1)
Assert-True 'update exit 0' ($LASTEXITCODE -eq 0) "exit $LASTEXITCODE"
$invalidCompletion = Get-Content (Join-Path $proj '.mxagile/state/last-update-result.json') -Raw | ConvertFrom-Json
Assert-True 'same-session pre-update loaded instructions remain stale' ($oldSessionInstructions -notmatch 'CONTRACTS_RE_SYNCED|last-update-result') 'fixture must model a session without the new completion contract'
Assert-True 'same-session install does not attest loaded session currency' ($invalidCompletion.session_contract.state -eq 'RE_SYNC_REQUIRED' -and $invalidCompletion.session_contract.policy -eq '.mxagile/policies/update-contract.md') 'disk generation falsely attests session reload'
$legacyFilteredOutput = ($updateOutput | Select-String -Pattern 'version=|commit=|FAILED|\[OK\] Core') -join "`n"
foreach ($required in @('Doctor_executed=True', 'Compatibility=BLOCKED', 'blocking_diagnostic_count=', 'safe_deterministic_count=', 'agent_repairable_count=', 'decision_required_count=', 'unsupported_count=', 'SESSION_CONTRACT=RE_SYNC_REQUIRED', 're-read .mxagile/policies/update-contract.md', 'UPDATE_INSTALLED_RESTART_REQUIRED / NOT_VERIFIED')) {
    Assert-True "Example Project legacy log filter preserves $required" ($legacyFilteredOutput.Contains($required)) 'real legacy filter hides completion evidence'
}
foreach ($projection in @('AGENTS.md', 'CLAUDE.md', '.github/copilot-instructions.md')) {
    $installedInstructions = Get-Content (Join-Path $proj $projection) -Raw
    Assert-True "same-session re-read of $projection exposes new contract" ($installedInstructions -match 'korrekt aktualisiert' -and $installedInstructions -match 'CONTRACTS_RE_SYNCED' -and $installedInstructions -match 'UPDATE_INSTALLED_RESTART_REQUIRED') 'updated managed projection lacks completion boundary'
}
Assert-True 'U2 YAML error is visible without false overall PASS' ($invalidCompletion.framework.update_successful -and $invalidCompletion.doctor.executed -and $invalidCompletion.doctor.compatibility -eq 'BLOCKED' -and ($updateOutput -join "`n") -match 'SYNTAX_ERROR: planning/lifecycle/process-state.yaml') 'invalid YAML hidden'
Assert-True 'U2 prior provenance is retained in completion' ($invalidCompletion.framework.previous_version -eq $freshCompletion.framework.version -and $invalidCompletion.framework.previous_commit -eq $freshCompletion.framework.commit) 'previous framework identity absent'
Assert-True 'U2 diagnostic handoff contains no invalid source contents' ((Get-Content (Join-Path $proj '.mxagile/state/last-update-result.json') -Raw) -notmatch 'fixture-value') 'raw YAML leaked'
Assert-True 'update reports compatibility separately without rewriting invalid state' ((Get-FileHash $invalidProcess).Hash -eq $beforeProcess -and ($updateOutput -join "`n") -match 'PROJECT_COMPATIBILITY') 'Doctor mutated project source or report absent'
Assert-True 'update restores capability discovery policy' ((Get-FileHash $capabilityPolicy).Hash -eq (Get-FileHash $CapabilityPolicySrc).Hash) 'policy not restored'
$updatedGitignore = Get-Content $projectGitignore -Raw
Assert-True 'update preserves project .gitignore and adds runtime ignores' (($updatedGitignore -match 'project-owned') -and ($updatedGitignore -match 'custom-runtime/') -and ($updatedGitignore -match '(?m)^\.context-mode/\r?$') -and ($updatedGitignore -match '(?m)^\.github/context-mode/\r?$')) "project .gitignore was overwritten or runtime ignores missing: $updatedGitignore"
$srcHash = (Get-FileHash $ResolverSrc).Hash
Assert-True 'update restores resolver to current distribution version' ((Get-FileHash $tool).Hash -eq $srcHash) 'not restored'
Assert-True 'update restores routing decision writer to current distribution version' ((Get-FileHash $routingDecisionSaver).Hash -eq (Get-FileHash $RoutingDecisionSaverSrc).Hash) 'routing writer not restored'
Assert-True 'update restores mxcli runtime resolver to current distribution version' ((Get-FileHash $mxcliResolver).Hash -eq (Get-FileHash $MxcliResolverSrc).Hash) 'mxcli resolver not restored'
Assert-True 'update restores detector to current distribution version' ((Get-FileHash $detector).Hash -eq (Get-FileHash $StudioProDetectorSrc).Hash) 'not restored'
Assert-True 'update restores status builder to current distribution version' ((Get-FileHash $statusBuilder).Hash -eq (Get-FileHash $ProjectStatusSrc).Hash) 'not restored'
Assert-True 'update restores board server to current distribution version' ((Get-FileHash $boardServer).Hash -eq (Get-FileHash $ProjectBoardServerSrc).Hash) 'not restored'
Assert-True 'update restores Compatibility Doctor' ((Get-FileHash $doctor).Hash -eq (Get-FileHash (Join-Path $Scripts 'project_compatibility.py')).Hash) 'Doctor not restored'
$adapterHash = (Get-FileHash (Join-Path $RepoRoot '.mxagile/adapters/copilot/context-mode-cli.yaml')).Hash
$integrationHash = (Get-FileHash (Join-Path $RepoRoot '.mxagile/integrations/context-mode.yaml')).Hash
Assert-True 'update restores Context Mode adapter' ((Get-FileHash $contextAdapter).Hash -eq $adapterHash) 'adapter not restored'
Assert-True 'update restores Context Mode integration contract' ((Get-FileHash $contextIntegration).Hash -eq $integrationHash) 'contract not restored'
Assert-True 'update retires stale files in .mxagile/tools' (-not (Test-Path (Join-Path $proj '.mxagile/tools/stale.ps1'))) 'stale file kept'
Assert-True 'update preserves project-owned scripts/' ((Get-Content (Join-Path $proj 'scripts/mine.ps1') -Raw) -match 'project-owned') 'project file lost'
$repeatedOutput = @(& pwsh -NoProfile -Command "& '$Installer' -ProjectRoot '$proj' -IsUpdate `$true" 2>&1)
Assert-True 'repeated update exit 0 and tool payload remains idempotent' (($LASTEXITCODE -eq 0) -and ((Get-FileHash $tool).Hash -eq $srcHash) -and ((Get-FileHash $routingDecisionSaver).Hash -eq (Get-FileHash $RoutingDecisionSaverSrc).Hash) -and ((Get-FileHash $mxcliResolver).Hash -eq (Get-FileHash $MxcliResolverSrc).Hash) -and ((Get-FileHash $detector).Hash -eq (Get-FileHash $StudioProDetectorSrc).Hash) -and ((Get-FileHash $contextAdapter).Hash -eq $adapterHash) -and ((Get-FileHash $contextIntegration).Hash -eq $integrationHash) -and ((Get-FileHash $capabilityPolicy).Hash -eq (Get-FileHash $CapabilityPolicySrc).Hash)) 'not idempotent'
$repeatedCompletion = Get-Content (Join-Path $proj '.mxagile/state/last-update-result.json') -Raw | ConvertFrom-Json
Assert-True 'U7 repeated update reruns Doctor deterministically without project edits' ($repeatedCompletion.doctor.executed -and $repeatedCompletion.installed_at -ne $invalidCompletion.installed_at -and ($repeatedCompletion.doctor.report | ConvertTo-Json -Depth 30 -Compress) -eq ($invalidCompletion.doctor.report | ConvertTo-Json -Depth 30 -Compress) -and (Get-FileHash $invalidProcess).Hash -eq $beforeProcess) 'Doctor stale, nondeterministic or mutating'
$repeatedGitignore = Get-Content $projectGitignore -Raw
Assert-True 'repeated update does not duplicate Context Mode ignore entries' ((([regex]::Matches($repeatedGitignore, '(?m)^\.context-mode/\r?$')).Count -eq 1) -and (([regex]::Matches($repeatedGitignore, '(?m)^\.github/context-mode/\r?$')).Count -eq 1)) 'ignore entries duplicated'
$agents = Get-Content (Join-Path $proj 'AGENTS.md') -Raw
Assert-True 'repeated update does not duplicate rule 7' (([regex]::Matches($agents, '7\. \*\*Dependency health')).Count -eq 1) 'rule duplicated'

Write-Host '--- Post-update compatibility U1-U8 ---' -ForegroundColor Yellow
foreach ($directory in @('planning/mission', 'planning/findings', 'planning/tasks', 'planning/checklists', 'specs', 'requirements')) {
        New-Item -ItemType Directory -Path (Join-Path $proj $directory) -Force | Out-Null
}
Set-Content $invalidProcess @'
waves:
    W01:
        phase: verifying
        gates:
            gate_to_refinement: {result: passed}
            gate_to_ready: {result: passed}
'@ -Encoding UTF8
Set-Content (Join-Path $proj 'planning/lifecycle/context-epoch.yaml') @'
schema_version: '1.0'
mission: {id: MISSION-2026-10-30-update, objective: Update fixture, status: active}
scope: {project: fixture}
lifecycle: {current_phase: implementing, active_context_epoch: EPOCH-001}
repository: {branch: fixture, commit: abc1234}
context: {epoch_id: EPOCH-001, pressure_state: UNKNOWN}
'@ -Encoding UTF8
Set-Content (Join-Path $proj 'planning/mission/mission-state.yaml') @'
schema_version: 1
mission_id: MISSION-2026-10-30-update
created_at: '2026-10-30'
objective: Update fixture
completion_boundary: USER_MISSION_COMPLETE
criteria: {lifecycle_derived: {}}
active_wave: W01
'@ -Encoding UTF8
Set-Content (Join-Path $proj 'requirements/REQ-001.yml') "ID: REQ-001`ntitle: Fixture`ndescription: Fixture requirement`nstatus: accepted" -Encoding UTF8
Set-Content (Join-Path $proj 'specs/SPEC-001.yml') "ID: SPEC-001`ntitle: Fixture`ndescription: Fixture spec`nrequirements: [REQ-001]" -Encoding UTF8
$taskPath = Join-Path $proj 'planning/tasks/TASK-001.yml'
$taskBase = "ID: TASK-001`nspec: SPEC-001`naction: Fixture task`nstatus: pending`n"
Set-Content $taskPath ($taskBase + 'wave_id: W01') -Encoding UTF8
$compatible = Invoke-FixtureUpdate $proj 'U1'
Assert-True 'U1 compatible project is reported as COMPATIBLE' ($compatible.doctor.compatibility -eq 'COMPATIBLE' -and ($CompletionOutput -join "`n") -match 'PROJECT_COMPATIBILITY: COMPATIBLE') ($compatible.doctor.report | ConvertTo-Json -Depth 10 -Compress)
$visibleOutput = ($CompletionOutput | Where-Object { "$_" -notmatch '^\{' }) -join "`n"
$freshnessDiagnostics = @($compatible.doctor.report.diagnostics | Where-Object { $_.category -eq 'FRESHNESS_UNKNOWN' })
$unassignedDiagnostics = @($compatible.doctor.report.diagnostics | Where-Object { $_.category -eq 'UNASSIGNED' })
Assert-True 'U8 non-blocking freshness remains in structured Doctor report' (@($freshnessDiagnostics).Count -eq 1 -and $freshnessDiagnostics[0].severity -eq 'INFO' -and -not $freshnessDiagnostics[0].blocking) 'freshness diagnostic missing or promoted'
Assert-True 'U8 optional workpackage absence remains informational' (@($unassignedDiagnostics).Count -eq 1 -and $unassignedDiagnostics[0].severity -eq 'INFO' -and -not $unassignedDiagnostics[0].blocking) 'unassigned workpackage diagnostic missing or promoted'
$diagnosticRows = @($visibleOutput -split "`r?`n" | Where-Object { $_ -match '^\s{2}[A-Z][A-Z_]*:.*\(blocking=(true|false); (SAFE_DETERMINISTIC|AGENT_REPAIRABLE|DECISION_REQUIRED|UNSUPPORTED)\)$' })
Assert-True 'U8 compatible completion is compact with zero repair counts' ($compatible.doctor.safe_deterministic_count -eq 0 -and $compatible.doctor.agent_repairable_count -eq 0 -and $compatible.doctor.decision_required_count -eq 0 -and $visibleOutput -match 'PROJECT_COMPATIBILITY_CHECKED: COMPATIBLE' -and $diagnosticRows.Count -eq 0) 'compatible completion included diagnostic detail rows'
Assert-True 'U8 unsupported count is explicitly reported' ($compatible.doctor.unsupported_count -ge 0 -and $visibleOutput -match 'UNSUPPORTED:') 'unsupported count missing'

$parseErrors = $null; $tokens = $null
$installerAst = [System.Management.Automation.Language.Parser]::ParseFile($Installer, [ref]$tokens, [ref]$parseErrors)
if ($parseErrors.Count) { throw ($parseErrors | Out-String) }
$completionFunction = $installerAst.Find({ param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Invoke-PostUpdateCompatibility' }, $true)
. ([scriptblock]::Create($completionFunction.Extent.Text))

# --- CS-7: opt-in Board smoke offer (never automatic, never in CI, never changes the installer outcome) ---
Assert-True 'U9 update restores the distributed Board smoke' ((Get-FileHash $installedBoardSmoke).Hash -eq (Get-FileHash (Join-Path $Scripts 'board_smoke.py')).Hash) 'tampered board_smoke.py not restored'
Assert-True 'U9 non-interactive update reports the smoke as not run and does not execute it' (($visibleOutput -match 'Board Smoke: NOT RUN \(non-interactive\)') -and ($visibleOutput -notmatch 'Board Smoke: (PASS|FAIL|UNAVAILABLE|TIMEOUT|ERROR)')) 'unexpected smoke behaviour in a non-interactive update'
$offerFunction = $installerAst.Find({ param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq 'Invoke-BoardSmokeOffer' }, $true)
Assert-True 'U9 installer defines the Board smoke offer' ($null -ne $offerFunction) 'Invoke-BoardSmokeOffer missing'
. ([scriptblock]::Create($offerFunction.Extent.Text))
$offerEnvironment = @{}
foreach ($name in 'CI', 'MXAGILE_BOARD_SMOKE_BROWSER') { $offerEnvironment[$name] = [Environment]::GetEnvironmentVariable($name) }
try {
    $toolsDir = Join-Path $proj '.mxagile/tools'
    [Environment]::SetEnvironmentVariable('CI', 'true')
    $ciOutput = (@(Invoke-BoardSmokeOffer -Root $proj -ToolsDir $toolsDir -Requested $false -IsUpdateRun $true 6>&1) -join "`n")
    Assert-True 'U9 CI run is never prompted and never runs the smoke' (($ciOutput -match 'Board Smoke: NOT RUN \(non-interactive\)') -and ($ciOutput -notmatch 'Board Smoke: (PASS|FAIL|UNAVAILABLE)')) $ciOutput
    $noUpdateOutput = (@(Invoke-BoardSmokeOffer -Root $proj -ToolsDir $toolsDir -Requested $false -IsUpdateRun $false 6>&1) -join "`n")
    Assert-True 'U9 first install is not offered the smoke' ([string]::IsNullOrWhiteSpace($noUpdateOutput)) $noUpdateOutput
    [Environment]::SetEnvironmentVariable('MXAGILE_BOARD_SMOKE_BROWSER', 'none')
    $explicitOutput = (@(Invoke-BoardSmokeOffer -Root $proj -ToolsDir $toolsDir -Requested $true -IsUpdateRun $false 6>&1) -join "`n")
    Assert-True 'U9 explicit opt-in runs the smoke; missing browser is UNAVAILABLE and does not fail the installer' (($explicitOutput -match 'Board Smoke: UNAVAILABLE') -and ($LASTEXITCODE -eq 2 -or $LASTEXITCODE -eq 0)) $explicitOutput
} finally {
    foreach ($name in $offerEnvironment.Keys) { [Environment]::SetEnvironmentVariable($name, $offerEnvironment[$name]) }
}

Set-Content $taskPath $taskBase -Encoding UTF8
$unassigned = Invoke-FixtureUpdate $proj 'U3' -CompletionOnly
Assert-True 'U3 recognized UNASSIGNED task remains visible' ($unassigned.doctor.compatibility -ne 'COMPATIBLE' -and $unassigned.doctor.report.coverage.task.recognized -eq 1 -and ($CompletionOutput -join "`n") -match 'UNASSIGNED: planning/tasks/TASK-001.yml') 'unassigned task hidden'

$checklist = Join-Path $proj 'planning/checklists/W01-implementation-checklist.yaml'
Set-Content $checklist 'wave_id: W01' -Encoding UTF8
Set-Content $taskPath ($taskBase + 'migrated_from: planning/checklists/W01-implementation-checklist.yaml') -Encoding UTF8
$beforeTask = (Get-FileHash $taskPath).Hash
$safe = Invoke-FixtureUpdate $proj 'U5' -CompletionOnly
Assert-True 'U5 safe repair need is reported, not green and not applied' ($safe.doctor.compatibility -ne 'COMPATIBLE' -and $safe.doctor.repair_status -eq 'PROJECT_REPAIR_REQUIRED' -and $safe.doctor.safe_deterministic_count -eq 1 -and (Get-FileHash $taskPath).Hash -eq $beforeTask -and ($CompletionOutput -join "`n") -match 'SAFE_DETERMINISTIC: 1') ("safe repair hidden or applied: " + ($safe.doctor | ConvertTo-Json -Depth 5 -Compress))

Set-Content $checklist 'wave_id: W02' -Encoding UTF8
$beforeChecklist = (Get-FileHash $checklist).Hash
$beforeLifecycle = (Get-FileHash $invalidProcess).Hash
$beforeMission = (Get-FileHash (Join-Path $proj 'planning/mission/mission-state.yaml')).Hash
$decision = Invoke-FixtureUpdate $proj 'U6' -CompletionOnly
Assert-True 'U6 decision required is reported without business repair' ($decision.doctor.repair_status -eq 'DECISION_REQUIRED' -and $decision.doctor.decision_required_count -gt 0 -and (Get-FileHash $checklist).Hash -eq $beforeChecklist -and (Get-FileHash $taskPath).Hash -eq $beforeTask -and (Get-FileHash $invalidProcess).Hash -eq $beforeLifecycle -and (Get-FileHash (Join-Path $proj 'planning/mission/mission-state.yaml')).Hash -eq $beforeMission) ("decision or lifecycle was changed: " + ($decision.doctor | ConvertTo-Json -Depth 5 -Compress))

$currentProvenance = Read-FixtureProvenance $proj
$notChecked = & {
        function Get-Command { param($Name, $ErrorAction) return $null }
        Invoke-PostUpdateCompatibility -Root $proj -ToolsDir (Join-Path $proj '.mxagile/tools') -CoreProvenance $currentProvenance
} | ConvertFrom-Json
Assert-True 'U4 missing Python leaves successful framework NOT_VERIFIED' ($notChecked.framework.update_successful -and -not $notChecked.doctor.executed -and $notChecked.doctor.compatibility -eq 'NOT_VERIFIED' -and $notChecked.doctor.reason -eq 'PYTHON_UNAVAILABLE' -and $null -eq $notChecked.doctor.safe_deterministic_count) 'unavailable verification treated as pass or zero repairs'

$missingScript = Invoke-PostUpdateCompatibility -Root $proj -ToolsDir (New-TempDir) -CoreProvenance $currentProvenance | ConvertFrom-Json
Assert-True 'U4 missing Doctor script has a concrete reason' ($missingScript.doctor.compatibility -eq 'NOT_VERIFIED' -and -not $missingScript.doctor.executed -and $missingScript.doctor.reason -eq 'DOCTOR_SCRIPT_UNAVAILABLE') 'missing script not diagnosed'

foreach ($scenario in @('exit3', 'invalid-json', 'exit-mismatch', 'validator-missing', 'schema-missing')) {
    $notChecked = & {
        function Get-Command { param($Name, $ErrorAction) return @{Source='Invoke-FixturePython'} }
        function Invoke-FixturePython {
            $global:LASTEXITCODE = 2
            if ($scenario -eq 'exit3') { $global:LASTEXITCODE = 3; return }
            if ($scenario -eq 'invalid-json') { return '{' }
            if ($scenario -eq 'exit-mismatch') { $global:LASTEXITCODE = 0 }
            $diagnostic = if ($scenario -eq 'validator-missing') {
                @{ category='UNSUPPORTED_VARIANT'; affected_board_area='schemas'; message='Validator unavailable'; blocking=$true; repairability='UNSUPPORTED'; source_path=$null }
            } else {
                @{ category='SCHEMA_ERROR'; affected_board_area='tasks'; message='Schema constraints failed: SCHEMA_UNAVAILABLE.'; blocking=$true; repairability='AGENT_REPAIRABLE'; source_path='planning/tasks/TASK-001.yml' }
            }
            @{ stage='CONTRACT_MIGRATION_CHECKED'; migration=@{status='NO_MIGRATION_REQUIRED'}; doctor=@{stage='PROJECT_COMPATIBILITY_CHECKED'; read_only=$true; compatibility='BLOCKED'; repair_status='PROJECT_REPAIR_REQUIRED'; diagnostics=@($diagnostic)} } | ConvertTo-Json -Depth 10 -Compress
        }
        Invoke-PostUpdateCompatibility -Root $proj -ToolsDir (Join-Path $proj '.mxagile/tools') -CoreProvenance $currentProvenance
    } | ConvertFrom-Json
    Assert-True "U4 $scenario is NOT_VERIFIED, never compatible" ($notChecked.framework.update_successful -and $notChecked.doctor.executed -and $notChecked.doctor.compatibility -eq 'NOT_VERIFIED' -and $null -eq $notChecked.doctor.safe_deterministic_count -and $null -ne $notChecked.doctor.reason) 'invalid/unavailable Doctor accepted'
}
} finally {
    foreach ($t in $Temps) { Remove-Item -Recurse -Force $t -ErrorAction SilentlyContinue }
}

Write-Host ""
Write-Host "=== Results ===" -ForegroundColor Cyan
Write-Host "  Passed: $PassCount" -ForegroundColor Green
Write-Host "  Failed: $FailCount" -ForegroundColor $(if ($FailCount -gt 0) { 'Red' } else { 'Green' })
if ($FailCount -gt 0) { $FailDetails | ForEach-Object { Write-Host $_ -ForegroundColor Red }; exit 1 }
exit 0
