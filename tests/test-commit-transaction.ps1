$ErrorActionPreference = 'Stop'
& python -u -m unittest discover -s $PSScriptRoot -p 'test_commit_transaction.py' -v
exit $LASTEXITCODE
