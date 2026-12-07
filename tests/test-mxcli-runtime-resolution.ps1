param([switch]$ContractOnly, [switch]$RecipeFixtureOnly)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$TestsDir = $PSScriptRoot
$ScriptDir = Split-Path -Parent $TestsDir
$Resolver = Join-Path $ScriptDir 'scripts/Resolve-MxAgileMxcli.ps1'
$RecipeComposer = Join-Path $ScriptDir 'scripts/mxcli_runtime_recipe.py'
$RecipeTests = Join-Path $TestsDir 'test_runtime_recipe.py'
$InstallCore = Join-Path $ScriptDir 'scripts/install-core.ps1'
$tempRoot = Join-Path ([System.IO.Path]::GetTempPath()) ("mxagile-mxcli-resolution-" + [guid]::NewGuid().ToString('N'))
$projectRoot = Join-Path $tempRoot 'project'
$pathRoot = Join-Path $tempRoot 'path'
$previousPath = $env:PATH
$passCount = 0
$failCount = 0

function Assert-True {
    param([string]$Name, [bool]$Condition)
    if ($Condition) {
        Write-Host "  PASS: $Name" -ForegroundColor Green
        $script:passCount++
    } else {
        Write-Host "  FAIL: $Name" -ForegroundColor Red
        $script:failCount++
    }
}

function New-FakeBinary {
    param([string]$Path, [string]$Content)
    $parent = Split-Path -Parent $Path
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
    Set-Content -LiteralPath $Path -Value $Content -Encoding ASCII
}

