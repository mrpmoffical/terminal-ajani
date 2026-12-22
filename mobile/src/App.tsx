import clsx from "clsx";
import { AnimatePresence, motion } from "motion/react";
import { Activity, Lock, MessageCircle, Settings, SquareTerminal } from "lucide-react";
import { useState } from "react";
import { ApprovalSheet } from "./components/ApprovalSheet";
import { ChatView } from "./components/ChatView";
import { PairScreen } from "./components/PairScreen";
import { AppIcon } from "./components/AppIcon";
import { SettingsView } from "./components/SettingsView";
import { ShutdownOverlay } from "./components/ShutdownOverlay";
import { SystemView } from "./components/SystemView";
import { TerminalsView } from "./components/TerminalsView";
import { useAgent } from "./store";

const TABS = [
  { id: "chat", label: "Sohbet", icon: MessageCircle },
  { id: "terminals", label: "Terminal", icon: SquareTerminal },
  { id: "system", label: "Sistem", icon: Activity },
  { id: "settings", label: "Ayarlar", icon: Settings },
] as const;
type Tab = (typeof TABS)[number]["id"];

function StatusPill() {
  const { state } = useAgent();
  const map = {
    online: ["bg-emerald-400", "Bağlı"],
    connecting: ["bg-amber-300 animate-pulse", "Bağlanıyor"],
    offline: ["bg-rose-400", "Bağlantı yok"],
  } as const;
  const [dot, label] = map[state.conn];
  return (
    <div className="flex items-center gap-2 rounded-full bg-white/[0.06] border border-white/10 px-3 h-8 text-xs font-semibold text-slate-300">
      <span className={clsx("size-2 rounded-full", dot)} />{label}
    </div>
  );
}

export default function App() {
  const { state } = useAgent();
  const [tab, setTab] = useState<Tab>("chat");
  if (!state.token) return <PairScreen />;
  const terminalCount = Object.keys(state.terminals).length;
  const title = { chat: "Terminal Ajanı", terminals: "Terminaller", system: "Sistem", settings: "Ayarlar" }[tab];

  return (
    <div className="aurora relative flex h-full flex-col">
      <header className="relative z-10 safe-top px-4 pb-3 flex items-center gap-3">
        <AppIcon className="size-9 rounded-xl shadow-lg shadow-violet-500/30" />
        <h1 className="text-[19px] font-bold tracking-tight flex-1">{title}</h1>
        {state.locked && (
          <span className="flex items-center gap-1 rounded-full bg-rose-500/20 border border-rose-400/40 px-2.5 h-8 text-xs font-bold text-rose-200">
            <Lock size={13} /> Kilitli
          </span>
        )}
        <StatusPill />
      </header>

      <main className="relative z-10 min-h-0 flex-1">
        <AnimatePresence mode="wait">
          <motion.div key={tab} className="h-full"
            initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.18 }}>
            {tab === "chat" && <ChatView />}
            {tab === "terminals" && <TerminalsView />}
            {tab === "system" && <SystemView />}
            {tab === "settings" && <SettingsView />}
          </motion.div>
        </AnimatePresence>
      </main>

      <nav className="relative z-10 safe-bottom px-3 pt-2">
        <div className="glass grid grid-cols-4 rounded-[26px] p-1.5">
          {TABS.map((t) => {
            const on = tab === t.id;
            return (
              <button key={t.id} onClick={() => setTab(t.id)} className="relative h-14 rounded-[20px]">
                {on && <motion.span layoutId="tab-bg" className="absolute inset-0 rounded-[20px] bg-white/[0.09]"
                  transition={{ type: "spring", stiffness: 500, damping: 38 }} />}
                <span className={clsx("relative flex flex-col items-center gap-1 text-[11px] font-semibold",
                  on ? "text-white" : "text-slate-500")}>
                  <span className="relative">
                    <t.icon size={21} strokeWidth={on ? 2.4 : 2} className={on ? "text-violet-300" : ""} />
                    {t.id === "terminals" && terminalCount > 0 && (
                      <span className="absolute -right-2 -top-1.5 grid min-w-4 h-4 place-items-center rounded-full bg-cyan-400 px-1 text-[10px] font-bold text-ink-950">{terminalCount}</span>
                    )}
                  </span>
                  {t.label}
                </span>
              </button>
            );
          })}
        </div>
      </nav>

      <ApprovalSheet />
      <ShutdownOverlay />
    </div>
  );
}
