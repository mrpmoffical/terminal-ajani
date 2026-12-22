import clsx from "clsx";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";
import { createPortal } from "react-dom";
import { Lock, LogOut, OctagonX, Power, RotateCcw, ShieldCheck, Smartphone, Trash2, Unlock } from "lucide-react";
import { useAgent } from "../store";
import { Button, Card, SectionTitle, Segmented } from "./ui";

const OPTIONS = [
  { value: "ask" as const, label: "Sor", tone: "bg-violet-500/80" },
  { value: "allow" as const, label: "İzinli", tone: "bg-emerald-500/80" },
  { value: "deny" as const, label: "Kapalı", tone: "bg-rose-500/80" },
];

export function SettingsView() {
  const { state, send, command, clearChat, logout, shutdownSystem, link } = useAgent();
  const info = link();
  const [confirmOff, setConfirmOff] = useState(false);
  return (
    <div className="h-full overflow-y-auto no-scrollbar px-4 pb-8">
      <motion.button whileTap={{ scale: 0.98 }}
        onClick={() => command(state.locked ? "/kilitac" : "/kilit")}
        className={clsx("w-full rounded-3xl p-5 text-left border flex items-center gap-4 transition-colors",
          state.locked ? "bg-rose-500/15 border-rose-400/40" : "glass")}>
        <div className={clsx("size-14 rounded-2xl grid place-items-center",
          state.locked ? "bg-rose-500 text-white shadow-lg shadow-rose-500/40" : "bg-rose-500/15 text-rose-300")}>
          {state.locked ? <Lock size={26} /> : <OctagonX size={26} />}
        </div>
        <div className="flex-1">
          <div className="text-lg font-bold">{state.locked ? "Acil kilit AÇIK" : "Acil kilit"}</div>
          <div className="text-sm text-slate-400">
            {state.locked ? "Hiçbir işlem çalışmıyor. Kaldırmak için dokunun." : "Her şeyi anında durdurur ve yeni işlemleri engeller."}
          </div>
        </div>
        {state.locked && <Unlock size={20} className="text-slate-400" />}
      </motion.button>

      <div className="mt-3 grid grid-cols-2 gap-3">
        <Button variant="secondary" icon={<OctagonX size={17} />} onClick={() => command("/dur")}>Görevleri durdur</Button>
        <Button variant="secondary" icon={<RotateCcw size={17} />} onClick={() => { command("/yeni"); clearChat(); }}>Yeni sohbet</Button>
      </div>

      <motion.button whileTap={{ scale: 0.98 }} onClick={() => setConfirmOff(true)} disabled={state.conn !== "online"}
        className="mt-3 w-full rounded-3xl p-4 flex items-center gap-4 text-left border border-rose-400/25 bg-gradient-to-r from-rose-600/25 via-rose-500/10 to-transparent disabled:opacity-40">
        <div className="size-12 rounded-2xl bg-rose-500 text-white grid place-items-center shadow-lg shadow-rose-600/40"><Power size={22} /></div>
        <div className="flex-1">
          <div className="font-bold">Tüm sistemi kapat</div>
          <div className="text-sm text-slate-400">Bilgisayardaki ajanı, terminalleri ve bağlantıyı kapatır.</div>
        </div>
      </motion.button>

      <SectionTitle>İzinler</SectionTitle>
      <Card className="divide-y divide-white/[0.06]">
        {state.policies.map((p) => (
          <div key={p.category} className="p-4">
            <div className="mb-2.5 text-[14px] font-medium text-slate-200">{p.label}</div>
            <Segmented value={p.policy} options={OPTIONS}
              onChange={(v) => send({ type: "set_policy", category: p.category, policy: v })} />
          </div>
        ))}
      </Card>
      <p className="mt-2 px-1 text-xs text-slate-500">Önerilen: her şey "Sor". Telefondan yalnızca Sor veya Kapalı seçilebilir; "İzinli" yalnızca bilgisayardan verilir.</p>

      <SectionTitle action={state.grants.length > 0 && (
        <button onClick={() => command("/izinsifirla")} className="text-xs font-semibold text-rose-300">Hepsini geri al</button>
      )}>Bu oturumdaki izinler</SectionTitle>
      <Card className="p-4">
        {state.grants.length === 0 ? (
          <div className="flex items-center gap-2 text-sm text-slate-400"><ShieldCheck size={16} className="text-emerald-300" /> Kalıcı izin yok — her şey soruluyor.</div>
        ) : (
          <div className="flex flex-wrap gap-2">
            {state.grants.map((g) => (
              <span key={g.category + g.scope} className="rounded-full bg-white/[0.07] px-3 py-1.5 font-mono text-xs text-slate-300">{g.scope}</span>
            ))}
          </div>
        )}
      </Card>

      <SectionTitle>Bu telefon</SectionTitle>
      <Card className="p-4">
        <div className="flex items-center gap-3">
          <div className="size-11 rounded-2xl bg-cyan-500/15 text-cyan-300 grid place-items-center"><Smartphone size={20} /></div>
          <div className="flex-1">
            <div className="font-semibold">{state.deviceName || "Telefon"}</div>
            <div className="text-xs text-slate-400 truncate">
              {info?.last ? (info.last.includes("trycloudflare") ? "İnternet tüneli üzerinden" : "Aynı Wi-Fi üzerinden") : "—"} · uçtan uca şifreli
            </div>
          </div>
          <span className={clsx("text-xs font-semibold", state.conn === "online" ? "text-emerald-300" : "text-amber-300")}>
            {state.conn === "online" ? "Bağlı" : "Bağlanıyor"}
          </span>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-2">
          <Button variant="secondary" icon={<Trash2 size={16} />} onClick={clearChat}>Sohbeti sil</Button>
          <Button variant="danger" icon={<LogOut size={16} />}
            onClick={() => confirm("Bu telefonun eşleşmesi kaldırılsın mı? Tekrar QR okutmanız gerekir.") && logout(true)}>
            Eşleşmeyi kaldır
          </Button>
        </div>
      </Card>

      {createPortal(<AnimatePresence>
        {confirmOff && (
          <>
            <motion.div className="fixed inset-0 z-40 bg-black/60 backdrop-blur-sm" onClick={() => setConfirmOff(false)}
              initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} />
            <motion.div className="fixed inset-x-0 bottom-0 z-50 safe-bottom rounded-t-[32px] border-t border-white/10 bg-ink-900 px-5 pt-3 pb-6"
              initial={{ y: "100%" }} animate={{ y: 0 }} exit={{ y: "100%" }} transition={{ type: "spring", stiffness: 420, damping: 40 }}>
              <div className="mx-auto mb-5 h-1.5 w-12 rounded-full bg-white/15" />
              <div className="mx-auto mb-4 grid size-16 place-items-center rounded-full bg-rose-500/15 text-rose-300 ring-1 ring-rose-400/30"><Power size={28} /></div>
              <h3 className="text-center text-xl font-bold">Tüm sistem kapatılsın mı?</h3>
              <p className="mx-auto mt-2 max-w-sm text-center text-sm text-slate-400">
                Süren görevler iptal edilir, ajanın açtığı terminaller kapanır, masaüstü uygulaması kapanır.
                Telefondan yeniden açılamaz; bilgisayarda uygulamayı başlatmanız gerekir.
              </p>
              <div className="mt-6 grid gap-2.5">
                <Button variant="danger" className="!bg-rose-500 !text-white h-13" icon={<Power size={18} />}
                  onClick={() => { shutdownSystem(); setConfirmOff(false); }}>Evet, kapat</Button>
                <Button variant="secondary" onClick={() => setConfirmOff(false)}>Vazgeç</Button>
              </div>
            </motion.div>
          </>
        )}
      </AnimatePresence>, document.body)}
    </div>
  );
}
