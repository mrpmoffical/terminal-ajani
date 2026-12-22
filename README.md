# Terminal Ajanı

Bilgisayarımı yazarak ya da konuşarak yönetebildiğim, her işlemden önce onayımı isteyen bir asistan yaptım. Arka planda Google Gemini çalışıyor. Bilgisayardaki terminalden, masaüstü uygulamasından ya da Android telefonumdan kullanabiliyorum. Üçü de aynı çekirdeğe bağlı; ajanlar, terminaller, izinler ve kayıtlar ortak.

Kişisel bir proje. Kendi Windows 11 bilgisayarımda ve Android telefonumda kurup denedim, ama her ortamda test etmedim.

Kullanmadan önce bilmeniz gerekenler:

- Onay verdiğiniz komutlar bilgisayarınızda sizin kullanıcı yetkilerinizle çalışır.
- Yazdıklarınız, komut çıktıları ve ekran görüntüleri Gemini API'ye (Google) gider. Ücretsiz katmanda Google bunları ürünlerini geliştirmek için kullanabiliyor.
- Telefon bağlantısının şifreleme protokolü bu projeye özel. Standart kütüphaneler kullanıyor ama bağımsız bir güvenlik denetiminden geçmedi.
- Hiçbir garanti vermiyorum (bkz. [Lisans](#lisans)).

## Ekran görüntüleri

Görüntüleri demo modunda, örnek donanım verileri ve sahte bir yapay zekâ yanıtıyla aldım. Eşleştirme QR'ını bulanıklaştırdım.

Telefon uygulaması (prototip):

| Eşleştirme | Onay | Yanıt |
|:---:|:---:|:---:|
| <img src="docs/images/m1-eslestirme.png" width="220" alt="QR ile eşleştirme ekranı"> | <img src="docs/images/m2-onay.png" width="220" alt="Donanım okuması için onay kartı"> | <img src="docs/images/m3-yanit.png" width="220" alt="Ajanın yanıtı"> |
| Telefondan terminal komutu | Sistem | Ayarlar |
| <img src="docs/images/m4-terminal-onay.png" width="220" alt="Telefondan yazılan komut için onay"> | <img src="docs/images/m5-sistem.png" width="220" alt="CPU, RAM, GPU, VRAM göstergeleri"> | <img src="docs/images/m6-ayarlar.png" width="220" alt="Acil kilit, sistemi kapatma ve izinler"> |

Masaüstü uygulaması:

| Sohbet | Donanım |
|:---:|:---:|
| <img src="docs/images/d1-sohbet.png" width="420" alt="Masaüstü sohbet sekmesi"> | <img src="docs/images/d2-donanim.png" width="420" alt="Masaüstü donanım panosu"> |
| Telefon eşleştirme | Onay penceresi |
| <img src="docs/images/d3-telefon.png" width="420" alt="Telefon sekmesi ve eşleştirme QR'ı"> | <img src="docs/images/d4-onay.png" width="420" alt="Komut onay penceresi"> |

## Neler yapabiliyor

- Aynı anda birden çok terminal açıp komut çalıştırabiliyor (PowerShell 7, Windows PowerShell, cmd, WSL). Her terminal kendi oturumunu koruyor, uzun işler arka planda sürüyor.
- Uygulama açabiliyor: "chrome aç", "spotify'ı başlat", "görev yöneticisi aç". Kurulu uygulamaları kayıt defterinden, PATH'ten ve Başlat Menüsü'nden buluyor.
- Web sayfası açabiliyor: "youtube'da lofi aç", "github.com'a git".
- Donanımı okuyabiliyor: CPU, RAM, disk, pil, ağ, NVIDIA GPU (kullanım, sıcaklık, VRAM, güç). Bu kısım salt okunur.
- İşlemleri listeleyip sonlandırabiliyor. Kritik sistem işlemleri korumalı.
- Yalnızca izin verdiğim klasörlerde dosya okuyup yazabiliyor. `.ssh`, `.env`, tarayıcı çerez ve parola dosyaları kapalı.
- Ekran görüntüsü alıp ekranda ne olduğunu yorumlayabiliyor.
- Telefondan sesli komut verebiliyorum. Ses kaydı bilgisayarda faster-whisper ile yazıya çevriliyor, Google'a yalnızca metin gidiyor.

Basit komutlar ("chrome aç" gibi) yapay zekâya hiç gitmeden anında çalışıyor. Geri kalanını bir yönetici ajan karşılıyor; gerekirse işi terminal, sistem ve dosya ajanlarına bölüp paralel yaptırıyor.

## Onay sistemi

Varsayılan olarak her işlem için onay soruyor: komut çalıştırma, uygulama ya da adres açma, donanım okuma, dosya işlemleri, ekran görüntüsü. Soru, komutun geldiği yere gidiyor (terminalde soru, masaüstünde pencere, telefonda alttan açılan kart). 120 saniye içinde cevap vermezsem işlem reddediliyor.

Onay verirken "bir kez", "bu oturum boyunca" (örneğin yalnızca `git` komutları için) ya da "hayır" seçebiliyorum. Oturum izinleri uygulama kapanınca siliniyor, `/izinsifirla` ile hemen de geri alınabiliyor.

Disk biçimlendirme, sürücü kökünü silme, `bcdedit`, Defender'ı kapatma, internetten indirilen betiği doğrudan çalıştırma (`iwr … | iex`) gibi kritik komutlar tamamen engelli. `allow_critical: true` ile açılabiliyor; o durumda da her seferinde soruyor.

Onay istemeyen tek şey ajanın kendi iç işleri: boş terminal açıp kapatmak, kendi terminal çıktısını okumak, işi alt ajanlara dağıtmak.

`/kilit` (ya da masaüstündeki kırmızı buton) süren her işi iptal ediyor ve kilit kalkana kadar her şeyi reddediyor. `/dur` yalnızca süren işleri durduruyor.

Her mesaj, onay kararı ve araç sonucu `%APPDATA%\TerminalAjani\audit.jsonl` dosyasına yazılıyor. Masaüstünde İzinler sekmesinden görülebiliyor.

Bilinmesi gereken sınırlar:

- Risk etiketi (düşük, orta, yüksek, kritik) desen tabanlı bir tahmin, yanılabilir. Onaylamadan önce komutu okumak gerekiyor.
- Bir kategoriyi "İzinli" yaparsanız o kategoride artık sorulmuyor. Açacaksanız en düşük riskli olanlar `hardware.read` ve `process.read`.
- Masaüstündeki donanım panosu yalnızca benim görmem için. Ajanın donanım okuması ayrıca onay istiyor.

## Kurulum (Windows 11)

Python 3.11 veya üstü gerekiyor (`winget install Python.Python.3.12`). PowerShell 7 isteğe bağlı (`winget install Microsoft.PowerShell`).

```powershell
git clone https://github.com/mrpmoffical/terminal-ajani.git
cd terminal-ajani
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
# ses tanıma olmadan:            ... install.ps1 -NoVoice
# Windows açılışında başlasın:   ... install.ps1 -AutoStart
```

Kurulum betiği `.venv` ortamını ve bağımlılıkları kuruyor, NVIDIA GPU için CUDA kütüphanelerini ekliyor, `%APPDATA%\TerminalAjani\` altında `config.yaml` ve `.env` dosyalarını oluşturuyor, `ajan` komutunu ve Başlat Menüsü kısayolunu ekliyor.

### Gemini API anahtarı

1. <https://aistudio.google.com/apikey> adresinden bir API anahtarı alın.
2. `%APPDATA%\TerminalAjani\.env` dosyasına `GEMINI_API_KEY=...` olarak yazın.
3. `ajan doctor` ile kontrol edin; hesabınızda açık olan Gemini modellerini de listeliyor.

Gemini API'nin ücretsiz bir katmanı var ve Flash modelleri bu katmanda ücretsiz ([fiyatlandırma](https://ai.google.dev/gemini-api/docs/pricing)). Dakikalık ve günlük istek sınırları var ([sınırlar](https://ai.google.dev/gemini-api/docs/rate-limits)). Tek bir istek birkaç model çağrısına dönüşebildiği için sınıra beklediğinizden hızlı ulaşabilirsiniz. Pro modeller ücretsiz katmanda yok.

Varsayılan model `gemini-3.8-flash`. Hesabınızda yoksa sırayla `gemini-3.7-flash`, `gemini-3.6-flash`, `gemini-3.5-flash`, `gemini-3-flash-preview`, `gemini-3.5-flash-lite` ve `gemini-2.5-flash` deneniyor. Sunucu 503 ya da kota hatası verirse birkaç kez tekrar deniyor, olmazsa sıradaki modele geçiyor. Modeli `config.yaml` içinde `gemini.model` ile değiştirebilirsiniz.

İsterseniz Claude da kullanılabilir (ücretli): `pip install -e ".[claude]"`, `llm.provider: claude` ve `ANTHROPIC_API_KEY`.

## Kullanım

```powershell
ajan doctor          # kurulumu kontrol et
ajan app             # masaüstü uygulaması
ajan                 # terminalden sohbet
ajan "chrome aç"     # tek seferlik komut
ajan daemon          # arayüzsüz çalıştır (onaylar terminalden veya telefondan)
ajan pair            # telefon eşleştirme QR'ını terminalde göster
```

Örnek istekler:

- `youtube'da lofi müzik aç`
- `D:\Projeler\api klasöründe testleri çalıştır, aynı anda frontend'i derle`
- `GPU sıcaklığı ve VRAM kullanımı ne durumda?`
- `en çok RAM kullanan 10 işlemi göster`
- `ekranda ne var, hata mesajını oku`

İzinleri masaüstündeki İzinler sekmesinden ya da `config.yaml` üzerinden ayarlayabilirsiniz:

```yaml
permissions:
  categories:
    hardware.read: allow       # donanım okumayı artık sorma
    process.kill: deny         # işlem sonlandırmayı tamamen kapat
  allow_patterns:              # belirli komutları kalıcı olarak izinli yap (regex)
    terminal.execute:
      - '^\[\w+\] git status$'
      - '^\[\w+\] nvidia-smi$'
```

## Telefondan kontrol

Android uygulaması bir prototip. Hazır APK yayımlamıyorum, aşağıdaki adımlarla kaynaktan derlemeniz gerekiyor. Çıkan APK, Android'in otomatik debug anahtarıyla imzalı bir debug derlemesi; kendi telefonunuzda denemek için uygun, başkalarına dağıtmak ya da Play Store için değil. Bunun iki sonucu var:

- Başka bir bilgisayarda derlenen sürüm eskisinin üzerine kurulmuyor. Uygulamayı silip yeniden eşleştirmek gerekiyor.
- USB hata ayıklaması açık bir telefona kilidi açıkken bağlanan biri uygulamanın verilerini, eşleşme anahtarı dahil, okuyabilir. Telefonda USB hata ayıklamasını kapalı tutun.

### Derleme

Node.js 20+, JDK 21 ve Android SDK (platform 36) gerekiyor. Uygulama React, Vite, Tailwind ve Capacitor ile yazıldı; kaynak `mobile/` klasöründe.

```powershell
cd mobile
npm install
npm run build
cd android
.\gradlew.bat assembleDebug
```

APK `mobile\android\app\build\outputs\apk\debug\app-debug.apk` konumunda oluşuyor. Telefona atıp dokunun. Android bilinmeyen kaynaktan yükleme izni ister, Play Protect de uyarı verebilir ("Yine de yükle").

### Eşleştirme

Bilgisayarda masaüstü uygulamasını açın, Telefon sekmesinden "Yeni eşleştirme QR'ı"na basın. Telefonda uygulamayı açıp "QR okut"a basın ve QR'ı okutun. Eşleşme ve bağlantı kendiliğinden kuruluyor. QR'ı terminalde görmek için `ajan pair` de kullanılabilir.

QR 10 dakika geçerli ve tek kullanımlık. İçinde şifreleme anahtarı var, o yüzden fotoğrafını kimseyle paylaşmayın.

### Bağlantı nasıl kuruluyor

Varsayılan olarak telefon bilgisayara yalnızca aynı Wi-Fi üzerinden, doğrudan bağlanıyor. İlk açılışta Windows güvenlik duvarı izin isterse yalnızca "Özel ağlar"ı işaretleyin.

Ev dışından (mobil veriden) bağlanmak isterseniz `config.yaml` içinde `mobile.internet: true` yapıp uygulamayı yeniden başlatın. Bu durumda:

- Bilgisayar Cloudflare'in ücretsiz, hesap gerektirmeyen "quick tunnel" hizmetine dışarı doğru bir bağlantı açıyor. Modemde port açmak gerekmiyor. Bunun için gereken `cloudflared` programı PATH'te yoksa ilk açılışta Cloudflare'in GitHub sayfasından indiriliyor ve SHA-256 özetiyle doğrulanıyor.
- Tünel adresi her açılışta değiştiği için bilgisayar güncel adresi şifreleyip ntfy.sh'a yazıyor, telefon da oradan okuyor.
- Quick tunnel'ın hizmet garantisi yok ve aynı anda en fazla 200 istek alıyor. Tünel çalışmazsa telefon aynı Wi-Fi üzerinden bağlanmaya devam ediyor.

### Telefon tarafında güvenlik

- Telefonla bilgisayar arasındaki her mesaj, QR'daki anahtardan her bağlantıda yeniden türetilen anahtarlarla AES-256-GCM ile şifreleniyor (HKDF-SHA256). Cloudflare, ntfy.sh ya da aynı Wi-Fi'daki biri yalnızca şifreli veriyi ve trafiğin zamanını görebiliyor. Değiştirilmiş ya da tekrar gönderilmiş mesajda bağlantı kesiliyor.
- Telefondan gelen her istek, terminale elle yazılan komutlar dahil, aynı onay kurallarından geçiyor. Kritik komutlar telefondan da engelli.
- Telefondan bir izni yalnızca "Sor" ya da "Kapalı" yapabiliyorsunuz. "İzinli" yalnızca bilgisayardan veriliyor; böylece telefon onay adımını kapatamıyor.
- Cihaz anahtarı bilgisayarda `devices.json` dosyasında, telefonda uygulamanın kendi deposunda duruyor ve Android yedeğine alınmıyor. Bilgisayarınızdaki dosyaları okuyabilen biri bu anahtarı da okuyabilir.
- Kilidi açık telefonu eline geçiren biri onay verebilir. Telefonda ekran kilidi kullanın; telefonu kaybederseniz masaüstündeki Telefon sekmesinden erişimini kaldırın, bağlantı anında kopar.
- Telefon özelliğini tamamen kapatmak için `config.yaml` içinde `mobile.enabled: false` yapın.

Telefon uygulamasında sohbet, sesli komut, onay kartları, canlı terminaller, donanım göstergeleri, izin ayarları, acil kilit ve bilgisayardaki ajanı kapatan bir "Tüm sistemi kapat" düğmesi var. Bu düğme bilgisayarın kendisini kapatmıyor, yalnızca ajanı.

## Bilinen sınırlar

- Windows'ta CPU sıcaklığı standart yollarla okunamıyor; GPU sıcaklığı okunuyor.
- Ajanın terminalleri vim, htop ya da parola soran kurulumlar gibi etkileşimli programları desteklemiyor.
- Masaüstündeki terminal sekmesine bilgisayar başında yazdığınız komutlar onay istemiyor, yalnızca kayda geçiyor.
- `/dur` ve `/kilit` bütün kanallardaki işleri iptal ediyor.

## Geliştirme

```bash
pip install -e ".[dev,gui]"
python -m pytest -q
```

Proje yapısı:

```
src/terminal_ajani/
  core.py            çekirdek: araçlar, ajanlar, komutlar
  permissions.py     onay ve izin yöneticisi
  safety.py          komut risk sınıflandırması
  tools/             terminal, uygulama, donanım, işlem, dosya, ekran araçları
  agents/            ajan döngüsü, Gemini/Claude istemcileri, hızlı komut ayrıştırıcı
  interfaces/        cli.py, gui.py (PySide6), voice.py
  mobile_server.py   telefon sunucusu (şifreli WebSocket)
  securechannel.py   uçtan uca şifreleme
  remote.py          Wi-Fi adresleri, Cloudflare tüneli, ntfy.sh
  devices.py         eşleşmeler ve cihaz anahtarları
  server.py          yerel kontrol sunucusu (127.0.0.1)
  runtime.py         hepsini birlikte başlatır
mobile/              telefon uygulamasının kaynağı
tests/               testler
```

Güvenlik açığı bulursanız lütfen herkese açık issue açmayın; GitHub'daki "Security → Report a vulnerability" ile bildirin. Ayrıntılar [SECURITY.md](SECURITY.md) dosyasında.

## Lisans

[Apache License 2.0](LICENSE). Yazılım olduğu gibi sunuluyor, herhangi bir garanti yok.
