import { cn } from "@/lib/utils";

export function BrandMark({ className, size = "md" }: { className?: string; size?: "sm" | "md" | "lg" }) {
  const sizes = {
    sm: "h-9 w-9 rounded-xl",
    md: "h-10 w-10 rounded-[14px]",
    lg: "h-12 w-12 rounded-2xl",
  };
  const iconSizes = { sm: "h-[18px] w-[18px]", md: "h-5 w-5", lg: "h-6 w-6" };
  return (
    <span
      className={cn(
        "relative inline-flex shrink-0 items-center justify-center bg-gradient-to-br from-brand-400 via-brand-500 to-brand-700 text-white shadow-[0_8px_20px_-8px_rgba(15,132,96,0.7)]",
        sizes[size],
        className,
      )}
      aria-hidden="true"
    >
      <svg viewBox="0 0 24 24" fill="none" className={iconSizes[size]}>
        <path
          d="M12 21c0-5.2 1.8-9.2 6.5-11.6.6 5.6-1.6 10.2-6.5 11.6Zm0 0C12 15.8 10.2 11.8 5.5 9.4 4.9 15 7.1 19.6 12 21Z"
          fill="currentColor"
          fillOpacity="0.95"
        />
        <path d="M12 21V9.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
        <circle cx="12" cy="5.5" r="2.2" fill="currentColor" />
      </svg>
    </span>
  );
}

export function Brand({ dark = false, compact = false }: { dark?: boolean; compact?: boolean }) {
  return (
    <div className="flex items-center gap-2.5">
      <BrandMark size="md" />
      <div className="leading-tight">
        <p className={cn("text-[15px] font-extrabold tracking-tight", dark ? "text-white" : "text-ink-950")}>
          Баланс<span className={dark ? "text-brand-300" : "text-brand-600"}> CRM</span>
        </p>
        {!compact ? (
          <p className={cn("text-[11px] font-medium", dark ? "text-white/50" : "text-ink-400")}>
            Записи, клиенты, оплаты
          </p>
        ) : null}
      </div>
    </div>
  );
}