try {
    New-Item -ItemType Directory -Path $projectRoot, $pathRoot -Force | Out-Null
    if ($RecipeFixtureOnly) {
        Write-Host "SOURCE FIXTURE ONLY; PowerShell $($PSVersionTable.PSVersion); StrictMode Latest; no consumer execution."
        $stubPath = Join-Path $projectRoot 'capability-stub.ps1'
        $helpPath = Join-Path $projectRoot 'recorded-help.txt'
        # Copy the unchanged recorded payload from the existing Python fixtures.
        & python -c 'import sys; from pathlib import Path; sys.dont_write_bytecode=True; sys.path.insert(0, sys.argv[1]); import test_runtime_recipe as f; Path(sys.argv[2]).write_text(f.RECORDED_RUN_HELP, encoding="utf-8", newline="")' $TestsDir $helpPath
        if ($LASTEXITCODE -ne 0) { throw 'Could not prepare recorded-help fixture.' }
        $stub = @'
$global:LASTEXITCODE = 0
if ($args.Count -eq 1 -and $args[0] -eq '--version') {
    'mxcli 0.35-fixture'
} elseif ($args.Count -eq 2 -and $args[0] -eq 'help' -and $args[1] -eq 'run') {
    Get-Content -LiteralPath (Join-Path $PSScriptRoot 'recorded-help.txt') -Raw -Encoding UTF8
} else {
    throw 'Fixture stub only supports version and help run; runtime execution forbidden.'
}
'@
        Set-Content -LiteralPath $stubPath -Value $stub -Encoding UTF8
        $fixtureC2 = '{"operating_mode":{"mode":"CLOSED-AUTONOM","detection":{"source":"fixture"},"tool_authority":{"status":"AUTONOMOUS_ROUTE_ELIGIBLE","mxcli_permitted":true}}}'
        $nonemptyChecks = '{"readiness":["APPLICATION_REACHABLE"],"fixture":["seed-data-ready"],"identity":["requested-role"],"authentication":["demo-user-switch"]}'
        $fixtureOverrides = [ordered]@{
            app_port = 63672
            admin_port = 63673
            serve_port = 63674
            listen_addr = '127.0.0.1'
            mxbuild_path = (Join-Path $projectRoot 'Fixture Tools/mxbuild.exe')
            runtime_log = (Join-Path $projectRoot 'fixture-runtime.log')
            runtime_settings = @('ScheduledEventExecution=NONE', 'ApplicationRootUrl=http://127.0.0.1:63672/')
            app_url = 'http://127.0.0.1:63672/'
        }
        $fixtureOverridesJson = $fixtureOverrides | ConvertTo-Json -Compress
        foreach ($checksJson in @($nonemptyChecks, '{}', 'null')) {
            $result = (& $Resolver -ProjectRoot $projectRoot -ConfiguredPath $stubPath -ResolveRecipe -ProjectMpr (Join-Path $projectRoot 'Fixture.mpr') -OperatingModeResolutionJson $fixtureC2 -RequestedBackend hsqldb -DbNameOverride bound_fixture_db -RequiredChecksJson $checksJson -RuntimeOverridesJson $fixtureOverridesJson -Detach | ConvertFrom-Json)
            Assert-True "Source wrapper composes recipe for RequiredChecks=$checksJson" ($result.status -eq 'RESOLVED')
            if ($result.status -ne 'RESOLVED') {
                Write-Host ($result | ConvertTo-Json -Compress -Depth 20)
                continue
            }
            $expectedChecksJson = if ($checksJson -eq $nonemptyChecks) { $checksJson } else { '{"readiness":["APPLICATION_REACHABLE"]}' }
            $expectedChecks = $expectedChecksJson | ConvertFrom-Json
            $actualChecks = $result.recipe.required_checks
            $checkNames = @($expectedChecks.PSObject.Properties.Name)
            $checksMatch = @($actualChecks.PSObject.Properties).Count -eq $checkNames.Count
            foreach ($name in $checkNames) {
                $actualProperty = $actualChecks.PSObject.Properties[$name]
                if ($null -eq $actualProperty -or
                    ($actualProperty.Value | ConvertTo-Json -Compress) -ne ($expectedChecks.$name | ConvertTo-Json -Compress)) {
                    $checksMatch = $false
                }
            }
            Assert-True 'All nonempty explicit checks survive; null/empty retain readiness default' $checksMatch
            Assert-True 'Source wrapper retains full unchanged help SHA' ($result.capability_evidence.help_sha256 -eq 'sha256:7a8369d5ceedf9ab8d008666b01a7ba741ae1702bb1073888b23cd8ca58a7b18')
            $expectedArguments = @(
                'run', '--local', '--detach', '--db-type', 'hsqldb', '-p', (Join-Path $projectRoot 'Fixture.mpr'), '--db-name', 'bound_fixture_db',
                '--app-port', '63672', '--admin-port', '63673', '--serve-port', '63674', '--listen-addr', '127.0.0.1',
                '--mxbuild-path', $fixtureOverrides.mxbuild_path, '--runtime-log', $fixtureOverrides.runtime_log,
                '--runtime-setting', $fixtureOverrides.runtime_settings[0], '--runtime-setting', $fixtureOverrides.runtime_settings[1]
            )
            Assert-True 'Source wrapper binds complete explicit controls, one project flag and fixture DB' (
                ($result.recipe.arguments | ConvertTo-Json -Compress) -eq ($expectedArguments | ConvertTo-Json -Compress)
            )
        }
        $missingC2 = (& $Resolver -ProjectRoot $projectRoot -ConfiguredPath $stubPath -ResolveRecipe -ProjectMpr (Join-Path $projectRoot 'Fixture.mpr') | ConvertFrom-Json)
        Assert-True 'Source wrapper retains missing-C2 guard' ($missingC2.status -eq 'AMBIGUOUS' -and $missingC2.blockers[0].code -eq 'OPERATING_MODE_UNOBSERVED' -and $null -eq $missingC2.recipe)
        Write-Host "RESULTS: $passCount passed, $failCount failed"
        if ($failCount -gt 0) { exit 1 }
        return
    }
    $binaryName = if ([System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform(
        [System.Runtime.InteropServices.OSPlatform]::Windows
    )) { 'mxcli.exe' } else { 'mxcli' }
    $pathBinary = Join-Path $pathRoot $binaryName
    $localBinary = Join-Path $projectRoot $binaryName
    $env:PATH = "$pathRoot$([System.IO.Path]::PathSeparator)$previousPath"
    New-FakeBinary -Path $pathBinary -Content 'PATH-BINARY-MUST-NOT-RUN'
    New-FakeBinary -Path $localBinary -Content 'PROJECT-BINARY-MUST-NOT-RUN'

    $resolved = (& $Resolver -ProjectRoot $projectRoot | ConvertFrom-Json)
    Assert-True 'T1 selects project-local binary ahead of PATH' (
        $resolved.source -eq 'PROJECT_LOCAL' -and
        [System.IO.Path]::GetFullPath($resolved.path) -eq [System.IO.Path]::GetFullPath($localBinary)
    )

    $missingC2 = (& $Resolver -ProjectRoot $projectRoot -ResolveRecipe -ProjectMpr (Join-Path $projectRoot 'Project.mpr') | ConvertFrom-Json)
    Assert-True 'Recipe resolution blocks without an explicit current C2 result' (
        $missingC2.status -eq 'AMBIGUOUS' -and
        $missingC2.blockers[0].code -eq 'OPERATING_MODE_UNOBSERVED' -and
        $null -eq $missingC2.recipe
    )

    $declaredLocal = (& $Resolver -ProjectRoot $projectRoot -ConfiguredPath './mxcli' | ConvertFrom-Json)
    Assert-True 'Project-declared ./mxcli resolves to the local Windows executable' (
        $declaredLocal.source -eq 'PROJECT_DECLARED' -and
        [System.IO.Path]::GetFullPath($declaredLocal.path) -eq [System.IO.Path]::GetFullPath($localBinary)
    )

    Remove-Item -LiteralPath $localBinary -Force
    $missingBinaryBlocked = $false
    try {
        $null = & $Resolver -ProjectRoot $projectRoot
    } catch {
        $missingBinaryBlocked = $_.Exception.Message -match 'Project-local mxcli was not found'
    }
    Assert-True 'T2 missing project binary blocks instead of silently choosing PATH' $missingBinaryBlocked

    $fallback = (& $Resolver -ProjectRoot $projectRoot -AllowPathFallback | ConvertFrom-Json)
    Assert-True 'Explicit PATH fallback is identified and returns the PATH binary' (
        $fallback.source -eq 'PATH_EXPLICIT_FALLBACK' -and
        [System.IO.Path]::GetFullPath($fallback.path) -eq [System.IO.Path]::GetFullPath($pathBinary)
    )

    $configuredPath = Join-Path $projectRoot 'declared/tool.exe'
    New-FakeBinary -Path $configuredPath -Content 'DECLARED-BINARY-MUST-NOT-RUN'
    $declared = (& $Resolver -ProjectRoot $projectRoot -ConfiguredPath 'declared/tool.exe' | ConvertFrom-Json)
    Assert-True 'Declared project binary is selected ahead of PATH' (
        $declared.source -eq 'PROJECT_DECLARED' -and
        [System.IO.Path]::GetFullPath($declared.path) -eq [System.IO.Path]::GetFullPath($configuredPath)
    )

    $missingDeclaredBlocked = $false
    try {
        $null = & $Resolver -ProjectRoot $projectRoot -ConfiguredPath 'declared/missing.exe'
    } catch {
        $missingDeclaredBlocked = $_.Exception.Message -match 'PATH fallback is not permitted'
    }
    Assert-True 'Missing declared binary blocks without PATH substitution' $missingDeclaredBlocked

    $installerText = Get-Content -LiteralPath $InstallCore -Raw
    Assert-True 'Fresh install/update distributes the resolver into .mxagile/tools' (
        $installerText -match 'Resolve-MxAgileMxcli\.ps1' -and
        $installerText -match '\.mxagile/tools/Resolve-MxAgileMxcli\.ps1'
    )
    Assert-True 'Fresh install/update distributes the C1 recipe composer beside the resolver' (
        $installerText -match 'mxcli_runtime_recipe\.py' -and
        $installerText -match '\.mxagile/tools/mxcli_runtime_recipe\.py' -and
        (Test-Path -LiteralPath $RecipeComposer -PathType Leaf) -and
        (Test-Path -LiteralPath $RecipeTests -PathType Leaf)
    )

    $conflictPolicy = Join-Path $ScriptDir '.mxagile/policies/tool-instruction-conflict.md'
    $profilePolicy = Join-Path $ScriptDir '.mxagile/policies/local-runtime-profile.md'
    Assert-True 'Conflict policy ranks project contracts and external skills' (
        (Get-Content -LiteralPath $conflictPolicy -Raw) -match 'project-owned configuration' -and
        (Get-Content -LiteralPath $conflictPolicy -Raw) -match 'External or tool-provided skills'
    )
    Assert-True 'Runtime profile requires exact binary version and command-specific help' (
        (Get-Content -LiteralPath $profilePolicy -Raw) -match 'absolute path and exact version' -and
        (Get-Content -LiteralPath $profilePolicy -Raw) -match 'command-specific `--help`'
    )
    $profileText = Get-Content -LiteralPath $profilePolicy -Raw
    Assert-True 'Runtime capability discovery, recipe resolution, and invocation are separate stages' (
        $profileText -match 'Capability discovery' -and
        $profileText -match 'Recipe resolution' -and
        $profileText -match 'Invocation'
    )
    Assert-True 'Development runtime honors declared backend and blocks silent PostgreSQL fallback' (
        $profileText -match '(?is)purpose: implementation.*purpose: development' -and
        $profileText -match '(?is)never\s+substitute PostgreSQL' -and
        (Get-Content -LiteralPath (Join-Path $ScriptDir 'scripts/mxcli_runtime_recipe.py') -Raw) -match 'PROJECT_BACKEND_UNAVAILABLE'
    )
    Assert-True 'External run-local examples cannot replace the C1 recipe or implicit DB identity' (
        $profileText -match '(?is)External mxcli skill examples.*not C1 recipes' -and
        $profileText -match '(?is)identity must come from `local_runtime\.db_name` or an explicit,\s+authorized session override.*C1 emits it using the exact option' -and
        (Get-Content -LiteralPath (Join-Path $ScriptDir '.mxagile/policies/development-runtime.md') -Raw) -match 'Do not copy its sample start command as argv'
    )
    $composerText = Get-Content -LiteralPath $RecipeComposer -Raw
    Assert-True 'Company Layer has no implicit runtime-default scan or guessed source' (
        $profileText -match 'current Company Layer contract does not define a machine-readable runtime-default schema' -and
        $composerText -notmatch '\.mxagile[\\/]layers'
    )
    Assert-True 'Generic runtime policy delegates exact syntax to resolved help, not a fixed Example Project argv' (
        $profileText -match 'help output from the resolved binary is the authority' -and
        $profileText -match 'Do not copy backend options or syntax into consumer-specific instructions' -and
        $profileText -notmatch '--local --detach --db-type hsqldb.*--dbname default'
    )
    Assert-True 'Consumers must execute the complete recipe argument array unchanged' (
        $profileText -match "recipe's argument array is the sole invocation authority" -and
        $profileText -match '(?s)execute the\s+resolved executable and arguments exactly'
    )
    Assert-True 'Post-launch backend and identifier mismatch invalidates fixture/login diagnosis' (
        $profileText -match 'RUNTIME_RECIPE_MISMATCH' -and
        $profileText -match 'invalidate downstream fixture/login diagnosis'
    )
    Assert-True 'Runtime failure layers distinguish capability, fixture, identity, and authentication' (
        $profileText -match 'LOCAL_RUNTIME_CAPABILITY_UNAVAILABLE' -and
        $profileText -match 'FIXTURE_BLOCKED' -and
        $profileText -match 'TEST_IDENTITY_BLOCKED' -and
        $profileText -match 'AUTHENTICATION_BLOCKED'
    )
    Assert-True 'PostgreSQL credentials cannot preempt a suitable local route' (
        $profileText -match 'MUST NOT trigger a credential request' -and
        $profileText -match '(?s)suitable local routes.*considered'
    )
    $conflictText = Get-Content -LiteralPath $conflictPolicy -Raw
    Assert-True 'Unsupported syntax blocks instead of switching to a PATH binary' (
        $conflictText -match 'TOOL_CAPABILITY_GAP' -and
        $conflictText -match 'Do not substitute another PATH binary'
    )
    Assert-True 'Concord skills require current-session capability evidence' (
        $conflictText -match 'Concord / MCP' -and
        $conflictText -match 'active-session capability probe'
    )

    $generatedUiAgent = Join-Path $ScriptDir '.claude/agents/mxagile-ui-agent.md'
    $generatedAcceptanceAgent = Join-Path $ScriptDir '.claude/agents/mxagile-acceptance-agent.md'
    $generatedQualityGate = Join-Path $ScriptDir '.claude/skills/mxagile-quality-gate/SKILL.md'
    $generatedTestSkill = Join-Path $ScriptDir '.claude/skills/mxagile-test-generate/SKILL.md'
    $generatedSystemCheck = Join-Path $ScriptDir '.claude/skills/mxagile-system-check/SKILL.md'
    $generatedVisualSkill = Join-Path $ScriptDir '.claude/skills/mxagile-visual-verification/SKILL.md'
    Assert-True 'UI projection routes through project tool and identity contracts' (
        (Get-Content -LiteralPath $generatedUiAgent -Raw) -match 'tool-instruction-conflict\.md' -and
        (Get-Content -LiteralPath $generatedUiAgent -Raw) -match 'test-identity-lifecycle\.md'
    )
    Assert-True 'Generated UI and Acceptance agents consume the central resolved runtime recipe' (
        (Get-Content -LiteralPath $generatedUiAgent -Raw) -match 'resolved_runtime_recipe' -and
        (Get-Content -LiteralPath $generatedAcceptanceAgent -Raw) -match 'resolved_runtime_recipe'
    )
    Assert-True 'Acceptance projection routes through the tool conflict contract' (
        (Get-Content -LiteralPath $generatedAcceptanceAgent -Raw) -match 'tool-instruction-conflict\.md'
    )
    Assert-True 'Quality-gate and test-generation skills receive the resolver contract' (
        (Get-Content -LiteralPath $generatedQualityGate -Raw) -match 'tool-instruction-conflict\.md' -and
        (Get-Content -LiteralPath $generatedTestSkill -Raw) -match 'local-runtime-profile\.md'
    )
    Assert-True 'Quality gate resolves backend and database identity before runtime start' (
        (Get-Content -LiteralPath $generatedQualityGate -Raw) -match 'Runtime-/Backend-Pfad' -and
        (Get-Content -LiteralPath $generatedQualityGate -Raw) -match 'Backend' -and
        (Get-Content -LiteralPath $generatedQualityGate -Raw) -match 'db_name'
    )
    Assert-True 'System-check version probe uses the resolved absolute binary' (
        (Get-Content -LiteralPath $generatedSystemCheck -Raw) -match '\$mxcliPath --version' -and
        (Get-Content -LiteralPath $generatedSystemCheck -Raw) -match 'tool-instruction-conflict\.md'
    )
    Assert-True 'Generated UI agent requires fresh-full whole-screen runtime reconciliation' (
        (Get-Content -LiteralPath $generatedUiAgent -Raw) -match 'Fresh-Full-Abgleich' -and
        (Get-Content -LiteralPath $generatedUiAgent -Raw) -match 'Whole-Screen'
    )
    Assert-True 'Generated UI agent binds immutable comparison identity and capture provenance' (
        (Get-Content -LiteralPath $generatedUiAgent -Raw) -match 'Immutable Comparison Identity' -and
        (Get-Content -LiteralPath $generatedUiAgent -Raw) -match 'capture_id'
    )
    Assert-True 'Generated visual skill routes to canonical URL/origin contract' (
        (Get-Content -LiteralPath $generatedVisualSkill -Raw) -match 'Canonical Browser Target' -and
        (Get-Content -LiteralPath $generatedVisualSkill -Raw) -match 'allowedOrigins' -and
        (Get-Content -LiteralPath $generatedVisualSkill -Raw) -match 'shared `capture_id`'
    )

    if (-not $ContractOnly) {
        & python -m unittest discover -s $TestsDir -p test_runtime_recipe.py
        Assert-True 'C1 recipe composer synthetic behavior suite passes' ($LASTEXITCODE -eq 0)
    } else {
        Write-Host 'SKIP: previously verified C1 recipe behavior suite; contract-only rerun.'
    }
} finally {
    $env:PATH = $previousPath
    $tempRootFull = [System.IO.Path]::GetFullPath($tempRoot)
    $tempParentFull = [System.IO.Path]::GetFullPath([System.IO.Path]::GetTempPath())
    $pathSeparators = [char[]]@([System.IO.Path]::DirectorySeparatorChar, [System.IO.Path]::AltDirectorySeparatorChar)
    $expectedParent = $tempParentFull.TrimEnd($pathSeparators)
    $actualParent = [System.IO.Path]::GetDirectoryName($tempRootFull).TrimEnd($pathSeparators)
    $tempLeaf = [System.IO.Path]::GetFileName($tempRootFull)

    if (-not $actualParent.Equals($expectedParent, [System.StringComparison]::OrdinalIgnoreCase) -or
        $tempLeaf -notmatch '^mxagile-mxcli-resolution-[0-9a-f]{32}$') {
        throw "Refusing to clean an unexpected resolver-test temp path: $tempRootFull"
    }

    $cleanupAttempts = 3
    $cleanupSucceeded = $false
    $cleanupError = $null
    for ($attempt = 1; $attempt -le $cleanupAttempts; $attempt++) {
        try {
            if (Test-Path -LiteralPath $tempRootFull -PathType Container) {
                Remove-Item -LiteralPath $tempRootFull -Recurse -Force -ErrorAction Stop
            }
            $cleanupSucceeded = -not (Test-Path -LiteralPath $tempRootFull)
            if ($cleanupSucceeded) { break }
            $cleanupError = 'The suite-owned temp root still exists after removal.'
        } catch {
            $cleanupError = $_.Exception.Message
        }

        if ($attempt -lt $cleanupAttempts) {
            Start-Sleep -Milliseconds (100 * $attempt)
        }
    }

    if (-not $cleanupSucceeded -and (Test-Path -LiteralPath $tempRootFull -PathType Container)) {
        try {
            $remainingEntries = @(Get-ChildItem -LiteralPath $tempRootFull -Force -Recurse -ErrorAction Stop)
        } catch {
            throw "Could not verify resolver-test temp contents after $cleanupAttempts cleanup attempts: $($_.Exception.Message)"
        }

        if ($remainingEntries.Count -gt 0) {
            $remainingPaths = ($remainingEntries | Select-Object -First 5 -ExpandProperty FullName) -join ', '
            throw "Resolver-test cleanup left relevant artifacts after $cleanupAttempts attempts: $remainingPaths. Last cleanup error: $cleanupError"
        }

        Write-Warning "The suite-owned GUID temp root remains empty after $cleanupAttempts cleanup attempts; no test artifacts remain: $tempRootFull"
    }
}

Write-Host "RESULTS: $passCount passed, $failCount failed"
if ($failCount -gt 0) { exit 1 }