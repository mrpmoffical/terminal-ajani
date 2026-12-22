import type { CapacitorConfig } from "@capacitor/cli";

const config: CapacitorConfig = {
  appId: "com.terminalajani.app",
  appName: "Terminal Ajanı",
  webDir: "dist-app",
  backgroundColor: "#070b14",
  plugins: {
    // Koyu arayüz: durum çubuğu yazıları açık renk; çentik/alt çubuk boşlukları sayfaya env(safe-area-*) olarak gelir.
    SystemBars: { style: "DARK", initialViewportFitValueHint: "cover" },
  },
  android: {
    // Aynı Wi-Fi'da bilgisayara ws://192.168.x.x ile bağlanılır. Taşıma katmanı şifresiz olsa da
    // her mesaj uygulama içinde uçtan uca şifrelenir (src/crypto.ts).
    allowMixedContent: true,
  },
};

export default config;
