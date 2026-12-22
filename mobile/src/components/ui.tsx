import clsx from "clsx";
import { motion } from "motion/react";
import { useId, type ButtonHTMLAttributes, type ReactNode } from "react";

export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={clsx("glass rounded-3xl", className)}>{children}</div>;
}

type Variant = "primary" | "secondary" | "danger" | "ghost" | "success";

const variants: Record<Variant, string> = {
  primary: "brand-gradient text-white shadow-lg shadow-violet-500/25",
  success: "bg-gradient-to-br from-emerald-400 to-teal-500 text-emerald-950 shadow-lg shadow-emerald-500/25",
  secondary: "bg-white/[0.07] text-slate-100 border border-white/10",
  danger: "bg-rose-500/12 text-rose-300 border border-rose-400/30",
  ghost: "text-slate-300",
};

export function Button({
  variant = "primary", className, children, icon, ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; icon?: ReactNode }) {
  return (
    <motion.button
      whileTap={{ scale: 0.96 }}
      className={clsx(
        "inline-flex items-center justify-center gap-2 rounded-2xl px-4 h-12 text-[15px] font-semibold",
        "transition-opacity disabled:opacity-40 select-none",
        variants[variant], className,
      )}
      {...(rest as any)}
    >
      {icon}
      {children}
    </motion.button>
  );
}

export function IconButton({ className, children, ...rest }: ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <motion.button
      whileTap={{ scale: 0.9 }}
      className={clsx("grid place-items-center rounded-2xl size-11 bg-white/[0.06] border border-white/10 text-slate-200", className)}
      {...(rest as any)}
    >
      {children}
    </motion.button>
  );
}

const RISK: Record<string, string> = {
  low: "bg-emerald-400/12 text-emerald-300 border-emerald-400/30",
  medium: "bg-amber-400/12 text-amber-300 border-amber-400/30",
  high: "bg-rose-400/12 text-rose-300 border-rose-400/30",
  critical: "bg-red-500/20 text-red-200 border-red-400/50",
};

export function RiskBadge({ risk, label }: { risk: string; label: string }) {
  return (
    <span className={clsx("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold", RISK[risk])}>
      <span className="size-1.5 rounded-full bg-current" />
      {label} risk
    </span>
  );
}

export function Segmented<T extends string>({
  value, options, onChange,
}: { value: T; options: { value: T; label: string; tone?: string }[]; onChange: (v: T) => void }) {
  const id = useId();
  return (
    <div className="relative grid rounded-2xl bg-black/30 p-1 border border-white/[0.06]"
      style={{ gridTemplateColumns: `repeat(${options.length}, 1fr)` }}>
      {options.map((o) => (
        <button key={o.value} onClick={() => onChange(o.value)}
          className={clsx("relative z-10 h-9 rounded-xl text-[13px] font-semibold transition-colors",
            value === o.value ? "text-white" : "text-slate-400")}>
          {value === o.value && (
            <motion.span layoutId={`seg-${id}`}
              className={clsx("absolute inset-0 -z-10 rounded-xl", o.tone ?? "bg-white/12")}
              transition={{ type: "spring", stiffness: 500, damping: 35 }} />
          )}
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function SectionTitle({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex items-center justify-between px-1 mb-2 mt-6 first:mt-0">
      <h2 className="text-[13px] font-semibold uppercase tracking-wider text-slate-400">{children}</h2>
      {action}
    </div>
  );
}
