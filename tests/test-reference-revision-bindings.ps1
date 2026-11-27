$ErrorActionPreference = 'Stop'
& python -B -u -m unittest discover -s $PSScriptRoot -p 'test_lifecycle_reality_contracts.py' -v
exit $LASTEXITCODE
