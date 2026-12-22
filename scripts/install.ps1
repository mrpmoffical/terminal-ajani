<#
Terminal Ajanı - Windows kurulum betiği
Kullanım (proje klasöründe, PowerShell'de):
    powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1            # tam kurulum
    powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -NoVoice   # ses tanıma olmadan
    powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -AutoStart # Windows açılışında başlat
#>
param([switch]$NoVoice, [switch]$AutoStart)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Find-Python {
    foreach ($v in @("3.13", "3.12", "3.11")) {
        try { $p = (& py "-$v" -c "import sys; print(sys.executable)" 2>$null); if ($LASTEXITCODE -eq 0 -and $p) { return $p.Trim() } } catch {}
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) {
        $ok = & $cmd.Source -c "import sys; print(sys.version_info >= (3, 11))"
        if ($ok -eq "True") { return $cmd.Source }
    }
    throw "Python 3.11+ bulunamadı. Kurun: winget install Python.Python.3.12"
}

$Py = Find-Python
Write-Host "Python: $Py"
if (-not (Test-Path ".venv")) { & $Py -m venv .venv }
$VPy = Join-Path $Root ".venv\Scripts\python.exe"
& $VPy -m pip install --upgrade pip
$extras = if ($NoVoice) { "gpu,screen,gui,windows" } else { "all" }
& $VPy -m pip install -e ".[$extras]"

if (-not $NoVoice) {
    # faster-whisper'ın RTX GPU'da çalışması için CUDA 12 cuBLAS + cuDNN 9 (Windows wheel'leri)
    & $VPy -m pip install "nvidia-cublas-cu12<12.9.3" "nvidia-cudnn-cu12==9.*"
}

& (Join-Path $Root ".venv\Scripts\ajan.exe") init

# 'ajan' komutunu her terminalden çalıştırılabilir yap: .venv\Scripts klasörünü kullanıcı PATH'ine ekle
$Scripts = Join-Path $Root ".venv\Scripts"
$UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not $UserPath) { $UserPath = "" }
if (($UserPath -split ";") -notcontains $Scripts) {
    $NewPath = if ($UserPath) { "$UserPath;$Scripts" } else { $Scripts }
    [Environment]::SetEnvironmentVariable("Path", $NewPath, "User")
    Write-Host "PATH'e eklendi: $Scripts"
}
if (($env:Path -split ";") -notcontains $Scripts) { $env:Path = "$env:Path;$Scripts" }
# Eski sürümün oluşturduğu kısayolu temizle
$OldShim = Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps\ajan.cmd"
if (Test-Path $OldShim) { Remove-Item $OldShim -Force }

# Başlat Menüsü + Masaüstü kısayolu (konsol penceresi olmadan)
$Shell = New-Object -ComObject WScript.Shell
$targets = @(
    (Join-Path ([Environment]::GetFolderPath("Programs")) "Terminal Ajanı.lnk"),
    (Join-Path ([Environment]::GetFolderPath("Desktop")) "Terminal Ajanı.lnk")
)
if ($AutoStart) { $targets += (Join-Path ([Environment]::GetFolderPath("Startup")) "Terminal Ajanı.lnk") }
foreach ($lnk in $targets) {
    $s = $Shell.CreateShortcut($lnk)
    $s.TargetPath = Join-Path $Root ".venv\Scripts\pythonw.exe"
    $s.Arguments = "-m terminal_ajani app"
    $s.WorkingDirectory = $Root
    $s.Description = "Terminal Ajanı"
    $s.Save()
    Write-Host "Kısayol: $lnk"
}

Write-Host ""
Write-Host "Kurulum tamam. 'ajan' komutu YENİ açılan terminallerde çalışır (bu pencerede de çalışır)." -ForegroundColor Green
Write-Host "Sıradaki adımlar:"
Write-Host "  1) Gemini anahtarı: https://aistudio.google.com/apikey -> %APPDATA%\TerminalAjani\.env içine GEMINI_API_KEY=..."
Write-Host "  2) Telefon için:   README > Telefondan kontrol (QR ile eşleştirme)"
Write-Host "  3) Kontrol:        ajan doctor"
Write-Host "  4) Başlat:         Başlat Menüsü > Terminal Ajanı   veya   ajan app"
