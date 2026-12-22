# Terminal Ajanı

Windows masaüstünde çalışan, onay tabanlı, çoklu ajanlı bir asistan. Üç yerden kontrol edilir:

- **Bilgisayar terminali:** `ajan` komutu (REPL veya tek seferlik komut)
- **Masaüstü uygulaması:** sohbet, canlı terminal sekmeleri, donanım panosu, izin ayarları, sistem tepsisi
- **Telefon uygulaması (Android):** React ile yazılmış, prototip aşamasında APK (kaynaktan derlenir). QR okutarak eşleşir; aynı Wi-Fi'da ve ev dışında uçtan uca şifreli bağlanır. Yazılı ve sesli komut, onaylar tek dokunuşla, canlı terminaller, donanım göstergeleri, izin ayarları, acil kilit

Üçü aynı çekirdeğe bağlanır: aynı ajanlar, aynı terminaller, aynı izin kuralları, aynı denetim kaydı.

> **Kullanmadan önce okuyun.** Bu program, onay verdiğiniz komutları bilgisayarınızda **sizin kullanıcı yetkilerinizle** çalıştırır. Komutlarınız, komut çıktıları ve ekran görüntüleri yapay zekâ sağlayıcısına (varsayılan: Google Gemini) gönderilir. Telefon bağlantısındaki şifreleme protokolü bu proje için yazılmıştır ve **bağımsız bir güvenlik denetiminden geçmemiştir**. Kişisel bir projedir; hiçbir garanti verilmez (bkz. [Lisans](#lisans)). Ayrıntılar: [Güvenlik modeli](#güvenlik-modeli-onayınız-olmadan-hiçbir-şey-yok).

## Ekran görüntüleri

Prototipten alınmıştır; görüntüler demo modunda, örnek donanım verileri ve sahte bir yapay zekâ yanıtıyla oluşturuldu. Eşleştirme QR'ı bulanıklaştırıldı.

**Telefon uygulaması (Android prototipi)**

| Eşleştirme | Onay kartı | Yanıt |
|:---:|:---:|:---:|
| <img src="docs/images/m1-eslestirme.png" width="220" alt="QR ile eşleştirme ekranı"> | <img src="docs/images/m2-onay.png" width="220" alt="Ajanın donanım okuması için onay kartı"> | <img src="docs/images/m3-yanit.png" width="220" alt="Ajanın tablo halinde yanıtı"> |
| **Telefondan terminal komutu** | **Sistem** | **Ayarlar** |
| <img src="docs/images/m4-terminal-onay.png" width="220" alt="Telefondan yazılan komut için onay"> | <img src="docs/images/m5-sistem.png" width="220" alt="CPU, RAM, GPU, VRAM göstergeleri"> | <img src="docs/images/m6-ayarlar.png" width="220" alt="Acil kilit, sistemi kapatma ve izinler"> |

**Masaüstü uygulaması**

| Sohbet ve ajan etkinliği | Donanım panosu |
|:---:|:---:|
| <img src="docs/images/d1-sohbet.png" width="420" alt="Masaüstü sohbet sekmesi"> | <img src="docs/images/d2-donanim.png" width="420" alt="Masaüstü donanım panosu"> |
| **Telefon eşleştirme** | **Onay penceresi** |
| <img src="docs/images/d3-telefon.png" width="420" alt="Telefon sekmesi: bağlantı durumu ve eşleştirme QR'ı"> | <img src="docs/images/d4-onay.png" width="420" alt="Komut onay penceresi"> |

## Ne yapabilir

| Yetenek | Nasıl |
|---|---|
| Aynı anda birden çok terminal | Her iş için ayrı kalıcı kabuk oturumu (PowerShell 7 / Windows PowerShell / cmd / WSL). Oturumlar paralel çalışır; `cd`, değişkenler, sanal ortam oturum içinde korunur. Uzun işler (sunucu, derleme) arka planda sürer, çıktısı izlenir. |
| Uygulama açma | `chrome aç`, `spotify'ı başlat`, `görev yöneticisi aç`. Kayıt defteri (App Paths), PATH ve Başlat Menüsü kısayolları taranır; kurulu hemen her uygulama adıyla açılır. |
| Web | `youtube'da lofi aç`, `github.com'a git`, `google'da hava durumu ara` (varsayılan tarayıcı Chrome). |
| Donanım | CPU, RAM, disk, pil, ağ; NVIDIA GPU için kullanım, sıcaklık, VRAM, güç, saat hızları (NVML); sistem modeli ve BIOS (WMI). Salt okunur. |
| İşlemler | Listeleme, sonlandırma (kritik sistem işlemleri korumalı). |
| Dosyalar | Yalnızca izin verilen klasörlerde listeleme, arama, okuma, yazma. `.ssh`, `.env`, tarayıcı çerez/parola dosyaları kapalı. |
| Ekran | Ekran görüntüsü alıp ne olduğunu yorumlama; telefondan istendiyse görüntüyü sohbete de gönderir. |
| Sesli komut | Telefondaki mikrofon kaydı **bilgisayarınızda** faster-whisper ile yazıya çevrilir (RTX 4070 üzerinde CUDA, `large-v3-turbo`; GPU sorun çıkarırsa otomatik CPU). |

### Çoklu ajan yapısı

```
            CLI ─┐
 Masaüstü (Qt) ──┼──► Çekirdek ──► Hızlı komut ayrıştırıcı (LLM'siz, anında: "chrome aç")
        Telefon ─┘        │
                          └──► Orkestratör ajan (Gemini Flash, düşük düşünme seviyesi = hızlı yanıt)
                                   │ basit işleri kendisi yapar (uygulama/URL/donanım/ekran)
                                   └─ delegate_tasks ──► paralel uzman ajanlar
                                        ├─ terminal-ajanı (komutlar, birden çok terminal)
                                        ├─ system-ajanı   (uygulama, tarayıcı, donanım, işlem)
                                        └─ files-ajanı    (dosyalar)
                 Her araç çağrısı ──► İzin yöneticisi ──► onay isteği komutun geldiği kanala
```

## Güvenlik modeli: onayınız olmadan hiçbir şey yok

- **Varsayılan: her işlem için onay.** Terminal komutu, uygulama açma, URL açma, donanım okuma, işlem listeleme, dosya okuma/yazma, ekran görüntüsü: hepsi tek tek sorulur. Onay, komutun geldiği yere gider (CLI'de soru, masaüstünde pencere, telefonda alttan açılan onay kartı). 120 sn cevap yoksa **reddedilir**.
- Onay seçenekleri: **bir kez**, **bu oturum boyunca bu kapsam için** (ör. yalnız `git` komutları, yalnız `github.com`, yalnız bir klasör) ya da **hayır**. Oturum izinleri uygulama kapanınca silinir; `/izinsifirla` ile hemen geri alınır.
- **Kritik komutlar kesin engellenir** (disk biçimlendirme, sürücü kökünü silme, `bcdedit`, sistem kayıt defteri silme, gölge kopya silme, Defender'ı kapatma, internetten indirilen betiği doğrudan çalıştırma `iwr … | iex` vb.). İsterseniz `allow_critical: true` ile açılır; o durumda da her seferinde sorulur, oturum izni verilmez.
- **Onay gerektirmeyen tek şey** ajanın kendi iç işleridir: boş bir terminal oturumu açmak/kapatmak, kendi terminal çıktısını okumak, görevleri uzman ajanlara dağıtmak. Bunlar bilgisayarınızda bir şey çalıştırmaz.
- **Acil kilit:** `/kilit` (veya masaüstündeki kırmızı buton, tepsi menüsü) tüm süren görevleri iptal eder ve kilit kalkana kadar her işlemi reddeder. `/dur` yalnızca süren görevleri iptal eder.
- **Telefon:** yalnızca eşleştirilmiş telefonlar bağlanabilir. Ayrıntı: [Telefondan kontrol](#telefondan-kontrol) → Güvenlik.
- **Yerel kontrol sunucusu** yalnızca `127.0.0.1` dinler ve kullanıcı klasöründeki rastgele bir belirteçle doğrulanır.
- **Denetim kaydı:** her mesaj, her onay kararı ve her araç sonucu `%APPDATA%\TerminalAjani\audit.jsonl` dosyasına yazılır; masaüstünde "İzinler" sekmesinden görülür.

**Bilmeniz gereken sınırlar (dürüst olarak):**

- Onayladığınız bir terminal komutu, Windows kullanıcınızın yapabildiği her şeyi yapabilir. Risk etiketi (düşük/orta/yüksek/kritik) desen tabanlı bir tahmindir; yanlış etiketleyebilir. Onay penceresindeki komutu okuyun.
- Bir kategoriyi "İzinli" yaparsanız o kategoride artık sorulmaz. Önerim: en fazla `hardware.read` ve `process.read` için.
- Komutlarınız, komut çıktıları ve ekran görüntüleri Gemini API'ye (Google) gönderilir. **Ücretsiz katmanda Google bu içerikleri ürünlerini geliştirmek için kullanabilir** (ücretli katmanda kullanmaz). Telefon ile bilgisayar arasındaki trafik uçtan uca şifrelidir; Cloudflare tüneli ve ntfy.sh yalnızca şifreli veri görür. Ses kayıtları bilgisayarınızda yazıya çevrilir, Google'a yalnızca metin gider.
- Masaüstündeki donanım panosu sizin görüntülemeniz içindir ve ajan aracı değildir; ajanların donanım okuması ayrıca onay ister.
- **Şifreleme protokolü denetlenmedi.** Telefon bağlantısı standart, yaygın kütüphanelerle (Python `cryptography`, JavaScript `@noble/ciphers` ve `@noble/hashes`) AES-256-GCM ve HKDF-SHA256 kullanır; ancak protokolün kendisi bu projeye özgüdür ve bağımsız bir uzman tarafından incelenmemiştir. Yüksek risk taşıyan bir bilgisayarda telefon erişimini kapalı tutun (`mobile.enabled: false`).
- **Varsayılan ayarlar dışarıya kapalıdır.** Ev dışından erişim (Cloudflare tüneli ve ntfy.sh) siz `mobile.internet: true` yapana kadar kapalıdır; bu ayar kapalıyken bilgisayar dışarıda yalnızca yapay zekâ sağlayıcısına (Gemini API) bağlanır.

## Kurulum (Windows 11)

Gereken: Python 3.11+ (`winget install Python.Python.3.12`), isteğe bağlı PowerShell 7 (`winget install Microsoft.PowerShell`).

```powershell
git clone https://github.com/mrpmoffical/terminal-ajani.git
cd terminal-ajani
powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
# Ses tanıma istemiyorsanız:      ... install.ps1 -NoVoice
# Windows açılışında başlasın:    ... install.ps1 -AutoStart
```

Betik şunları yapar: `.venv` sanal ortamı, tüm bağımlılıklar, RTX GPU için CUDA kütüphaneleri (cuBLAS/cuDNN), `%APPDATA%\TerminalAjani\` altında `config.yaml` ve `.env`, her terminalden çalışan `ajan` komutu, Başlat Menüsü ve masaüstü kısayolu.

### Gemini API erişimi

Ajanlar Google Gemini API'yi kullanır ([google-genai](https://pypi.org/project/google-genai/) SDK).

1. <https://aistudio.google.com/apikey> adresinden Google hesabınızla API anahtarı alın.
2. `%APPDATA%\TerminalAjani\.env` içine `GEMINI_API_KEY=...` yazın.
3. `ajan doctor` hesabınızda hangi Gemini modellerinin açık olduğunu listeler.

**Ücretsiz mi?** Gemini Developer API'nin ücretsiz katmanı var; Flash modelleri bu katmanda "Free of charge" olarak listeleniyor ([fiyatlandırma](https://ai.google.dev/gemini-api/docs/pricing)). Koşullar:

- Dakikalık ve günlük istek sınırları var; model ve hesaba göre değişiyor ve yalnızca [AI Studio](https://aistudio.google.com/rate-limit) içinde görünüyor ([sınırlar](https://ai.google.dev/gemini-api/docs/rate-limits)). Tek bir isteğiniz birkaç model çağrısı yapabilir (yönetici + uzman ajanlar + her araç adımı), bu yüzden sınıra beklenenden hızlı ulaşabilirsiniz. Sınır aşılınca ajan "kota/hız sınırı" mesajı verir.
- Ücretsiz katmanda gönderilen içerik Google ürünlerini geliştirmek için kullanılabilir. Ekran görüntüleri ve komut çıktıları da buna dahil.
- Pro modeller ücretsiz katmanda yok.

**Model:** varsayılan `gemini-3.8-flash`. Google'ın belgelerinde güncel Flash model adları sayfadan sayfaya farklı görünüyor (3.5 / 3.6 / 3.8); bu yüzden ajan ilk istekte hesabınızdaki modelleri sorgular, ayarlı model yoksa sırasıyla `gemini-3.6-flash`, `gemini-3.5-flash`, `gemini-3-flash-preview`, `gemini-3.5-flash-lite`, `gemini-2.5-flash` modellerinden ilk bulunana geçer. Değiştirmek için `config.yaml` → `gemini.model`.

İsterseniz Claude'a da geçebilirsiniz: `pip install -e ".[claude]"`, `llm.provider: claude` ve `ANTHROPIC_API_KEY` (ücretli).


## Telefondan kontrol

> **Prototip.** Android uygulaması prototip amaçlı geliştirilmiştir. Hazır APK yayımlanmaz (depoda ve Releases'ta yoktur); kaynaktan kendiniz derlersiniz: [Telefon uygulamasını derlemek](#telefon-uygulamasını-derlemek). Bu yolla oluşan APK, Android'in otomatik **hata ayıklama (debug) anahtarıyla** imzalı bir **debug derlemesidir**: kendi telefonunuzda denemek içindir, başkalarına dağıtmak veya Play Store için uygun değildir. Bilinen sonuçları:
>
> - Debug imzası APK'nın kimden geldiğini kanıtlamaz; farklı bir bilgisayarda derlenen sürüm eskisinin üzerine kurulmaz (uygulamayı silip yeniden eşleştirmeniz gerekir).
> - Debug derlemesinde, USB hata ayıklaması açık bir telefona kilidi açıkken bağlanan biri uygulamanın verilerini (eşleşme anahtarı dahil) okuyabilir. Telefonunuzda USB hata ayıklamasını kapalı tutun.

### Nasıl bağlanıyor (ek uygulama, hesap ya da modem ayarı yok)

Varsayılan olarak yalnızca **aynı Wi-Fi** üzerinden bağlanır. Ev dışından (mobil veri) erişim için `config.yaml` içinde `mobile.internet: true` yapıp uygulamayı yeniden başlatın.

```
Aynı Wi-Fi:   Telefon ──ws://192.168.x.x:47822──────────────────────────► Bilgisayar (ajan)
Ev dışında:   Telefon ──https://<rastgele>.trycloudflare.com──► Cloudflare ◄──giden bağlantı── Bilgisayar (cloudflared)
Adres bulma:  Bilgisayar ──şifreli güncel adres──► ntfy.sh ◄──okur── Telefon
```

- **Aynı Wi-Fi:** telefon bilgisayara yerel ağ üzerinden doğrudan bağlanır. İlk açılışta Windows Güvenlik Duvarı izin sorar: yalnızca **Özel ağlar** kutusunu işaretleyin.
- **Ev dışında (mobil veri, başka Wi-Fi; `mobile.internet: true` gerekir):** bilgisayar Cloudflare'in ücretsiz, hesapsız "quick tunnel" hizmetine **dışarı doğru** bir bağlantı açar (`cloudflared`; PATH'te yoksa ilk açılışta Cloudflare'in GitHub'daki resmi sürümünden `%APPDATA%\TerminalAjani\bin` içine indirilir ve GitHub'ın yayımladığı SHA-256 özetiyle doğrulanır, özet tutmazsa silinir). Modemde port açılmaz. Tünel adresi her açılışta değişir; telefon güncel adresi ntfy.sh üzerinden öğrenir.
- **Adres bulma (ntfy.sh):** bilgisayar güncel adreslerini eşleşme anahtarıyla şifreleyip ntfy.sh'ta tahmin edilemez bir başlığa yazar; telefon bağlanamadığında oradan okur. ntfy.sh yalnızca şifreli bir metin görür.
- Telefon önce son çalışan adresi, sonra Wi-Fi adreslerini, sonra tüneli dener.

### Kurulum

1. **APK'yı telefona kurun:** [derlediğiniz](#telefon-uygulamasını-derlemek) `app-debug.apk` dosyasını telefona atın (USB kablo, Google Drive veya kendinize e-posta), telefonda dosyaya dokunun. Android "bilinmeyen kaynaklardan yükleme" izni ister: o uygulama (Dosyalar/Drive) için bir kez izin verin. Play Protect "tanınmayan uygulama" uyarısı verebilir: **Yine de yükle**. (Uyarının sebebi APK'nın Play Store'dan gelmemesi ve debug anahtarıyla imzalı olması.)
2. **Eşleştirme:** bilgisayarda Terminal Ajanı → **Telefon** sekmesi → **Yeni eşleştirme QR'ı**. Telefonda Terminal Ajanı → **QR okut** → kamera izni verin → QR'ı okutun. Eşleşme ve bağlantı kendiliğinden kurulur. QR bilgisayar terminalinden de alınabilir: `ajan pair`.

İlk eşleştirmede telefon ile bilgisayar aynı Wi-Fi'da olmalı (internet erişimi açıksa, tünel adresi hazır olduktan sonra ev dışından da eşleşebilir; ilk açılışta indirme nedeniyle ~30 sn sürebilir). Kullanım için bilgisayarda Terminal Ajanı (veya `ajan daemon`) çalışıyor olmalı.

### Uygulamada neler var

- **Sohbet:** yazın ya da mikrofona basıp konuşun (ses bilgisayarınızdaki faster-whisper ile çevrilir). Hazır kısayollar: Chrome'u aç, GPU durumu, ekranda ne var, RAM'i kim yiyor, lofi müzik, sistem özeti. Ajanın attığı adımlar canlı görünür.
- **Onay kartı:** ajan bir şey yapmak istediğinde alttan açılır: ne yapılacağı, risk düzeyi, kalan süre. **Onayla** / **Bu oturumda hep izin ver** / **Reddet**. 120 sn içinde cevap yoksa reddedilir. Telefondan verilen işlerin onayı telefona gelir (eşleşmiş tüm telefonlara); bilgisayardan verilenlerinki bilgisayarda sorulur.
- **Terminal:** ajanın açtığı terminaller canlı akar; kendiniz terminal açıp komut yazabilirsiniz. Telefondan yazılan komut da ajan komutları gibi risk sınıflandırmasından ve onaydan geçer (kritik komutlar engellenir), denetim kaydına yazılır. Kapatmak için `mobile.terminal_approval: false`.
- **Sistem:** CPU, RAM, GPU kullanımı, sıcaklık, VRAM, güç, pil (2,5 sn'de bir; yalnızca bu sekme açıkken).
- **Tüm sistemi kapat:** Ayarlar'daki kırmızı düğme. Onay sorar; onaylarsanız süren görevler iptal olur, ajanın terminalleri kapanır, masaüstü uygulaması (ya da `ajan daemon`) kapanır. Telefondan yeniden açılamaz; bilgisayarda yeniden başlatmanız gerekir. Bilgisayarın kendisini kapatmaz.
- **Ayarlar:** acil kilit, görevleri durdur, kategori izinleri (telefondan yalnızca Sor / Kapalı seçilebilir; İzinli yalnızca bilgisayardan verilir, böylece telefon onay adımını kapatamaz), oturum izinlerini geri alma, bu telefonun eşleşmesini kaldırma.

### Güvenlik

- **Uçtan uca şifreleme:** QR kodu 256 bitlik rastgele bir anahtar taşır. Telefon ile bilgisayar arasındaki her mesaj bu anahtardan her bağlantıda yeniden türetilen oturum anahtarlarıyla AES-256-GCM ile şifrelenir (HKDF-SHA256, iki taraftan rastgele değer). Cloudflare, ntfy.sh veya aynı Wi-Fi'daki biri yalnızca şifreli veri ve trafik zamanlaması/boyutunu görür. Değiştirilmiş, tekrar gönderilmiş ya da sırası bozulmuş mesajda bağlantı kesilir.
- **Açık port:** modemde port açılmaz. Bilgisayar yalnızca yerel ağda 47822 portunu dinler (güvenlik duvarında yalnızca "Özel ağlar"a izin verin; kafe/otel gibi "Ortak" ağlarda kapalı kalır). İstemezseniz `config.yaml` → `mobile.lan: false`. İnternet erişimi açıksa tünel adresi herkese açık bir adrestir ama anahtar olmadan el sıkışma geçilemez.
- **QR kodu:** anahtarın kendisidir; tek kullanımlık, 10 dakika geçerli, 5 hatalı denemede iptal olur. Yalnızca masaüstü uygulamasında veya bilgisayar terminalinde (`ajan pair`) üretilir. **QR'ın fotoğrafını kimseyle paylaşmayın**; ekranınızı gören biri süresi dolmadan okutursa eşleşebilir (yeni cihaz Telefon sekmesindeki listede görünür).
- **Anahtar saklama:** cihaz anahtarı bilgisayarda `devices.json`, telefonda uygulamanın kendi deposunda durur (Android yedeğine alınmaz). Bilgisayarınızdaki dosyaları okuyabilen biri anahtarı da okuyabilir.
- **Erişimi kaldırma:** masaüstü → Telefon sekmesi → telefonu seçip **erişimini kaldır**. Bağlı telefon anında düşer, anahtarı geçersiz olur.
- **Tamamen kapatma:** `config.yaml` → `mobile.enabled: false` ile sunucu hiç başlamaz.
- Telefondan gelen her ajan işlemi, bilgisayardaki ile aynı izin kurallarına tabidir. Eşleştirme, başarısız bağlantı denemeleri, onay kararları ve telefondan yazılan terminal komutları denetim kaydına yazılır.
- **Telefon ele geçerse:** telefondan izinler gevşetilemez ("İzinli" yalnızca bilgisayardan), kritik komutlar telefondan da engellidir. Yine de kilidi açık telefonu eline geçiren biri onay verebilir; telefonda ekran kilidi kullanın ve telefonu kaybederseniz bilgisayardan erişimini kaldırın.
- **Sınırlar:** Cloudflare quick tunnel ücretsiz bir deneme hizmetidir: hizmet garantisi (SLA) yok, aynı anda en fazla 200 istek sınırı var, Cloudflare kuralları değiştirebilir. ntfy.sh de ücretsiz bir kamu hizmetidir; çalışmazsa telefon son bildiği adresle ve Wi-Fi ile bağlanmayı sürdürür.

### Telefon uygulamasını derlemek

Kaynak `mobile/` klasöründe (React 19, Vite, Tailwind CSS 4, motion, lucide ikonları; APK için Capacitor 9). Node.js 20+, JDK 21 ve Android SDK (platform 36) ile:

```powershell
cd mobile
npm install
npm run build                 # web dosyaları -> android/ projesine kopyalanır
cd android
.\gradlew.bat assembleDebug    # çıktı: app\build\outputs\apk\debug\app-debug.apk
```

Uygulama, yerel ağda `ws://` (şifreleme uygulama katmanında, yukarıdaki AES-256-GCM ile), ev dışında Cloudflare üzerinden HTTPS kullanır. Uygulama verisi Android yedeğine alınmaz (cihaz anahtarı Google Drive yedeğine gitmez).

### Prototipten dağıtıma

APK depoya eklenmez (`.gitignore`) ve şu an yayımlanmaz. Başkalarına dağıtmak istenirse önce yayın (release) derlemesi yapılıp size ait bir imza anahtarıyla imzalanmalıdır (`assembleRelease`). Aynı anahtar saklanmalıdır, yoksa sonraki sürümler eski kurulumun üzerine yüklenemez. Anahtar dosyası (`*.jks`, `*.keystore`) ve parolası asla depoya eklenmez.

## Kullanım

```powershell
ajan doctor                 # kurulumu kontrol et
ajan app                    # masaüstü uygulaması (+ yerel sunucu + telefon sunucusu)
ajan                        # terminalden sohbet (uygulama açıksa ona bağlanır)
ajan "chrome aç"            # tek seferlik
ajan daemon                 # arayüzsüz servis (onaylar CLI veya telefondan)
ajan pair                   # telefon eşleştirme kodu + terminalde QR (uygulama veya daemon açıkken)
```

Örnekler:

- `chrome a gir` / `youtube'da lofi müzik aç` / `github.com'a git` → anında (LLM'siz)
- `D:\Projeler\api klasöründe testleri çalıştır, aynı anda frontend'i derle` → iki ayrı terminalde paralel
- `GPU sıcaklığı ve VRAM kullanımı ne durumda?`
- `en çok RAM kullanan 10 işlemi göster`
- `ekranda ne var, hata mesajını oku`
- `masaüstündeki pdf'leri listele`

## İzinleri ayarlama

Masaüstü → **İzinler** sekmesi ya da `config.yaml`:

```yaml
permissions:
  categories:
    hardware.read: allow       # donanım okumayı artık sorma
    process.kill: deny         # işlem sonlandırmayı tamamen kapat
  allow_patterns:              # belirli işlemleri kalıcı izinli yap (regex)
    terminal.execute:
      - '^\[\w+\] git status$'
      - '^\[\w+\] nvidia-smi$'
```

## Bilinen sınırlar

- **Windows'ta henüz uçtan uca çalıştırılmadı.** Geliştirme ortamı Linux'tu: çekirdek, izin sistemi, ajan döngüsü, terminal yöneticisi (bash ve gerçek PowerShell 7 ile), yerel sunucu, CLI masaüstü arayüzü (ekransız modda) ve telefon uygulaması (masaüstü Chrome'da telefon ekran boyutunda; APK modu da tarayıcıda taklit edilerek) test edildi; Gemini (ve Claude) istek biçimi gerçek SDK ve yerel sahte sunucuyla doğrulandı; gerçek Gemini API ile denenmedi. Windows'a özgü kısımlar (Chrome/uygulama yolu bulma, Başlat Menüsü kısayolları, WMI, Windows PowerShell 5.1, cmd, CUDA ile ses tanıma, tepsi simgesi) ile gerçek Android telefonda APK (prototip), kamera ile QR okuma, gerçek Cloudflare tüneli ve ntfy.sh denenmedi (QR ile eşleşme ve şifreli bağlantı masaüstü Chrome'da sahte kamerayla, yerel ağ üzerinden test edildi). İlk çalıştırmada `ajan doctor` çıktısını kontrol edin.
- Windows'ta CPU sıcaklığı standart API ile okunamıyor (yönetici + üçüncü parti sürücü gerekir); GPU sıcaklığı okunur.
- Ajan terminalleri tam ekran/etkileşimli programları (vim, htop, şifre soran kurulumlar) desteklemez; `-y`/`--yes` gibi etkileşimsiz bayraklar kullanılır. Masaüstündeki terminal sekmesinden siz de komut yazabilirsiniz (bilgisayar başında yazdığınız komut onay istemez, kayda geçer).
- `/dur` ve `/kilit` tüm kanallardaki süren görevleri iptal eder.

## Geliştirme

```bash
pip install -e ".[dev,gui]"
python -m pytest -q
```

Proje yapısı:

```
src/terminal_ajani/
  core.py            çekirdek: araçlar + ajanlar + komutlar
  permissions.py     onay / izin yöneticisi
  safety.py          komut risk sınıflandırması, kritik desenler
  tools/             terminal, apps, hardware, processes, files, screen
  agents/            ajan döngüsü, istemler, Gemini/Claude istemcileri, hızlı komut ayrıştırıcı
  interfaces/        cli.py, gui.py (PySide6), voice.py
  mobile_server.py   telefon sunucusu (aiohttp, şifreli WebSocket, :47822)
  devices.py         bekleyen eşleşmeler ve cihaz anahtarları
  securechannel.py   uçtan uca şifreleme (QR anahtarı, AES-256-GCM)
  remote.py          Wi-Fi adresleri, Cloudflare tüneli, ntfy.sh adres yayını
  server.py          yerel kontrol sunucusu (127.0.0.1 + belirteç)
  runtime.py         çekirdek + yerel sunucu + telefon sunucusunu birlikte başlatır
  assets/            masaüstü simgesi
mobile/              telefon uygulamasının kaynağı (React 19, Vite, Tailwind 4, motion, Capacitor)
tests/               pytest testleri
```

## Güvenlik açığı bildirme

Bir güvenlik açığı bulursanız herkese açık issue açmak yerine GitHub'ın **Security → Report a vulnerability** (özel bildirim) özelliğini kullanın. Ayrıntı: [SECURITY.md](SECURITY.md).

## Lisans

[Apache License 2.0](LICENSE). Yazılım "OLDUĞU GİBİ" sunulur; hiçbir garanti verilmez ve yazarlar kullanımdan doğan zararlardan sorumlu tutulamaz (lisansın 7. ve 8. maddeleri).
