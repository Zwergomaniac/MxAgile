$ErrorActionPreference = 'Stop'
$previous = $env:PYTHONDONTWRITEBYTECODE
try {
    $env:PYTHONDONTWRITEBYTECODE = '1'
    & python -B -m unittest discover -s $PSScriptRoot -p test_doctor_bounded_repair.py
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & python -B -m unittest discover -s $PSScriptRoot -p test_invalid_reference_repair.py
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & python -B -m unittest discover -s $PSScriptRoot -p test_diagnostic_resolution_repair.py
    exit $LASTEXITCODE
} finally {
    $env:PYTHONDONTWRITEBYTECODE = $previous
}
