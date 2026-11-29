$ErrorActionPreference = 'Stop'
& python -u -m unittest discover -s $PSScriptRoot -p 'test_reality_tooling.py' -v
exit $LASTEXITCODE
