import { motion } from "motion/react";
import { BatteryCharging, BatteryMedium, Cpu, Gauge, Thermometer, Zap } from "lucide-react";
import { useEffect } from "react";
import { useAgent } from "../store";
import { Card, SectionTitle } from "./ui";

function Ring({ value, label, sub, from, to }: { value: number; label: string; sub: string; from: string; to: string }) {
  const r = 44;
  const c = 2 * Math.PI * r;
  const v = Math.max(0, Math.min(100, value || 0));
  const id = `g-${label}`;
  return (
    <Card className="p-4 flex flex-col items-center">
      <div className="relative size-28">
        <svg viewBox="0 0 100 100" className="size-full -rotate-90">
          <defs>
            <linearGradient id={id} x1="0" y1="0" x2="1" y2="1">
              <stop offset="0" stopColor={from} /><stop offset="1" stopColor={to} />
            </linearGradient>
          </defs>
          <circle cx="50" cy="50" r={r} fill="none" stroke="rgba(255,255,255,.07)" strokeWidth="9" />
          <motion.circle cx="50" cy="50" r={r} fill="none" stroke={`url(#${id})`} strokeWidth="9" strokeLinecap="round"
            strokeDasharray={c} initial={{ strokeDashoffset: c }} animate={{ strokeDashoffset: c - (v / 100) * c }}
            transition={{ type: "spring", stiffness: 60, damping: 18 }} />
        </svg>
        <div className="absolute inset-0 grid place-items-center">
          <div className="text-center">
            <div className="text-2xl font-bold tabular-nums">{Math.round(v)}<span className="text-sm text-slate-400">%</span></div>
          </div>
        </div>
      </div>
      <div className="mt-2 text-sm font-semibold">{label}</div>
      <div className="text-xs text-slate-400 tabular-nums">{sub}</div>
    </Card>
  );
}

function Stat({ icon: Icon, label, value, tone }: { icon: any; label: string; value: string; tone: string }) {
  return (
    <Card className="p-4 flex items-center gap-3">
      <div className={`size-11 rounded-2xl grid place-items-center ${tone}`}><Icon size={20} /></div>
      <div>
        <div className="text-xs text-slate-400">{label}</div>
        <div className="text-lg font-bold tabular-nums">{value}</div>
      </div>
    </Card>
  );
}

export function SystemView() {
  const { state, setHardware } = useAgent();
  useEffect(() => {
    setHardware(true);
    return () => setHardware(false);
  }, [state.conn]);
  const h = state.hardware;
  const g = h?.gpu;
  const vramPct = g?.vram_total_gb ? ((g.vram_used_gb ?? 0) / g.vram_total_gb) * 100 : 0;

  return (
    <div className="h-full overflow-y-auto no-scrollbar px-4 pb-6">
      <Card className="p-5 mb-4 overflow-hidden relative">
        <div className="absolute -right-10 -top-10 size-40 rounded-full brand-gradient opacity-25 blur-2xl" />
        <div className="text-xs uppercase tracking-wider text-slate-400">Bilgisayar</div>
        <div className="mt-1 text-xl font-bold">{state.machine.model || "Bilgisayarım"}</div>
        <div className="mt-1 text-sm text-slate-400">{g?.name || state.machine.gpu} · {h ? `${h.ram_total_gb} GB RAM` : `${state.machine.ram_gb ?? "?"} GB RAM`}</div>
      </Card>

      {!h ? (
        <div className="grid grid-cols-2 gap-3">
          {[0, 1, 2, 3].map((i) => <div key={i} className="glass h-44 rounded-3xl animate-pulse" />)}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3">
            <Ring value={h.cpu_pct} label="İşlemci" sub="anlık kullanım" from="#8b5cf6" to="#6366f1" />
            <Ring value={h.ram_pct} label="Bellek" sub={`${h.ram_used_gb} / ${h.ram_total_gb} GB`} from="#06b6d4" to="#3b82f6" />
            {g && <Ring value={Number(g.gpu_util_pct ?? 0)} label="Ekran kartı" sub="GPU kullanımı" from="#10b981" to="#14b8a6" />}
            {g && <Ring value={vramPct} label="VRAM" sub={`${g.vram_used_gb ?? 0} / ${g.vram_total_gb ?? 0} GB`} from="#f59e0b" to="#f43f5e" />}
          </div>
          <SectionTitle>Ayrıntılar</SectionTitle>
          <div className="grid grid-cols-2 gap-3">
            {g?.temp_c !== undefined && <Stat icon={Thermometer} label="GPU sıcaklığı" value={`${g.temp_c} °C`}
              tone={Number(g.temp_c) > 80 ? "bg-rose-500/15 text-rose-300" : "bg-emerald-500/15 text-emerald-300"} />}
            {g?.power_w !== undefined && <Stat icon={Zap} label="GPU gücü" value={`${Math.round(Number(g.power_w))} W`} tone="bg-amber-500/15 text-amber-300" />}
            {h.battery && <Stat icon={h.battery.plugged_in ? BatteryCharging : BatteryMedium} label={h.battery.plugged_in ? "Şarjda" : "Pil"}
              value={`%${h.battery.percent}`} tone="bg-cyan-500/15 text-cyan-300" />}
            {g?.driver && <Stat icon={Cpu} label="Sürücü" value={String(g.driver)} tone="bg-violet-500/15 text-violet-300" />}
          </div>
          {!g && <p className="mt-4 flex items-center gap-2 text-sm text-slate-500"><Gauge size={15} /> NVIDIA GPU bilgisi okunamadı.</p>}
        </>
      )}
      <p className="mt-6 text-center text-xs text-slate-500">Bu pano sadece görüntülemek içindir. Ajanın donanım okuması ayrıca onay ister.</p>
    </div>
  );
}
