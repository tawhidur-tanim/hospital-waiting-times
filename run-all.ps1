# Builds the database, loads every month in the data folder and runs the checks. Uses your Windows login.
param([string]$Server = 'localhost')
$ErrorActionPreference = 'Stop'
$env:DataFolder = Join-Path $PSScriptRoot 'data'   # the SQL files read these three as $(DataFolder) and so on
$env:TestFolder = Join-Path $PSScriptRoot 'tests\files'
$env:ForecastFile = Join-Path $PSScriptRoot 'forecast\output\forecast.csv'

foreach ($folder in 'sql', 'tests') {
    foreach ($script in Get-ChildItem (Join-Path $PSScriptRoot $folder) -Filter *.sql | Sort-Object Name) {
        Write-Host "== $folder/$($script.Name)"
        sqlcmd -S $Server -E -C -I -b -W -i $script.FullName
        if ($LASTEXITCODE -ne 0) { throw "$($script.Name) failed." }
    }
}
