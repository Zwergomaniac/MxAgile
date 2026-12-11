# Shared native Replace boundary. Attempt evidence is diagnostic, never authority.
function Get-MxAgileLifecycleReplaceWitness {
    param([string]$Root, [string]$Identity)
    function Git-Witness {
        param([string[]]$Arguments)
        $result = & git -C $Root @Arguments
        if ($LASTEXITCODE -ne 0) { throw 'ATOMIC_REPLACE_GIT_WITNESS_UNAVAILABLE' }
        return ($result -join "`n")
    }
    try { $gitDir = Git-Witness @('rev-parse', '--absolute-git-dir') }
    catch { return [ordered]@{ identity = $Identity; retry_authorized = $false } }
    $witness = [ordered]@{ identity = $Identity; retry_authorized = $true; HEAD = (Git-Witness @('rev-parse', 'HEAD'));
        branch = (Git-Witness @('rev-parse', '--abbrev-ref', 'HEAD')); notes = (Git-Witness @('for-each-ref', '--format=%(refname):%(objectname)', 'refs/notes'));
        index = ((Get-MxAgileReplaceFileWitness (Join-Path $gitDir 'index')) | ConvertTo-Json -Compress) }
    $tracked = (Git-Witness @('ls-files', '-z')) -split "`0" | Where-Object { $_ }
    foreach ($path in ($tracked | Sort-Object)) {
        $witness['tracked:' + $path] = ((Get-MxAgileReplaceFileWitness (Join-Path $Root $path)) | ConvertTo-Json -Compress)
    }
    $witness['epoch'] = ((Get-MxAgileReplaceFileWitness (Join-Path $Root '.concord/context-epoch.yaml')) | ConvertTo-Json -Compress)
    foreach ($directory in @((Join-Path $Root 'planning'), (Join-Path $Root '.mxagile/state/runs'), (Join-Path $gitDir 'mxagile-commit-finalization'))) {
        if (-not (Test-Path -LiteralPath $directory)) { continue }
        foreach ($file in (Get-ChildItem -LiteralPath $directory -Recurse -File -Force | Sort-Object FullName)) {
            if ($file.Extension -notin @('.json', '.yaml', '.yml') -and $file.Name -notin @('HEAD', 'commondir', 'config.worktree', 'index')) { continue }
            $witness['state:' + $file.FullName] = ((Get-MxAgileReplaceFileWitness $file.FullName) | ConvertTo-Json -Compress)
        }
    }
    return $witness
}

function Enter-MxAgileEpochPublishLock {
    param([string]$Root)
    $path = Join-Path $Root '.concord/epoch-publish.lock'
    try { return [IO.File]::Open($path, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None) }
    catch { throw 'ATOMIC_REPLACE_PUBLISH_BUSY' }
}
function Get-MxAgileReplaceError {
    param([Exception]$Exception)
    $leaf = $Exception
    while ($leaf.InnerException -and ($leaf -is [System.Management.Automation.MethodInvocationException] -or $leaf -is [System.Reflection.TargetInvocationException])) { $leaf = $leaf.InnerException }
    $hresult = [uint32]([int64]$leaf.HResult -band 0xffffffffL)
    return [pscustomobject]@{ hresult = ('0x{0:X8}' -f $hresult); retryable = ($leaf -is [System.IO.IOException] -and $hresult -eq 0x80070497L) }
}

function ConvertTo-MxAgileLeafSecurityWitness {
    param([string]$Sddl)
    $descriptor = [Security.AccessControl.RawSecurityDescriptor]::new($Sddl)
    # On leaf files AI records inherited-ACE propagation, not changed rights.
    # Bind owner/group, ACEs, protection/request flags; never write an ACL.
    $descriptor.SetFlags($descriptor.ControlFlags -band (-bnot [Security.AccessControl.ControlFlags]::DiscretionaryAclAutoInherited))
    return $descriptor.GetSddlForm([Security.AccessControl.AccessControlSections]::All)
}

