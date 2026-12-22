import jsQR from "jsqr";
import { motion } from "motion/react";
import { X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

/** Kamerayla QR okur (jsQR, tamamen cihaz üzerinde). Bulunca onResult çağrılır. */
export function QrScanner({ onResult, onClose }: { onResult: (text: string) => void; onClose: () => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [error, setError] = useState("");
  const cb = useRef(onResult);
  cb.current = onResult;

  useEffect(() => {
    let stream: MediaStream | null = null;
    let raf = 0;
    let done = false;
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d", { willReadFrequently: true })!;

    const tick = () => {
      const v = video.current;
      if (done || !v) return;
      if (v.readyState >= 2 && v.videoWidth) {
        const scale = Math.min(1, 640 / v.videoWidth);
        canvas.width = Math.round(v.videoWidth * scale);
        canvas.height = Math.round(v.videoHeight * scale);
        ctx.drawImage(v, 0, 0, canvas.width, canvas.height);
        const img = ctx.getImageData(0, 0, canvas.width, canvas.height);
        const code = jsQR(img.data, img.width, img.height, { inversionAttempts: "dontInvert" });
        if (code?.data) {
          done = true;
          navigator.vibrate?.(40);
          cb.current(code.data);
          return;
        }
      }
      raf = requestAnimationFrame(tick);
    };

    navigator.mediaDevices?.getUserMedia({ video: { facingMode: "environment" }, audio: false })
      .then((s) => {
        stream = s;
        if (video.current) {
          video.current.srcObject = s;
          video.current.play().catch(() => {});
        }
        raf = requestAnimationFrame(tick);
      })
      .catch(() => setError("Kameraya erişilemedi. Ayarlardan kamera iznini verin ya da adresi ve kodu elle girin."));

    return () => {
      done = true;
      cancelAnimationFrame(raf);
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, []);

  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
      className="fixed inset-0 z-50 bg-black">
      <video ref={video} playsInline muted className="absolute inset-0 size-full object-cover" />
      <div className="absolute inset-0 grid place-items-center">
        <div className="relative size-64 rounded-[32px] shadow-[0_0_0_9999px_rgba(0,0,0,0.55)]">
          {["left-0 top-0 border-l-4 border-t-4 rounded-tl-[32px]", "right-0 top-0 border-r-4 border-t-4 rounded-tr-[32px]",
            "left-0 bottom-0 border-l-4 border-b-4 rounded-bl-[32px]", "right-0 bottom-0 border-r-4 border-b-4 rounded-br-[32px]"]
            .map((c) => <span key={c} className={`absolute size-12 border-violet-300 ${c}`} />)}
          <motion.span className="absolute inset-x-6 h-0.5 rounded-full bg-cyan-300 shadow-[0_0_16px_2px_rgba(103,232,249,.7)]"
            animate={{ top: ["12%", "88%", "12%"] }} transition={{ duration: 2.4, repeat: Infinity, ease: "easeInOut" }} />
        </div>
      </div>
      <div className="absolute inset-x-0 top-0 safe-top flex items-center justify-between px-5 pt-4">
        <div className="text-lg font-semibold">QR kodu okutun</div>
        <button onClick={onClose} className="size-11 grid place-items-center rounded-full bg-white/15 backdrop-blur"><X size={22} /></button>
      </div>
      <p className="absolute inset-x-0 bottom-0 safe-bottom px-8 pb-10 text-center text-sm text-slate-300">
        {error || "Bilgisayarda Terminal Ajanı → Telefon sekmesindeki QR kodu çerçeveye getirin."}
      </p>
    </motion.div>
  );
}
