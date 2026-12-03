"""Real Windows Replace; exact injected HRESULTs are test-only, not native attribution."""
import hashlib
import json
from pathlib import Path
import subprocess

from test_control_plane_guard import GuardFixture, ROOT, _git


class AtomicReplaceTests(GuardFixture):
    def setUp(self):
        super().setUp()
        self.write('user.txt', 'user baseline\n')
        _git(self.root, 'add', 'user.txt')
        _git(self.root, 'commit', '-qm', 'own test baseline')
        self.write('.mxagile/state/runs/fixture-receipt.json', '{"id":"original"}')

    def run_replace(self, failures=1, hresult='0x80070497', action='', setup=''):
        source = self.write('.concord/replacement.tmp', 'replacement\n')
        target = self.write('.concord/replace-target.yaml', 'original\n')
        evidence = self.root / '.concord/attempts.jsonl'
        script = self.write('.concord/probe.ps1', f'''
$ErrorActionPreference = 'Stop'
. '{str(ROOT / 'scripts' / 'MxAgileAtomicReplace.ps1')}'
Add-Type @'
using System.IO;
public sealed class ExactReplaceTestException : IOException {{
 public ExactReplaceTestException(uint code) {{ HResult = unchecked((int)code); }}
}}
'@
$root = '{self.root}'
$source = '{source}'
$target = '{target}'
$script:attempts = 0
{setup}
function Invoke-MxAgileReplaceNative {{
 param([string]$Source, [string]$Target)
 $script:attempts++
 if ($script:attempts -le {failures}) {{
  if ($script:attempts -eq 1) {{ {action} }}
  throw [ExactReplaceTestException]::new([uint32]{hresult}L)
 }}
 [IO.File]::Replace($Source, $Target, [NullString]::Value)
}}
$lock = Enter-MxAgileEpochPublishLock $root
$success = $false
$message = ''
try {{
 Invoke-MxAgileAtomicReplace -Source $source -Target $target -Witness {{ Get-MxAgileLifecycleReplaceWitness -Root $root -Identity 'CF-test/phase' }} -EvidencePath '{evidence}'
 $success = $true
}} catch {{ $message = $_.Exception.Message }} finally {{ $lock.Dispose() }}
@{{ success = $success; message = $message; attempts = $script:attempts; target = [IO.File]::ReadAllText($target); source_exists = [IO.File]::Exists($source) }} | ConvertTo-Json -Compress
''')
        result = subprocess.run(['pwsh', '-NoProfile', '-File', str(script)], capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        outcome = json.loads(result.stdout.splitlines()[-1])
        records = [json.loads(line) for line in evidence.read_text().splitlines()] if evidence.exists() else []
        self.assertEqual(sum(r['outcome'] == 'STARTED' for r in records), outcome['attempts'])
        self.assertTrue(all(r['attempt'] <= 3 and r['max_attempts'] == 3 for r in records))
        if outcome['success']:
            self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest().upper(), records[0]['source']['sha256'])
        elif 'LiteralPath $Target' not in action:
            self.assertEqual(hashlib.sha256(target.read_bytes()).hexdigest().upper(), records[0]['target']['sha256'])
        self.assertEqual(_git(self.root, 'rev-list', '--count', 'HEAD'), '3' if 'commit --allow-empty' in action else '2')
        self.assertNotIn('done', (self.root / 'planning/lifecycle/process-state.yaml').read_text())
        return outcome, records

    def test_missing_parent_is_an_absent_tracked_witness(self):
        missing = self.write('retired/old.yaml', 'retired tracked bytes\n')
        _git(self.root, 'add', 'retired/old.yaml')
        missing.unlink()
        missing.parent.rmdir()
        setup = f'''
$absent = Get-MxAgileReplaceFileWitness '{missing}'
if ($absent.exists -ne $false -or $absent.Count -ne 2 -or $absent.path -ne '{missing}') {{ throw 'Absent file witness changed shape.' }}
$bound = Get-MxAgileLifecycleReplaceWitness -Root $root -Identity 'missing-parent'
$tracked = $bound['tracked:retired/old.yaml'] | ConvertFrom-Json
if ($tracked.exists -ne $false -or $tracked.path -ne '{missing}') {{ throw 'Tracked absence was not bound.' }}
'''
        result, records = self.run_replace(0, setup=setup)
        self.assertTrue(result['success'], result['message'])
        self.assertEqual(records[-1]['outcome'], 'REPLACED')
        self.assertFalse(missing.exists())
        self.assertFalse(missing.parent.exists())

    def test_absent_tracked_file_creation_blocks_retry(self):
        missing = self.write('retired/old.yaml', 'retired tracked bytes\n')
        _git(self.root, 'add', 'retired/old.yaml')
        missing.unlink()
        missing.parent.rmdir()
        action = f"[IO.Directory]::CreateDirectory('{missing.parent}') | Out-Null; [IO.File]::WriteAllText('{missing}', 'concurrent creation')"
        result, records = self.run_replace(1, action=action)
        self.assertFalse(result['success'])
        self.assertEqual(result['attempts'], 1)
        self.assertIn('ATOMIC_REPLACE_WITNESS_DRIFT:tracked:retired/old.yaml', result['message'])
        self.assertEqual(records[-1]['outcome'], 'DRIFT_NO_RETRY')
        self.assertEqual(missing.read_text(), 'concurrent creation')

    def test_missing_descendant_does_not_hide_reparse_ancestor(self):
        directory = self.root / 'physical'
        directory.mkdir()
        junction = self.root / 'junction'
        script = self.write('.concord/reparse.ps1', f'''
$ErrorActionPreference = 'Stop'
. '{ROOT / 'scripts' / 'MxAgileAtomicReplace.ps1'}'
New-Item -ItemType Junction -Path '{junction}' -Target '{directory}' | Out-Null
try {{
 $rejected = $false
 try {{ Get-MxAgileReplaceFileWitness '{junction / 'missing' / 'leaf.yaml'}' | Out-Null }}
 catch {{ $rejected = $_.Exception.Message -eq 'ATOMIC_REPLACE_REPARSE_PATH' }}
 if (-not $rejected) {{ throw 'Real reparse ancestor was not rejected.' }}
}} finally {{ Remove-Item -LiteralPath '{junction}' -Force }}
''')
        result = subprocess.run(['pwsh', '-NoProfile', '-File', str(script)], capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_attribute_permission_and_io_errors_are_not_absence(self):
        for expression in ('[IO.File]::GetAttributes($parent.FullName)', '[IO.File]::GetAttributes($full)'):
            for exception_type in ('UnauthorizedAccessException', 'IO.IOException'):
                with self.subTest(expression=expression, exception_type=exception_type):
                    script = self.write('.concord/read-failure.ps1', f'''
$ErrorActionPreference = 'Stop'
. '{ROOT / 'scripts' / 'MxAgileAtomicReplace.ps1'}'
$body = ${{function:Get-MxAgileReplaceFileWitness}}.ToString()
$injected = $body.Replace('{expression}', "(& {{ throw [System.{exception_type}]::new('attribute-read-failure') }})")
if ($injected -eq $body) {{ throw 'Attribute read injection did not bind.' }}
$rejected = $false
try {{ & ([ScriptBlock]::Create($injected)) '{self.root / 'user.txt'}' | Out-Null }}
catch {{
 $leaf = $_.Exception
 while ($leaf.InnerException) {{ $leaf = $leaf.InnerException }}
 $rejected = $leaf -is [System.{exception_type}] -and $leaf.Message -eq 'attribute-read-failure'
}}
if (-not $rejected) {{ throw 'Unreadable state became an absent witness or changed error class.' }}
''')
                    result = subprocess.run(['pwsh', '-NoProfile', '-File', str(script)], capture_output=True, text=True, timeout=45)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_1175_then_success(self):
        result, records = self.run_replace(1)
        self.assertTrue(result['success'], result['message'])
        self.assertEqual(result['attempts'], 2)
        self.assertEqual(result['target'].splitlines(), ['replacement'])
        self.assertFalse(result['source_exists'])
        self.assertEqual(records[-1]['outcome'], 'REPLACED')
        self.assertEqual(records[1]['hresult'], '0x80070497')

    def test_b_two_1175_then_success(self):
        result, records = self.run_replace(2)
        self.assertTrue(result['success'], result['message'])
        self.assertEqual(result['attempts'], 3)
        self.assertEqual(records[-1]['outcome'], 'REPLACED')

    def test_c_three_1175_fail_closed(self):
        result, records = self.run_replace(3)
        self.assertFalse(result['success'])
        self.assertEqual(result['attempts'], 3)
        self.assertEqual(result['target'].splitlines(), ['original'])
        self.assertTrue(result['source_exists'])
        self.assertEqual(records[-1]['outcome'], 'FAILED_CLOSED')

    def test_d_other_errors_never_retry(self):
        for code in ('0x80070020', '0x80070005', '0x80070002', '0x80070057', '0x80131620', '0x80070498'):
            with self.subTest(code=code):
                evidence = self.root / '.concord/attempts.jsonl'
                if evidence.exists(): evidence.unlink()
                result, records = self.run_replace(1, code)
                self.assertFalse(result['success'])
                self.assertEqual(result['attempts'], 1)
                self.assertEqual(records[-1]['outcome'], 'FAILED_CLOSED')
                self.assertEqual(records[-1]['hresult'], code.upper().replace('0X', '0x'))

    def assert_drift(self, action, reason):
        result, records = self.run_replace(1, action=action)
        self.assertFalse(result['success'])
        self.assertEqual(result['attempts'], 1)
        self.assertIn(reason, result['message'])
        self.assertEqual(records[-1]['outcome'], 'DRIFT_NO_RETRY')
        return result

    def test_e_head_drift(self):
        result, _ = self.run_replace(1, action="& git -C $root commit --allow-empty -qm 'own drift'")
        self.assertFalse(result['success'])
        self.assertEqual(result['attempts'], 1)
        self.assertIn('HEAD', result['message'])

    def test_f_epoch_drift(self):
        self.assert_drift("Add-Content -LiteralPath (Join-Path $root '.concord/context-epoch.yaml') -Value '# own drift'", 'epoch')

    def test_g_receipt_drift(self):
        self.assert_drift("Set-Content -LiteralPath (Join-Path $root '.mxagile/state/runs/fixture-receipt.json') -Value '{\"id\":\"drift\"}'", 'fixture-receipt.json')

    def test_h_user_work_drift(self):
        self.assert_drift("Set-Content -LiteralPath (Join-Path $root 'user.txt') -Value 'preserved user drift'", 'tracked:user.txt')
        self.assertEqual((self.root / 'user.txt').read_text().strip(), 'preserved user drift')

    def test_source_drift_no_retry(self):
        self.assert_drift("Add-Content -LiteralPath $Source -Value 'own source drift'", 'SOURCE_DRIFT')

    def test_target_drift_no_retry(self):
        result = self.assert_drift("Add-Content -LiteralPath $Target -Value 'own target drift'", 'TARGET_DRIFT')
        self.assertIn('own target drift', result['target'])

    def test_metadata_note_witness_drift(self):
        self.assert_drift("& git -C $root notes --ref=mx_metadata add -m 'own note drift' HEAD", 'notes')

    def test_case_only_identity_and_note_drift_no_retry(self):
        for field in ('identity', 'notes'):
            with self.subTest(field=field):
                evidence = self.root / '.concord/attempts.jsonl'
                if evidence.exists(): evidence.unlink()
                setup = f'''
$script:readLifecycleWitness = ${{function:Get-MxAgileLifecycleReplaceWitness}}
function Get-MxAgileLifecycleReplaceWitness {{
 param($Root, $Identity)
 $value = & $script:readLifecycleWitness -Root $Root -Identity $Identity
 $value['{field}'] = $(if ($script:attempts -eq 0) {{ 'CASE_BOUND_VALUE' }} else {{ 'case_bound_value' }})
 return $value
}}
'''
                result, records = self.run_replace(1, setup=setup)
                self.assertFalse(result['success'])
                self.assertEqual(result['attempts'], 1)
                self.assertIn('ATOMIC_REPLACE_WITNESS_DRIFT:' + field, result['message'])
                self.assertEqual(records[-1]['outcome'], 'DRIFT_NO_RETRY')
                self.assertTrue(result['source_exists'])

    def test_lifecycle_drift_no_retry(self):
        self.assert_drift("Add-Content -LiteralPath (Join-Path $root 'planning/lifecycle/process-state.yaml') -Value '# own lifecycle drift'", 'planning/lifecycle/process-state.yaml')

    def test_file_witness_key_order_is_not_drift(self):
        setup = '''
$script:readFileWitness = ${function:Get-MxAgileReplaceFileWitness}
function Get-MxAgileReplaceFileWitness {
 param([string]$Path)
 $value = & $script:readFileWitness $Path
 if ($script:attempts -gt 0 -and $Path -eq $source) {
  $reordered = [ordered]@{}
  foreach ($key in ($value.Keys | Sort-Object -Descending)) { $reordered[$key] = $value[$key] }
  return $reordered
 }
 return $value
}
'''
        result, _ = self.run_replace(1, setup=setup)
        self.assertTrue(result['success'], result['message'])
        self.assertEqual(result['attempts'], 2)

    def test_unobservable_head_disallows_retry(self):
        setup = "function Get-MxAgileLifecycleReplaceWitness { param($Root,$Identity); return [ordered]@{identity=$Identity;retry_authorized=$false} }"
        result, records = self.run_replace(1, setup=setup)
        self.assertFalse(result['success'])
        self.assertEqual(result['attempts'], 1)
        self.assertEqual(records[-1]['outcome'], 'FAILED_CLOSED')

    def test_missing_retry_witness_disallows_retry(self):
        setup = "function Get-MxAgileLifecycleReplaceWitness { param($Root,$Identity); return [ordered]@{identity=$Identity} }"
        result, records = self.run_replace(1, setup=setup)
        self.assertFalse(result['success'])
        self.assertEqual(result['attempts'], 1)
        self.assertEqual(records[-1]['outcome'], 'FAILED_CLOSED')

    def test_leaf_security_normalization_does_not_ignore_rights_or_protection(self):
        script = self.write('.concord/security.ps1', f'''
. '{ROOT / 'scripts' / 'MxAgileAtomicReplace.ps1'}'
$before = 'O:SYG:BAD:(A;ID;FA;;;SY)'
$baseline = ConvertTo-MxAgileLeafSecurityWitness $before
if ($baseline -ne (ConvertTo-MxAgileLeafSecurityWitness 'O:SYG:BAD:AI(A;ID;FA;;;SY)')) {{ throw 'AI bookkeeping incorrectly changes witness' }}
foreach ($changed in @('O:BAG:BAD:(A;ID;FA;;;SY)', 'O:SYG:SYD:(A;ID;FA;;;SY)', 'O:SYG:BAD:P(A;ID;FA;;;SY)', 'O:SYG:BAD:AR(A;ID;FA;;;SY)', 'O:SYG:BAD:(A;ID;FR;;;SY)', 'O:SYG:BAD:(D;ID;FA;;;SY)')) {{
 if ($baseline -eq (ConvertTo-MxAgileLeafSecurityWitness $changed)) {{ throw 'Security drift was normalized away' }}
}}
''')
        result = subprocess.run(['pwsh', '-NoProfile', '-File', str(script)], capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_global_publish_lock_excludes_other_process(self):
        script = self.write('.concord/lock.ps1', f'''
. '{ROOT / 'scripts' / 'MxAgileAtomicReplace.ps1'}'
$lock = Enter-MxAgileEpochPublishLock '{self.root}'
try {{
 $child = @'
. '{ROOT / 'scripts' / 'MxAgileAtomicReplace.ps1'}'; try {{ $handle = Enter-MxAgileEpochPublishLock '{self.root}'; $handle.Dispose(); exit 0 }} catch {{ exit 19 }}
'@
 & pwsh -NoProfile -Command $child
 if ($LASTEXITCODE -ne 19) {{ throw 'Concurrent publisher was not excluded' }}
}} finally {{ $lock.Dispose() }}
$next = Enter-MxAgileEpochPublishLock '{self.root}'
$next.Dispose()
''')
        result = subprocess.run(['pwsh', '-NoProfile', '-File', str(script)], capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
