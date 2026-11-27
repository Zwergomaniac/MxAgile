$ErrorActionPreference = 'Stop'
& python -u -m unittest discover -s $PSScriptRoot -p 'test_execution_identity.py' -v
exit $LASTEXITCODE
