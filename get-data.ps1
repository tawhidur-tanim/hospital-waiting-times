# Downloads the monthly files listed in data/files.csv from NHS England and unzips them (about 230 MB, 5.5 GB unzipped).
# To add a month, add its link to data/files.csv, or put the zip in the data folder named like 2026-10.zip.
# For a corrected file, change its link and delete that month's zip and CSV first.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is very slow while it draws a progress bar
Add-Type -AssemblyName System.IO.Compression.FileSystem
$folder = Join-Path $PSScriptRoot 'data'

foreach ($file in Import-Csv (Join-Path $folder 'files.csv')) {
    $zip = Join-Path $folder "$($file.month).zip"
    if (-not (Test-Path $zip)) {
        Write-Host "Downloading $($file.month)"
        Invoke-WebRequest $file.url -OutFile "$zip.part" -UseBasicParsing
        Move-Item "$zip.part" $zip
    }
}
foreach ($zip in Get-ChildItem $folder -Filter *.zip) {
    $csv = Join-Path $folder "$($zip.BaseName).csv"
    if (Test-Path $csv) { continue }
    $archive = [IO.Compression.ZipFile]::OpenRead($zip.FullName)
    try {
        $entry = $archive.Entries | Where-Object Name -like '*.csv' | Select-Object -First 1
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, "$csv.part", $true)
    }
    finally { $archive.Dispose() }
    Move-Item "$csv.part" $csv
}
Write-Host "$((Get-ChildItem $folder -Filter 20*.csv).Count) months are ready to load."
