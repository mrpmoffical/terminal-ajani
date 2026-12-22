import { AnimatePresence, motion } from "motion/react";
import { Bot, Check, Repeat, ShieldAlert, ShieldQuestion, X } from "lucide-react";
import { useEffect, useState } from "react";
import { useAgent } from "../store";
import type { ApprovalRequest } from "../types";
import { Button, RiskBadge } from "./ui";

function Countdown({ req }: { req: ApprovalRequest }) {
  const total = req.timeout * 1000;
  const [left, setLeft] = useState(total - (Date.now() - req.receivedAt));
  useEffect(() => {
    const t = setInterval(() => setLeft(total - (Date.now() - req.receivedAt)), 250);
    return () => clearInterval(t);
  }, [req.id]);
  const pct = Math.max(0, Math.min(1, left / total));
  return (
    <div className="mt-4">
      <div className="h-1.5 rounded-full bg-white/10 overflow-hidden">
        <div className="h-full rounded-full brand-gradient transition-[width] duration-300" style={{ width: `${pct * 100}%` }} />
      </div>
      <div className="mt-1.5 text-xs text-slate-500">{Math.max(0, Math.ceil(left / 1000))} sn içinde yanıt yoksa reddedilir</div>
    </div>
  );
}

export function ApprovalSheet() {
  const { state, decide } = useAgent();
  const req = state.approvals[0];
  const critical = req?.risk === "critical";

  return (
    <AnimatePresence>
      {req && (
        <>
          <motion.div key="bg" className="fixed inset-0 z-40 bg-black/60 backdrop-blur-sm"
            initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} />
          <motion.div key={req.id}
            className="fixed inset-x-0 bottom-0 z-50 rounded-t-[32px] border-t border-white/10 bg-ink-900/95 backdrop-blur-2xl px-5 pt-3 safe-bottom shadow-[0_-20px_60px_rgba(0,0,0,.5)]"
            initial={{ y: "100%" }} animate={{ y: 0 }} exit={{ y: "100%" }}
            transition={{ type: "spring", stiffness: 320, damping: 32 }}>
            <div className="mx-auto mb-4 h-1.5 w-12 rounded-full bg-white/15" />
            <div className="flex items-center gap-3">
              <div className={`size-12 rounded-2xl grid place-items-center ${critical || req.risk === "high" ? "bg-rose-500/15 text-rose-300" : "bg-violet-500/15 text-violet-300"}`}>
                {critical || req.risk === "high" ? <ShieldAlert size={24} /> : <ShieldQuestion size={24} />}
              </div>
              <div className="flex-1">
                <div className="text-lg font-bold">Onayınız gerekiyor</div>
                <div className="text-sm text-slate-400">{req.category_label}</div>
              </div>
              {state.approvals.length > 1 && (
                <span className="rounded-full bg-white/10 px-2.5 py-1 text-xs font-semibold">+{state.approvals.length - 1}</span>
              )}
            </div>

            <div className="mt-4 rounded-2xl border border-white/10 bg-black/40 p-4 font-mono text-[14px] leading-relaxed text-cyan-100 break-words">
              {req.summary}
            </div>
            {req.details && (
              <div className="mt-2 max-h-28 overflow-y-auto rounded-2xl bg-white/[0.03] p-3 text-[12.5px] text-slate-400 whitespace-pre-wrap">
                {req.details}
              </div>
            )}
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <RiskBadge risk={req.risk} label={req.risk_label} />
              <span className="inline-flex items-center gap-1.5 rounded-full bg-white/[0.06] px-2.5 py-1 text-xs text-slate-400">
                <Bot size={12} /> {req.agent}
              </span>
            </div>
            <Countdown req={req} />

            <div className="mt-5 grid gap-2.5 pb-3">
              <Button variant="success" icon={<Check size={19} strokeWidth={2.8} />} onClick={() => decide(req.id, "once")}>
                Onayla
              </Button>
              {!critical && req.scope && (
                <Button variant="secondary" icon={<Repeat size={17} />} onClick={() => decide(req.id, "session")}>
                  <span className="truncate">Bu oturumda hep izin ver · <span className="font-mono text-slate-300">{req.scope.slice(0, 22)}</span></span>
                </Button>
              )}
              <Button variant="danger" icon={<X size={19} strokeWidth={2.8} />} onClick={() => decide(req.id, "deny")}>
                Reddet
              </Button>
            </div>
          </motion.div>
        </>
      )}
    </AnimatePresence>
  );
}