function Get-MxAgileReplaceFileWitness {
    param([string]$Path)
    $full = [IO.Path]::GetFullPath($Path)
    $parent = [IO.DirectoryInfo]::new([IO.Path]::GetDirectoryName($full))
    while ($parent) {
        try { $attributes = [IO.File]::GetAttributes($parent.FullName) }
        catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] {
            $parent = $parent.Parent
            continue
        }
        if (($attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'ATOMIC_REPLACE_REPARSE_PATH' }
        $parent = $parent.Parent
    }
    try { $attributes = [IO.File]::GetAttributes($full) }
    catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] { return @{ path = $full; exists = $false } }
    $file = Get-Item -LiteralPath $full -Force
    if (($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw 'ATOMIC_REPLACE_REPARSE_PATH' }
    # Get-Acl exists only on Windows; POSIX hosts bind mode/owner/group as the equivalent leaf security witness.
    $security = if ($IsWindows -or $PSVersionTable.PSEdition -eq 'Desktop') { ConvertTo-MxAgileLeafSecurityWitness (Get-Acl -LiteralPath $full).Sddl }
        else { 'posix:' + $file.UnixMode + ':' + $file.User + ':' + $file.Group }
    return [ordered]@{ path = $full; exists = $true; sha256 = (Get-FileHash -LiteralPath $full -Algorithm SHA256).Hash;
        readonly = [bool]($file.Attributes -band [IO.FileAttributes]::ReadOnly); acl = $security }
}

function Invoke-MxAgileReplaceNative {
    param([string]$Source, [string]$Target)
    [System.IO.File]::Replace($Source, $Target, [NullString]::Value)
}

function Invoke-MxAgileAtomicReplace {
    param([Parameter(Mandatory)][string]$Source, [Parameter(Mandatory)][string]$Target,
        [Parameter(Mandatory)][scriptblock]$Witness, [Parameter(Mandatory)][string]$EvidencePath)
    $sourceBefore = Get-MxAgileReplaceFileWitness $Source
    $targetBefore = Get-MxAgileReplaceFileWitness $Target
    if (-not $sourceBefore.exists -or -not $targetBefore.exists) { throw 'ATOMIC_REPLACE_FILE_MISSING' }
    $bound = & $Witness
    function Save-ReplaceAttempt {
        param($Attempt, $Outcome, $HResult = $null, $Detail = $null)
        $entry = @{ attempt = $Attempt; outcome = $Outcome; hresult = $HResult; detail = $Detail;
            identity = $bound['identity']; head = $bound['HEAD']; notes = $bound['notes'];
            source = $sourceBefore; target = $targetBefore; timestamp = [DateTimeOffset]::UtcNow.ToString('o'); max_attempts = 3 }
        [IO.File]::AppendAllText($EvidencePath, (($entry | ConvertTo-Json -Depth 12 -Compress) + [Environment]::NewLine), [Text.UTF8Encoding]::new($false))
    }
    for ($attempt = 1; $attempt -le 3; $attempt++) {
        if ($attempt -gt 1) {
            try {
                # Backoff is 20 ms then 40 ms; witnesses are rechecked after waiting.
                Start-Sleep -Milliseconds (20 * ($attempt - 1))
                foreach ($pair in @(@($Source, $sourceBefore, 'SOURCE'), @($Target, $targetBefore, 'TARGET'))) {
                    $current = Get-MxAgileReplaceFileWitness $pair[0]
                    foreach ($field in $pair[1].Keys) {
                        if ($current[$field] -cne $pair[1][$field]) {
                            throw ('ATOMIC_REPLACE_' + $pair[2] + '_DRIFT:' + $field + '; expected=' + $pair[1][$field] + '; observed=' + $current[$field])
                        }
                    }
                    if ($current.Count -ne $pair[1].Count) { throw ('ATOMIC_REPLACE_' + $pair[2] + '_DRIFT:fields') }
                }
                $currentBound = & $Witness
                foreach ($key in $bound.Keys) {
                    if ($bound[$key] -cne $currentBound[$key]) { throw ('ATOMIC_REPLACE_WITNESS_DRIFT:' + $key) }
                }
                if ($bound.Count -ne $currentBound.Count) { throw 'ATOMIC_REPLACE_WITNESS_IDENTITY_DRIFT' }
            } catch {
                Save-ReplaceAttempt $attempt 'DRIFT_NO_RETRY' $null $_.Exception.Message
                throw
            }
        }
        Save-ReplaceAttempt $attempt 'STARTED'
        try {
            Invoke-MxAgileReplaceNative $Source $Target
        } catch {
            $failure = Get-MxAgileReplaceError $_.Exception
            $canRetry = $failure.retryable -and $bound['retry_authorized'] -is [bool] -and $bound['retry_authorized'] -eq $true -and $bound['HEAD'] -match '^[a-f0-9]{40}$'
            Save-ReplaceAttempt $attempt $(if ($canRetry -and $attempt -lt 3) { '1175_RETRY_PENDING' } else { 'FAILED_CLOSED' }) $failure.hresult $_.Exception.Message
            if (-not $canRetry -or $attempt -eq 3) { throw }
            continue
        }
        Save-ReplaceAttempt $attempt 'REPLACED'
        return
    }
}
