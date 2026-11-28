$ErrorActionPreference = 'Stop'
& python -B -m unittest discover -s $PSScriptRoot -p 'test_runtime_transition_recovery.py'
exit $LASTEXITCODE
