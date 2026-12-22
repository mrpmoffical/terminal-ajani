import clsx from "clsx";
import { motion } from "motion/react";
import { CornerDownLeft, Plus, SquareTerminal, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useAgent } from "../store";
import { Button } from "./ui";

export function TerminalsView() {
  const { state, send } = useAgent();
  const list = Object.values(state.terminals);
  const [active, setActive] = useState<string | null>(null);
  const [cmd, setCmd] = useState("");
  const outRef = useRef<HTMLDivElement>(null);
  const current = list.find((t) => t.id === active) ?? list[0];

  useEffect(() => {
    outRef.current?.scrollTo({ top: outRef.current.scrollHeight });
  }, [current?.lines.length, current?.id]);

  if (!list.length) {
    return (
      <div className="flex h-full flex-col items-center justify-center px-8 text-center">
        <div className="size-20 rounded-[26px] glass grid place-items-center text-cyan-300 mb-5"><SquareTerminal size={34} /></div>
        <h3 className="text-xl font-bold">Açık terminal yok</h3>
        <p className="mt-2 text-slate-400 text-[15px]">Ajan bir komut çalıştırdığında terminaller burada canlı görünür. Kendiniz de açabilirsiniz.</p>
        <Button className="mt-6" icon={<Plus size={18} />} onClick={() => send({ type: "terminal_create" })}>Yeni terminal</Button>
      </div>
    );
  }

  const run = () => {
    if (!cmd.trim() || !current) return;
    send({ type: "terminal_command", terminal_id: current.id, command: cmd.trim() });
    setCmd("");
  };

  return (
    <div className="flex h-full flex-col px-3 pb-2">
      <div className="flex gap-2 overflow-x-auto no-scrollbar py-1">
        {list.map((t) => (
          <motion.button key={t.id} whileTap={{ scale: 0.95 }} onClick={() => setActive(t.id)}
            className={clsx("flex shrink-0 items-center gap-2 rounded-2xl px-3.5 h-10 text-sm font-semibold border",
              current?.id === t.id ? "brand-gradient border-transparent text-white" : "bg-white/[0.05] border-white/10 text-slate-300")}>
            <span className={clsx("size-2 rounded-full", t.busy_with ? "bg-amber-300 animate-pulse" : "bg-emerald-300")} />
            {t.name}
            <span className="text-[11px] font-medium opacity-70">{t.shell}</span>
          </motion.button>
        ))}
        <button onClick={() => send({ type: "terminal_create" })}
          className="grid size-10 shrink-0 place-items-center rounded-2xl border border-dashed border-white/20 text-slate-400">
          <Plus size={18} />
        </button>
      </div>

      {current && (
        <div className="mt-2 flex min-h-0 flex-1 flex-col overflow-hidden rounded-3xl border border-white/10 bg-[#05070d]">
          <div className="flex items-center gap-2 border-b border-white/[0.06] px-4 py-2.5">
            <span className="size-2.5 rounded-full bg-rose-400/80" /><span className="size-2.5 rounded-full bg-amber-300/80" />
            <span className="size-2.5 rounded-full bg-emerald-400/80" />
            <span className="ml-2 truncate font-mono text-xs text-slate-500">{current.cwd}</span>
            <button onClick={() => send({ type: "terminal_close", terminal_id: current.id })}
              className="ml-auto grid size-7 place-items-center rounded-lg text-slate-500 active:bg-white/10"><X size={15} /></button>
          </div>
          <div ref={outRef} className="flex-1 overflow-y-auto px-4 py-3 font-mono text-[12.5px] leading-[1.55] text-slate-300 whitespace-pre-wrap break-all">
            {current.lines.length ? current.lines.map((l, i) => (
              <div key={i} className={l.startsWith("❯ ") ? "text-cyan-300 font-semibold mt-1" : ""}>{l || "\u00a0"}</div>
            )) : <span className="text-slate-600">Henüz çıktı yok</span>}
          </div>
          <div className="flex items-center gap-2 border-t border-white/[0.06] p-2">
            <span className="pl-2 font-mono text-cyan-300">❯</span>
            <input value={cmd} onChange={(e) => setCmd(e.target.value)} onKeyDown={(e) => e.key === "Enter" && run()}
              placeholder="Komut yazın (onay sorulur)"
              autoCapitalize="off" autoCorrect="off" spellCheck={false}
              className="h-10 flex-1 bg-transparent font-mono text-[14px] outline-none placeholder:text-slate-600" />
            <motion.button whileTap={{ scale: 0.9 }} onClick={run}
              className="grid size-10 place-items-center rounded-xl bg-white/[0.08] text-slate-200"><CornerDownLeft size={17} /></motion.button>
          </div>
        </div>
      )}
    </div>
  );
}
