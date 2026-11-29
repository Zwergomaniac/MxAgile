$ErrorActionPreference = 'Stop'
& python -u -m unittest discover -s $PSScriptRoot -p 'test_reality_resource_ownership.py' -v
exit $LASTEXITCODE
