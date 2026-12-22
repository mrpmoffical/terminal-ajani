import clsx from "clsx";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { AnimatePresence, motion } from "motion/react";
import {
  ArrowUp, Check, Cpu, Globe, Loader2, MemoryStick, Mic, MonitorSmartphone, Music2, Sparkles, Square,
  SquareTerminal, X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { useAgent } from "../store";
import type { ChatMessage } from "../types";

const QUICK = [
  { icon: Globe, label: "Chrome'u aç", text: "chrome aç", tone: "from-sky-500/25 to-blue-500/10 text-sky-300" },
  { icon: Cpu, label: "GPU durumu", text: "GPU sıcaklığı, kullanımı ve VRAM durumu nedir?", tone: "from-emerald-500/25 to-teal-500/10 text-emerald-300" },
  { icon: MonitorSmartphone, label: "Ekranda ne var?", text: "Ekran görüntüsü al ve ekranda ne olduğunu kısaca anlat", tone: "from-violet-500/25 to-fuchsia-500/10 text-violet-300" },
  { icon: MemoryStick, label: "RAM'i kim yiyor?", text: "En çok RAM kullanan 8 işlemi listele", tone: "from-amber-500/25 to-orange-500/10 text-amber-300" },
  { icon: Music2, label: "Lofi müzik", text: "youtube'da lofi müzik aç", tone: "from-rose-500/25 to-pink-500/10 text-rose-300" },
  { icon: SquareTerminal, label: "Sistem özeti", text: "Bilgisayarın genel durumunu özetle: CPU, RAM, disk, pil", tone: "from-cyan-500/25 to-sky-500/10 text-cyan-300" },
];

function Markdown({ text }: { text: string }) {
  return (
    <div className="md">
      <ReactMarkdown remarkPlugins={[remarkGfm]}
        components={{ a: ({ node: _n, ...p }) => <a {...p} target="_blank" rel="noreferrer" /> }}>
        {text}
      </ReactMarkdown>
    </div>
  );
}

function Bubble({ m }: { m: ChatMessage }) {
  if (m.role === "remote") {
    return (
      <div className="mx-auto max-w-[90%] text-center text-xs text-slate-500 py-1">
        <span className="font-semibold text-slate-400">{m.source}:</span> {m.text.slice(0, 160)}
      </div>
    );
  }
  const mine = m.role === "user";
  return (
    <motion.div
      initial={{ opacity: 0, y: 12, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }}
      transition={{ type: "spring", stiffness: 380, damping: 30 }}
      className={clsx("flex", mine ? "justify-end" : "justify-start")}
    >
      {!mine && (
        <div className="mr-2 mt-1 size-8 shrink-0 rounded-xl brand-gradient grid place-items-center shadow-md shadow-violet-500/30">
          <Sparkles size={15} className="text-white" />
        </div>
      )}
      <div className={clsx(
        "max-w-[82%] min-w-0 rounded-3xl px-4 py-3 text-[15px] leading-relaxed break-words",
        mine && "whitespace-pre-wrap",
        mine ? "brand-gradient text-white rounded-br-lg shadow-lg shadow-violet-600/20" : "glass rounded-tl-lg",
      )}>
        {m.voice && <Mic size={13} className="inline mr-1.5 -mt-0.5 opacity-80" />}
        {m.image && <img src={m.image} alt="" className="mb-2 rounded-2xl border border-white/10" />}
        {m.pending ? <Pending steps={m.steps ?? []} /> : mine ? m.text : <Markdown text={m.text} />}
      </div>
    </motion.div>
  );
}

function Pending({ steps }: { steps: { label: string; ok?: boolean }[] }) {
  return (
    <div className="min-w-48">
      <div className="flex items-center gap-2 text-sm font-medium">
        <Loader2 size={15} className="animate-spin text-violet-300" />
        <span className="shimmer">{steps.length ? "Çalışıyor" : "Düşünüyor"}</span>
      </div>
      {steps.length > 0 && (
        <ul className="mt-2.5 space-y-1.5">
          {steps.map((s, i) => (
            <motion.li key={i} initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }}
              className="flex items-start gap-2 text-[12.5px] text-slate-400">
              <span className={clsx("mt-0.5 grid size-4 shrink-0 place-items-center rounded-full",
                s.ok === undefined ? "bg-violet-400/20" : s.ok ? "bg-emerald-400/20 text-emerald-300" : "bg-rose-400/20 text-rose-300")}>
                {s.ok === undefined ? <span className="size-1.5 rounded-full bg-violet-300 animate-pulse" />
                  : s.ok ? <Check size={10} strokeWidth={3} /> : <X size={10} strokeWidth={3} />}
              </span>
              <span className="line-clamp-2 font-mono">{s.label}</span>
            </motion.li>
          ))}
        </ul>
      )}
    </div>
  );
}

