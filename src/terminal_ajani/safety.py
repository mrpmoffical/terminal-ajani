"""Komut risk sınıflandırması.

Bu bir güvenlik *katmanıdır*, tek başına güvenlik garantisi değildir: asıl koruma,
her işlemin sizin onayınızdan geçmesidir. Kritik desenler ek olarak kesin engellenir.
"""

from __future__ import annotations

import re

# Geri dönüşü olmayan / sistemi bozabilecek işlemler -> "critical"
CRITICAL_PATTERNS = [
    (r"\bformat(\.com)?\s+[a-z]:", "Disk biçimlendirme"),
    (r"\bformat-volume\b", "Disk biçimlendirme"),
    (r"\bclear-disk\b|\binitialize-disk\b|\bdiskpart\b", "Disk bölümleme / silme"),
    (r"\bmkfs(\.\w+)?\b|\bdd\s+if=.*\bof=/dev/", "Disk üzerine yazma"),
    (r"\brm\s+(-[a-z]*r[a-z]*f|-[a-z]*f[a-z]*r)[a-z]*\s+(/|~|\$home|/\*)(\s|$)", "Kök / ev dizinini silme"),
    (r"\bremove-item\b.*-recurse.*\b[a-z]:\\?(\s|\"|'|$)", "Sürücü kökünü özyinelemeli silme"),
    (r"\b(rd|rmdir)\s+/s\b.*\b[a-z]:\\?(\s|$)", "Sürücü kökünü özyinelemeli silme"),
    (r"\bdel\s+/[sfq].*\b[a-z]:\\(\*|\s|$)", "Sürücü kökünde toplu silme"),
    (r"\bbcdedit\b", "Önyükleme yapılandırması değişikliği"),
    (r"\breg(\.exe)?\s+delete\s+hk(lm|ey_local_machine)", "Sistem kayıt defteri silme"),
    (r"\bremove-item\b.*\bhklm:", "Sistem kayıt defteri silme"),
    (r"\bvssadmin\b.*\bdelete\b|\bwbadmin\b.*\bdelete\b", "Gölge kopya / yedek silme"),
    (r"\bcipher\s+/w", "Boş alanı geri dönüşsüz silme"),
    (r"set-mppreference\b.*-disable", "Windows Defender'ı kapatma"),
    (r"(iwr|invoke-webrequest|irm|invoke-restmethod|curl|wget)\b.*\|\s*(iex|invoke-expression|sh|bash)\b",
     "İnternetten indirilen betiği doğrudan çalıştırma"),
    (r":\(\)\s*\{\s*:\|:&\s*\};:", "Fork bombası"),
]

# Sistem durumunu değiştiren ama geri alınabilir/yaygın işlemler -> "high"
HIGH_PATTERNS = [
    (r"\b(shutdown|restart-computer|stop-computer)\b", "Bilgisayarı kapatma / yeniden başlatma"),
    (r"\bsudo\b|-verb\s+runas\b|\brunas\b", "Yönetici yetkisi"),
    (r"\bset-executionpolicy\b", "Betik çalıştırma politikası değişikliği"),
    (r"\b(reg(\.exe)?\s+(add|delete)|set-itemproperty|new-itemproperty)\b", "Kayıt defteri değişikliği"),
    (r"\b(taskkill|stop-process|kill|pkill)\b", "İşlem sonlandırma"),
    (r"\b(rm|del|erase|remove-item|rmdir|rd)\b", "Dosya silme"),
    (r"\b(netsh|new-netfirewallrule|set-netfirewall)\b", "Ağ / güvenlik duvarı ayarı"),
    (r"\b(sc(\.exe)?\s+(config|delete|stop)|set-service|stop-service)\b", "Windows hizmeti değişikliği"),
    (r"\b(winget|choco|scoop|pip|npm|apt|msiexec)\s+(install|uninstall|remove)\b", "Yazılım kurma / kaldırma"),
    (r"\bschtasks\b|\bregister-scheduledtask\b", "Zamanlanmış görev"),
]

# Salt okunur olduğu bilinen komutlar -> "low"
LOW_PREFIXES = {
    "dir", "ls", "get-childitem", "gci", "pwd", "get-location", "cd", "set-location", "echo",
    "write-output", "type", "cat", "get-content", "whoami", "hostname", "ipconfig", "systeminfo",
    "nvidia-smi", "git status", "git log", "git diff", "git branch", "python --version",
    "node --version", "get-process", "tasklist", "get-date", "date", "where", "where.exe", "which",
    "get-command", "ver", "uname", "df", "free", "ping",
}


def classify_command(command: str) -> tuple[str, str]:
    """(risk, açıklama) döndürür. risk: low | medium | high | critical."""
    text = command.strip().lower()
    for pattern, reason in CRITICAL_PATTERNS:
        if re.search(pattern, text):
            return "critical", reason
    for pattern, reason in HIGH_PATTERNS:
        if re.search(pattern, text):
            return "high", reason
    # Birden fazla komut zinciri varsa her parçayı ayrı değerlendir
    parts = [p.strip() for p in re.split(r"&&|\|\||;|\|", text) if p.strip()]
    if parts and all(any(p == pre or p.startswith(pre + " ") for pre in LOW_PREFIXES) for p in parts):
        return "low", "Salt okunur komut"
    return "medium", "Genel komut"


def command_scope(command: str) -> str:
    """Oturum izni kapsamı: komutun ilk kelimesi (ör. 'git', 'npm', 'python')."""
    stripped = command.strip()
    if not stripped:
        return ""
    first = re.split(r"\s+", stripped, maxsplit=1)[0].lower()
    first = first.strip("&'\"")
    return re.sub(r"\.(exe|cmd|bat|ps1)$", "", first.rsplit("\\", 1)[-1].rsplit("/", 1)[-1])
