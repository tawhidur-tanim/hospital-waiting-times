# Builds the database, loads every month in the data folder and runs the checks. Uses your Windows login.
# With -ForecastOnly it just loads a new forecast into the database you have.
param([string]$Server = 'localhost', [switch]$ForecastOnly)
$ErrorActionPreference = 'Stop'
$env:DataFolder = Join-Path $PSScriptRoot 'data'   # the SQL files read these three as $(DataFolder) and so on
$env:TestFolder = Join-Path $PSScriptRoot 'tests\files'
$env:ForecastFile = Join-Path $PSScriptRoot 'forecast\output\forecast.csv'

$scripts = foreach ($folder in 'sql', 'tests') { Get-ChildItem (Join-Path $PSScriptRoot $folder) -Filter *.sql | Sort-Object Name }
if ($ForecastOnly) { $scripts = $scripts | Where-Object Name -eq '06_power_bi.sql' }
foreach ($script in $scripts) {
    Write-Host "== $($script.Name)"
    sqlcmd -S $Server -E -C -I -b -W -i $script.FullName
    if ($LASTEXITCODE -ne 0) { throw "$($script.Name) failed." }
}
