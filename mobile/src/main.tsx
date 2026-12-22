import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "./index.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Toaster } from "sonner";
import App from "./App";
import { AgentProvider } from "./store";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AgentProvider>
      <App />
      <Toaster position="top-center" theme="dark" richColors
        toastOptions={{ style: { borderRadius: 18, background: "rgba(18,26,46,.92)", border: "1px solid rgba(255,255,255,.1)" } }} />
    </AgentProvider>
  </StrictMode>,
);
