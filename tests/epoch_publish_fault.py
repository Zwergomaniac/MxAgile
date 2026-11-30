"""Test-only one-shot fault at the canonical Epoch publish, outside the project tree."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import uuid
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


class EpochPublishFault:
    def __init__(self, root: Path, identifier: str, phase: str = 'verifying', *, native_plan=None, crash_after_1175=False):
        self._assert_fixture(root)
        self._temporary = tempfile.TemporaryDirectory(prefix='mxagile-epoch-publish-fault-')
        self.directory = Path(self._temporary.name)
        self.root = root.resolve()
        self.identifier = identifier
        self.phase = phase
        self.trace = self.directory / 'publish.jsonl'
        self.marker = self.directory / 'fail-once'
        self.marker.write_text('test-only one-shot publish fault')
        self.script = self.directory / 'Write-MxAgileEpochCheckpoint.ps1'
        source = ROOT / 'scripts' / self.script.name
        text = source.read_text(encoding='utf-8-sig')
        # The copy changes only the injected boundary; all supporting production
        # scripts and all subsequent native publish calls remain canonical.
        text = text.replace('$PSScriptRoot', self._literal(source.parent))
        anchor = '    if (Test-Path -LiteralPath $targetPath) {\n        Invoke-MxAgileAtomicReplace -Source $tmpPath -Target $targetPath -Witness $replaceWitness -EvidencePath (Join-Path $attemptDirectory "$attemptId-epoch.jsonl")'
        if text.count(anchor) != 1:
            raise AssertionError('Canonical Epoch publish boundary changed')
        injection = '\n'.join([
            f'    if ($FinalizationId -eq {self._literal(identifier)}) {{',
            f'        $testTrace = {self._literal(self.trace)}',
            '        $testPublish = @{ phase = $CurrentPhase; source = $tmpPath; target = $targetPath;',
            '            before_sha256 = (Get-FileHash -LiteralPath $targetPath -Algorithm SHA256).Hash.ToLowerInvariant();',
            '            planned_sha256 = (Get-FileHash -LiteralPath $tmpPath -Algorithm SHA256).Hash.ToLowerInvariant() }',
            '        [System.IO.File]::AppendAllText($testTrace, (($testPublish | ConvertTo-Json -Compress) + [Environment]::NewLine), [Text.UTF8Encoding]::new($false))',
            f'        if ($CurrentPhase -eq {self._literal(phase)} -and (Test-Path -LiteralPath {self._literal(self.marker)})) {{',
            f'            Remove-Item -LiteralPath {self._literal(self.marker)}',
            "            throw [System.IO.IOException]::new('TEST_ONLY_ATOMIC_EPOCH_PUBLISH_FAILED')",
            '        }',
            '    }',
        ])
        text = text.replace(anchor, injection + '\n' + anchor)
        if native_plan is not None:
            self.marker.unlink()
            helper = self.directory / 'MxAgileAtomicReplace.ps1'
            helper_text = (ROOT / 'scripts' / helper.name).read_text(encoding='utf-8-sig')
            native_anchor = '    [System.IO.File]::Replace($Source, $Target, [NullString]::Value)'
            if helper_text.count(native_anchor) != 1:
                raise AssertionError('Shared native Replace boundary changed')
            limits = '@{' + '; '.join(self._literal(k) + ' = ' + str(int(v)) for k, v in native_plan.items()) + '}'
            counter = self._literal(self.directory / 'native-counts.json')
            native_trace = self._literal(self.directory / 'native-replace.jsonl')
            body = '\n'.join([
                '    $kind = if ([IO.Path]::GetFileName($Target) -like "checkpoint-*.json") { "receipt" } else { "epoch" }',
                '    $key = $CurrentPhase + ":" + $kind',
                f'    $limits = {limits}',
                '    $counts = @{}',
                f'    if (Test-Path -LiteralPath {counter}) {{ $counts = Get-Content -LiteralPath {counter} -Raw | ConvertFrom-Json -AsHashtable }}',
                '    if (-not $counts.ContainsKey($key)) { $counts[$key] = 0 }',
                '    $counts[$key]++',
                f'    [IO.File]::WriteAllText({counter}, ($counts | ConvertTo-Json -Compress))',
                f'    [IO.File]::AppendAllText({native_trace}, ((@{{ key = $key; attempt = $counts[$key]; source = $Source; target = $Target }} | ConvertTo-Json -Compress) + [Environment]::NewLine))',
                '    if ($limits.ContainsKey($key) -and $counts[$key] -le $limits[$key]) {',
                '        if (-not ("ExactEpochReplaceFault" -as [type])) {',
                '            Add-Type "public sealed class ExactEpochReplaceFault : System.IO.IOException { public ExactEpochReplaceFault() : base(\"TEST_ONLY_EXACT_1175\") { HResult = unchecked((int)0x80070497); } }"',
                '        }',
                '        throw [ExactEpochReplaceFault]::new()',
                '    }',
                native_anchor,
            ])
            # Use a single-quoted here-string for C# so PowerShell cannot consume its quotes.
            body = body.replace('Add-Type "public sealed class ExactEpochReplaceFault : System.IO.IOException { public ExactEpochReplaceFault() : base("TEST_ONLY_EXACT_1175") { HResult = unchecked((int)0x80070497); } }"',
                                "Add-Type 'public sealed class ExactEpochReplaceFault : System.IO.IOException { public ExactEpochReplaceFault() : base(\"TEST_ONLY_EXACT_1175\") { HResult = unchecked((int)0x80070497); } }'")
            helper_text = helper_text.replace(native_anchor, body)
            if crash_after_1175:
                crash = self.directory / 'crash-once'
                crash.write_text('own test process boundary')
                sleep = '                Start-Sleep -Milliseconds (20 * ($attempt - 1))'
                if helper_text.count(sleep) != 1:
                    raise AssertionError('Shared bounded backoff boundary changed')
                helper_text = helper_text.replace(sleep, f'                if (Test-Path -LiteralPath {self._literal(crash)}) {{ Remove-Item -LiteralPath {self._literal(crash)}; exit 77 }}\n' + sleep)
            helper.write_text(helper_text, encoding='utf-8')
            text = text.replace("$atomicReplaceHelper = Join-Path " + self._literal(source.parent) + " 'MxAgileAtomicReplace.ps1'", '$atomicReplaceHelper = ' + self._literal(helper))
        self.script.write_text(text, encoding='utf-8')
        (self.directory / 'probe.json').write_text(json.dumps({
            'root': str(self.root), 'identifier': identifier, 'phase': phase,
        }), encoding='utf-8')
        self.native_results = []

    @staticmethod
    def _assert_fixture(root):
        root = Path(root).resolve()
        if root.parent != Path(tempfile.gettempdir()).resolve() or not root.name.startswith('mxagile-cp-'):
            raise ValueError('Publish fault injection requires an own disposable CF fixture')

    @staticmethod
    def _literal(value) -> str:
        return "('" + str(value).replace("'", "''") + "')"

    @classmethod
    def attach(cls, directory: Path):
        """Attach a fresh process to the same persisted, already consumed fault."""
        result = cls.__new__(cls)
        result._temporary = None
        result.directory = directory.resolve()
        config = json.loads((result.directory / 'probe.json').read_text())
        result.root = Path(config['root'])
        cls._assert_fixture(result.root)
        result.identifier, result.phase = config['identifier'], config['phase']
        result.trace = result.directory / 'publish.jsonl'
        result.marker = result.directory / 'fail-once'
        result.script = result.directory / 'Write-MxAgileEpochCheckpoint.ps1'
        result.native_results = []
        return result

    def __enter__(self):
        self._run = subprocess.run
        self._patch = mock.patch.object(subprocess, 'run', new=self._observe)
        self._patch.start()
        return self

    def __exit__(self, *error):
        self._patch.stop()

    def _observe(self, *args, **kwargs):
        command = args[0] if args else kwargs.get('args')
        selected = isinstance(command, (list, tuple)) and '-FinalizationId' in command
        if selected:
            selected = (str(command[command.index('-FinalizationId') + 1]) == self.identifier
                        and '-ProjectRoot' in command
                        and Path(command[command.index('-ProjectRoot') + 1]).resolve() == self.root
                        and any(Path(str(part)).name == self.script.name for part in command))
        if not selected:
            return self._run(*args, **kwargs)
        routed = [str(self.script) if Path(str(part)).name == self.script.name else part for part in command]
        if args:
            args = (routed,) + args[1:]
        else:
            kwargs['args'] = routed
        result = self._run(*args, **kwargs)
        self.native_results.append({'phase': command[command.index('-CurrentPhase') + 1],
                                    'exit_code': result.returncode, 'stdout': result.stdout, 'stderr': result.stderr})
        # Preserve native output even if a later fixture cleanup runs. No retry,
        # expected-failure conversion or success substitution is performed.
        (self.directory / 'native-results.json').write_text(json.dumps(self.native_results, indent=2), encoding='utf-8')
        if result.returncode and 'TEST_ONLY_ATOMIC_EPOCH_PUBLISH_FAILED' not in (result.stderr or ''):
            base = Path(os.environ.get('MXAGILE_TEST_EVIDENCE_DIR', tempfile.gettempdir()))
            retained = base / ('mxagile-native-publish-evidence-' + uuid.uuid4().hex)
            shutil.copytree(self.directory, retained / 'fault-probe')
            for file in self.root.rglob('*'):
                if file.is_file() and file.suffix in {'.yaml', '.yml', '.json', '.jsonl'} and file.stat().st_size < 2_000_000:
                    target = retained / 'fixture' / file.relative_to(self.root)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(file, target)
            print('Native publish failure evidence retained before cleanup: ' + str(retained))
        return result

    def attempts(self) -> list[dict]:
        return [json.loads(line) for line in self.trace.read_text().splitlines()] if self.trace.exists() else []

    def cleanup(self):
        if self._temporary:
            from temp_cleanup import cleanup_temporary_directory
            cleanup_temporary_directory(self._temporary, expected_prefix='mxagile-epoch-publish-fault-')
