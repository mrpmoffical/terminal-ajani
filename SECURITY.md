# Güvenlik politikası

## Açık bildirme

Güvenlik açıklarını herkese açık issue olarak **açmayın**. Deponun **Security** sekmesinden **Report a vulnerability** ile özel olarak bildirin. Bildirime şunları ekleyin: etkilenen sürüm, adımlar, beklenen ve gerçekleşen davranış.

Bu kişisel bir projedir; yanıt süresi garanti edilmez.

## Kapsam

Özellikle şu alanlardaki bulgular önemlidir:

- Onay adımını atlayarak bilgisayarda komut çalıştırma (izin yöneticisi, risk sınıflandırması, telefon kanalı)
- Telefon bağlantısının şifrelemesi veya eşleştirme (`securechannel.py`, `mobile/src/crypto.ts`, `mobile/src/link.ts`)
- Yerel kontrol sunucusu belirteci (`server.py`)
- `cloudflared` indirme ve doğrulama (`remote.py`)

## Bilinen sınırlar

- Telefon protokolü bu projeye özgüdür ve bağımsız bir denetimden geçmemiştir.
- Onaylanan bir komut, Windows kullanıcınızın tüm yetkileriyle çalışır.
- Kilidi açık ve eşleşmiş bir telefona erişen kişi onay verebilir.
- Bilgisayardaki dosyaları okuyabilen biri `devices.json` içindeki cihaz anahtarlarını okuyabilir.
