import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Android uygulaması (Capacitor) için dist-app'e derlenir; `npm run build` ardından `cap sync android` çalıştırır.
export default defineConfig({
  base: "/",
  plugins: [react(), tailwindcss()],
  build: {
    outDir: "dist-app",
    emptyOutDir: true,
    target: "es2022",
  },
});
