$ErrorActionPreference = 'Stop'
& python -u -m unittest discover -s $PSScriptRoot -p 'test_atomic_replace.py' -v
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& python -u -m unittest discover -s $PSScriptRoot -p 'test_commit_transaction.py' -v
exit $LASTEXITCODE
