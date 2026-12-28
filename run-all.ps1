# Builds the database, loads every month in the data folder and runs the checks. Uses your Windows login.
# -Update keeps the database and loads only the files that are new or have changed.
# -ForecastOnly just loads a new forecast into the database you already have.
param([string]$Server = 'localhost', [switch]$Update, [switch]$ForecastOnly)
$ErrorActionPreference = 'Stop'
if ($Update -and $ForecastOnly) { throw 'Use -Update or -ForecastOnly, not both.' }
if (-not $ForecastOnly -and -not (Test-Path "$PSScriptRoot\data\20*.csv")) {
    throw 'No monthly files in the data folder. Run get-data.ps1 first.'
}

$env:DataFolder = Join-Path $PSScriptRoot 'data'   # sqlcmd fills in $(DataFolder) and so on from these
$env:TestFolder = Join-Path $PSScriptRoot 'tests\files'
$env:ForecastFile = Join-Path $PSScriptRoot 'forecast\output\forecast.csv'

$scripts = foreach ($folder in 'sql', 'tests') { Get-ChildItem (Join-Path $PSScriptRoot $folder) -Filter *.sql | Sort-Object Name }
if ($Update) { $scripts = $scripts | Where-Object Name -in '04_load_files.sql', '05_report.sql', '01_check_figures.sql' }
if ($ForecastOnly) { $scripts = $scripts | Where-Object Name -eq '06_power_bi.sql' }
foreach ($script in $scripts) {
    Write-Host "== $($script.Name)"
    sqlcmd -S $Server -E -C -I -b -W -i $script.FullName
    if ($LASTEXITCODE -ne 0) { throw "$($script.Name) failed." }
}
