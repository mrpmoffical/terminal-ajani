import { AnimatePresence, motion } from "motion/react";
import { Laptop, Loader2, QrCode, ScanLine, ShieldCheck, Wifi } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { useAgent } from "../store";
import { AppIcon } from "./AppIcon";
import { QrScanner } from "./QrScanner";
import { Button, Card } from "./ui";

function guessDeviceName() {
  const ua = navigator.userAgent;
  const m = ua.match(/Android [\d.]+; ([^;)]+)/);
  if (m) return m[1].replace(/Build.*$/, "").trim().slice(0, 30);
  return /iPhone/.test(ua) ? "iPhone" : "Telefon";
}

export function PairScreen() {
  const { pair } = useAgent();
  const [busy, setBusy] = useState(false);
  const [scanning, setScanning] = useState(false);

  const onScan = async (text: string) => {
    setScanning(false);
    setBusy(true);
    try {
      await pair(text, guessDeviceName());
      toast.success("Eşleşme tamam! Artık bilgisayarınızı buradan yönetebilirsiniz.");
    } catch (e: any) {
      toast.error(e.message || "Eşleşme başarısız");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="aurora relative min-h-full flex flex-col safe-top safe-bottom px-6">
      <div className="relative z-10 flex-1 flex flex-col justify-center gap-8 py-10">
        <motion.div initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} className="text-center">
          <motion.div
            initial={{ scale: 0.6, rotate: -10 }} animate={{ scale: 1, rotate: 0 }}
            transition={{ type: "spring", stiffness: 200, damping: 14 }}
            className="mx-auto mb-6 size-24 rounded-[28px] shadow-2xl shadow-cyan-500/20">
            <AppIcon className="size-24 rounded-[28px]" />
          </motion.div>
          <h1 className="text-3xl font-bold tracking-tight">
            Terminal <span className="text-gradient">Ajanı</span>
          </h1>
          <p className="mt-2 text-slate-400">Bilgisayarınız artık cebinizde.</p>
        </motion.div>

        <Card className="p-5">
          <div className="flex items-center gap-3 mb-4">
            <div className="size-10 rounded-2xl bg-violet-500/15 grid place-items-center text-violet-300"><QrCode size={20} /></div>
            <div>
              <div className="font-semibold">Tek adımda eşleşin</div>
              <div className="text-sm text-slate-400">Hesap, şifre, ek uygulama yok</div>
            </div>
          </div>
          <ol className="space-y-3 text-[15px] text-slate-300 mb-5">
            <li className="flex gap-3"><Laptop size={18} className="mt-0.5 shrink-0 text-aqua-400" />
              <span>Bilgisayarda Terminal Ajanı → <b className="text-white">Telefon</b> sekmesi → <b className="text-white">Yeni eşleştirme QR'ı</b>.</span></li>
            <li className="flex gap-3"><ScanLine size={18} className="mt-0.5 shrink-0 text-aqua-400" />
              <span>Aşağıdaki düğmeye basıp QR'ı okutun.</span></li>
            <li className="flex gap-3"><Wifi size={18} className="mt-0.5 shrink-0 text-aqua-400" />
              <span>Telefon ve bilgisayar aynı Wi-Fi'da olmalı. Mobil veriden bağlanmak için bilgisayarda internet erişimini açın.</span></li>
          </ol>
          <Button className="w-full h-14 text-[17px]" icon={busy ? <Loader2 size={20} className="animate-spin" /> : <ScanLine size={20} />}
            disabled={busy} onClick={() => setScanning(true)}>
            {busy ? "Bağlanıyor…" : "QR okut"}
          </Button>
        </Card>

        <p className="flex items-center justify-center gap-2 text-center text-xs text-slate-500">
          <ShieldCheck size={14} className="shrink-0" /> QR'daki anahtarla uçtan uca şifreli; aradaki hiçbir sunucu içeriği göremez.
        </p>
      </div>
      <AnimatePresence>{scanning && <QrScanner onResult={onScan} onClose={() => setScanning(false)} />}</AnimatePresence>
    </div>
  );
}