function useRecorder(onDone: (b: Blob) => void) {
  const rec = useRef<MediaRecorder | null>(null);
  const [recording, setRecording] = useState(false);
  const [secs, setSecs] = useState(0);
  useEffect(() => {
    if (!recording) return;
    setSecs(0);
    const t = setInterval(() => setSecs((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [recording]);
  const start = async () => {
    if (!navigator.mediaDevices?.getUserMedia) {
      toast.error("Mikrofon için uygulamayı https adresinden açın");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus") ? "audio/webm;codecs=opus" : "";
      const r = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
      const chunks: Blob[] = [];
      r.ondataavailable = (e) => e.data.size && chunks.push(e.data);
      r.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        if (chunks.length) onDone(new Blob(chunks, { type: r.mimeType || "audio/webm" }));
      };
      r.start();
      rec.current = r;
      setRecording(true);
      navigator.vibrate?.(30);
    } catch {
      toast.error("Mikrofon izni verilmedi");
    }
  };
  const stop = () => {
    rec.current?.stop();
    rec.current = null;
    setRecording(false);
  };
  return { recording, secs, start, stop };
}

export function ChatView() {
  const { state, prompt, transcribe } = useAgent();
  const [text, setText] = useState("");
  const [transcribing, setTranscribing] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  const { recording, secs, start, stop } = useRecorder(async (blob) => {
    setTranscribing(true);
    try {
      const t = await transcribe(blob);
      if (t.trim()) prompt(t.trim(), true);
      else toast("Konuşma algılanmadı");
    } catch (e: any) {
      toast.error(e.message);
    } finally {
      setTranscribing(false);
    }
  });

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [state.messages]);

  const submit = () => {
    const t = text.trim();
    if (!t) return;
    prompt(t);
    setText("");
  };

  const empty = state.messages.length === 0;

  return (
    <div className="flex h-full flex-col">
      <div className="flex-1 overflow-y-auto no-scrollbar px-4 pt-2 pb-4">
        {empty ? (
          <motion.div initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="pt-6">
            <h2 className="text-[28px] font-bold leading-tight tracking-tight">
              Merhaba 👋<br /><span className="text-gradient">Ne yapalım?</span>
            </h2>
            <p className="mt-2 text-slate-400">Yazın, konuşun ya da bir kısayola dokunun. Her işlem önce sizin onayınıza gelir.</p>
            <div className="mt-6 grid grid-cols-2 gap-3">
              {QUICK.map((q, i) => (
                <motion.button key={q.label} onClick={() => prompt(q.text)}
                  initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.04 * i }}
                  whileTap={{ scale: 0.96 }}
                  className={clsx("glass rounded-3xl p-4 text-left bg-gradient-to-br", q.tone)}>
                  <q.icon size={22} />
                  <div className="mt-3 text-[14px] font-semibold text-slate-100">{q.label}</div>
                </motion.button>
              ))}
            </div>
          </motion.div>
        ) : (
          <div className="space-y-3">
            {state.messages.map((m) => <Bubble key={m.id} m={m} />)}
          </div>
        )}
        <div ref={endRef} />
      </div>

      <div className="px-3 pb-2">
        <AnimatePresence>
          {(recording || transcribing) && (
            <motion.div initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 10 }}
              className="mb-2 flex items-center justify-center gap-2 text-sm text-slate-300">
              {recording ? (
                <><span className="size-2 rounded-full bg-rose-400 animate-pulse" /> Dinliyorum… {secs} sn — bitirmek için dokunun</>
              ) : (
                <><Loader2 size={14} className="animate-spin" /> Ses yazıya çevriliyor…</>
              )}
            </motion.div>
          )}
        </AnimatePresence>
        <div className="glass flex items-end gap-2 rounded-[26px] p-2 shadow-2xl shadow-black/40">
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); }
            }}
            rows={1}
            placeholder={state.conn === "online" ? "Bir şey isteyin…" : "Bağlanıyor…"}
            className="max-h-32 min-h-11 flex-1 resize-none bg-transparent px-3 py-2.5 text-[16px] outline-none placeholder:text-slate-500"
          />
          {text.trim() ? (
            <motion.button whileTap={{ scale: 0.9 }} onClick={submit}
              className="size-11 shrink-0 rounded-2xl brand-gradient grid place-items-center shadow-lg shadow-violet-500/30">
              <ArrowUp size={20} strokeWidth={2.6} />
            </motion.button>
          ) : (
            <motion.button whileTap={{ scale: 0.9 }}
              disabled={!state.voice || transcribing}
              onClick={() => (recording ? stop() : start())}
              title={state.voice ? "Sesli komut" : "Bilgisayarda ses tanıma kurulu değil"}
              className={clsx("relative size-11 shrink-0 rounded-2xl grid place-items-center disabled:opacity-35",
                recording ? "bg-rose-500 text-white" : "bg-white/[0.08] text-slate-200")}>
              {recording && <span className="absolute inset-0 rounded-2xl bg-rose-500 pulse-ring" />}
              {recording ? <Square size={16} fill="currentColor" className="relative" /> : <Mic size={20} />}
            </motion.button>
          )}
        </div>
      </div>
    </div>
  );
}
