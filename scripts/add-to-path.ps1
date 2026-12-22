# Sadece 'ajan' komutunu PATH'e ekler (yeniden kurulum gerekmez).
# Kullanım: powershell -ExecutionPolicy Bypass -File .\scripts\add-to-path.ps1
$Scripts = Join-Path (Split-Path -Parent $PSScriptRoot) ".venv\Scripts"
if (-not (Test-Path (Join-Path $Scripts "ajan.exe"))) { throw "Bulunamadı: $Scripts\ajan.exe (önce install.ps1)" }
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $UserPath) { $UserPath = "" }
if (($UserPath -split ";") -notcontains $Scripts) {
    [Environment]::SetEnvironmentVariable("Path", $(if ($UserPath) { "$UserPath;$Scripts" } else { $Scripts }), "User")
}
Write-Host "Tamam. Yeni bir PowerShell penceresi açıp 'ajan doctor' yazın."
