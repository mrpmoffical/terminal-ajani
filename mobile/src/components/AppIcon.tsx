import clsx from "clsx";

/** Uygulama simgesi (public/icon.svg). */
export function AppIcon({ className }: { className?: string }) {
  return <img src={`${import.meta.env.BASE_URL}icon.svg`} alt="" draggable={false} className={clsx("select-none", className)} />;
}
