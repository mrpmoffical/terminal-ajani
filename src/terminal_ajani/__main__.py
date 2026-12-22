"""Komut satırı giriş noktası: `ajan`.

  ajan                 -> REPL (masaüstü uygulaması açıksa ona bağlanır)
  ajan "chrome aç"     -> tek seferlik komut
  ajan app             -> masaüstü uygulaması (+ telefon sunucusu)
  ajan daemon          -> arayüzsüz arka plan servisi (+ telefon sunucusu)
  ajan pair            -> telefon eşleştirme QR kodu (uygulama veya daemon açıkken)
  ajan init            -> yapılandırma dosyalarını oluştur
  ajan doctor          -> kurulum kontrolü
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import shutil
import sys
from importlib import resources

from .config import app_dir, load_config


def cmd_init() -> None:
    home = app_dir()
    home.mkdir(parents=True, exist_ok=True)
    for name, target in (("config.example.yaml", "config.yaml"), ("env.example", ".env")):
        dest = home / target
        if dest.exists():
            print(f"Zaten var: {dest}")
            continue
        src = resources.files("terminal_ajani").joinpath("templates", name)
        dest.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"Oluşturuldu: {dest}")
    print("\nŞimdi .env içine anahtarları yazın ve config.yaml'ı düzenleyin. Sonra: ajan doctor")


def cmd_doctor() -> None:
    cfg = load_config()
    ok = lambda b: "✓" if b else "✗"  # noqa: E731
    print(f"Yapılandırma klasörü: {cfg.home}")
    print(f"{ok(cfg.path is not None)} config.yaml {'bulundu' if cfg.path else 'yok (ajan init)'}")
    provider = cfg.get("llm.provider", "gemini")
    print(f"Yapay zekâ sağlayıcısı: {provider}")
    if provider == "gemini":
        key = cfg.gemini_api_key
        print(f"{ok(bool(key))} GEMINI_API_KEY {'ayarlı' if key else 'yok (https://aistudio.google.com/apikey)'}")
        if key:
            try:
                from google import genai

                # İstemci değişkende tutulmalı: geçici nesne çöp toplanınca bağlantıyı kapatıyor.
                client = genai.Client(api_key=key)
                names = sorted(
                    (m.name or "").removeprefix("models/") for m in client.models.list()
                    if "gemini" in (m.name or "")
                    and "generateContent" in (getattr(m, "supported_actions", None) or ["generateContent"])
                )
                want = cfg.get("gemini.model")
                print(f"{ok(want in names)} Model '{want}' {'hesapta var' if want in names else 'hesapta YOK; otomatik yedek seçilecek'}")
                print("  Kullanılabilir Gemini modelleri: " + ", ".join(n for n in names if "flash" in n or "pro" in n))
            except Exception as exc:
                print(f"✗ Gemini API'ye erişilemedi: {exc}")
    else:
        has_key = bool(cfg.anthropic_api_key) or shutil.which("ant") is not None
        print(f"{ok(has_key)} Claude kimlik bilgisi: {'var' if has_key else 'yok'}")
    for mod, label in (("google.genai", "google-genai SDK"), ("PySide6", "masaüstü arayüzü [gui]"),
                       ("aiohttp", "telefon sunucusu"), ("faster_whisper", "ses tanıma [voice]"),
                       ("pynvml", "NVIDIA GPU okuma [gpu]"), ("mss", "ekran görüntüsü [screen]")):
        try:
            __import__(mod)
            print(f"✓ {label}")
        except ImportError:
            print(f"✗ {label} kurulu değil")
    from .tools.hardware import gpu_info
    gpus = gpu_info()
    print(f"{ok(bool(gpus))} GPU: {gpus[0]['name'] + ' ' + str(gpus[0]['vram_total_gb']) + ' GB' if gpus else 'okunamadı'}")
    from .tools.apps import AppLauncher
    chrome = AppLauncher().resolve("chrome")
    print(f"{ok(bool(chrome))} Chrome: {chrome.target if chrome else 'bulunamadı (apps.aliases ile ekleyin)'}")
    from .tools.terminal import resolve_shell
    try:
        print(f"✓ Varsayılan kabuk: {resolve_shell(cfg.get('terminal.default_shell', 'auto'))}")
    except Exception as exc:
        print(f"✗ Kabuk: {exc}")
    from .remote import find_cloudflared, lan_addresses
    lan = lan_addresses()
    print(f"{ok(bool(lan))} Yerel ağ adresi (aynı Wi-Fi'dan telefon): {', '.join(lan) or 'bulunamadı'}")
    cf = find_cloudflared(cfg)
    if cfg.get("mobile.internet", False):
        print(f"{ok(True)} Ev dışından erişim (Cloudflare tüneli): "
              f"{cf or 'cloudflared ilk açılışta otomatik indirilecek'}")
    else:
        print("- Ev dışından erişim kapalı; açmak için config.yaml → mobile.internet: true")
    print("Kategori izinleri:", cfg.get("permissions.categories"))


def cmd_pair(cfg) -> None:
    from .server import IPCClient

    async def fetch():
        client = IPCClient(cfg.get("server.host"), int(cfg.get("server.port")),
                           cfg.token_path.read_text(encoding="utf-8").strip())
        await client.connect()
        await client.send({"type": "pair_code"})
        msg = await client.recv()
        await client.close()
        return msg

    try:
        msg = asyncio.run(fetch())
    except Exception:
        print("Ajan çalışmıyor. Önce masaüstü uygulamasını (ajan app) veya ajan daemon'u başlatın.")
        return
    if msg.get("type") != "pair_code":
        print(msg.get("text", "Eşleştirme kodu alınamadı (telefon sunucusu kapalı olabilir)."))
        return
    info = msg["data"]
    import qrcode

    qr = qrcode.QRCode(border=1)
    qr.add_data(info["qr"])
    qr.print_ascii(invert=True)
    print("\nTelefondaki Terminal Ajanı uygulamasında 'QR okut' ile okutun.")
    print(f"Tek kullanımlık, {info['minutes']:.0f} dk geçerli. Bu QR bir anahtar içerir: kimseyle paylaşmayın.")
    print(f"Aynı Wi-Fi: {', '.join(info['lan']) or '-'}   İnternet tüneli: {info['tunnel'] or info['tunnel_status']}")



def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    sub_cmds = {"app", "daemon", "init", "doctor", "cli", "pair"}
    if argv and argv[0] in sub_cmds:
        parser = argparse.ArgumentParser(prog="ajan")
        parser.add_argument("command", choices=sorted(sub_cmds))
        parser.add_argument("prompt", nargs="*")
        parser.add_argument("--config")
        parser.add_argument("--standalone", action="store_true", help="CLI: masaüstü uygulamasına bağlanma")
        args = parser.parse_args(argv)
        if args.command == "init":
            return cmd_init()
        if args.command == "doctor":
            return cmd_doctor()
        cfg = load_config(args.config)
        if args.command == "app":
            from .interfaces.gui import run_gui
            return run_gui(cfg)
        if args.command == "pair":
            return cmd_pair(cfg)
        if args.command == "daemon":
            from .runtime import run_daemon
            try:
                asyncio.run(run_daemon(cfg))
            except KeyboardInterrupt:
                pass
            return
        from .interfaces.cli import run_cli
        return run_cli(cfg, [" ".join(args.prompt)] if args.prompt else None, args.standalone)

    standalone = "--standalone" in argv
    rest = [a for a in argv if a != "--standalone"]
    from .interfaces.cli import run_cli
    run_cli(load_config(), [" ".join(rest)] if rest else None, standalone)


if __name__ == "__main__":
    main()
