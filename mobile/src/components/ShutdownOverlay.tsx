import { motion } from "motion/react";
import { Power } from "lucide-react";
import { useAgent } from "../store";

/** Telefondan "tüm sistemi kapat" sonrası gösterilir; bilgisayarda uygulama yeniden açılınca kendiliğinden kalkar. */
export function ShutdownOverlay() {
  const { state } = useAgent();
  if (!state.systemOff) return null;
  return (
    <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }}
      className="fixed inset-0 z-40 grid place-items-center bg-ink-950/90 backdrop-blur-xl px-8 text-center">
      <div>
        <div className="mx-auto mb-6 grid size-24 place-items-center rounded-full bg-rose-500/15 text-rose-300 ring-1 ring-rose-400/30">
          <Power size={40} />
        </div>
        <h2 className="text-2xl font-bold">Sistem kapatıldı</h2>
        <p className="mt-3 text-slate-400">
          Bilgisayardaki Terminal Ajanı, terminaller ve telefon bağlantısı kapandı.
          Yeniden başlatmak için bilgisayarda uygulamayı açın; bu ekran kendiliğinden kapanır.
        </p>
      </div>
    </motion.div>
  );
}
