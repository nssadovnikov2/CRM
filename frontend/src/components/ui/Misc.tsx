import type { ReactNode } from "react";
import { Loader2 } from "lucide-react";
import { cn, initials } from "@/lib/utils";
import {
  APPOINTMENT_STATUS_LABEL,
  APPOINTMENT_STATUS_STYLE,
  NOTIFICATION_STATUS_LABEL,
  NOTIFICATION_STATUS_STYLE,
  PAYMENT_STATUS_LABEL,
  PAYMENT_STATUS_STYLE,
} from "@/lib/labels";
import type { AppointmentStatus, NotificationItem, PaymentStatus } from "@/types/api";

export function Badge({
  children,
  className,
  tone = "neutral",
}: {
  children: ReactNode;
  className?: string;
  tone?: "neutral" | "brand" | "sky" | "amber" | "rose" | "violet" | "ink";
}) {
  const tones: Record<string, string> = {
    neutral: "border-ink-200 bg-ink-50 text-ink-700",
    brand: "border-brand-200/70 bg-brand-50 text-brand-700",
    sky: "border-sky-200/70 bg-sky-50 text-sky-700",
    amber: "border-amber-200/70 bg-amber-50 text-amber-800",
    rose: "border-rose-200/70 bg-rose-50 text-rose-700",
    violet: "border-violet-200/70 bg-violet-50 text-violet-700",
    ink: "border-ink-800 bg-ink-900 text-white",
  };
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-[11px] font-bold leading-4",
        tones[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

export function AppointmentStatusBadge({ status, className }: { status: AppointmentStatus; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-1 text-[11.5px] font-bold leading-none",
        APPOINTMENT_STATUS_STYLE[status],
        className,
      )}
    >
      <span className={cn("h-1.5 w-1.5 rounded-full", status === "CONFIRMED" ? "bg-brand-500" : status === "BOOKED" ? "bg-sky-500" : status === "COMPLETED" ? "bg-ink-500" : status === "CANCELLED" ? "bg-rose-500" : "bg-amber-500")} />
      {APPOINTMENT_STATUS_LABEL[status]}
    </span>
  );
}

export function PaymentStatusBadge({ status, className }: { status: PaymentStatus; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center whitespace-nowrap rounded-full border px-2.5 py-1 text-[11.5px] font-bold leading-none",
        PAYMENT_STATUS_STYLE[status],
        className,
      )}
    >
      {PAYMENT_STATUS_LABEL[status]}
    </span>
  );
}

export function NotificationStatusBadge({ status, className }: { status: NotificationItem["status"]; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center whitespace-nowrap rounded-full border px-2.5 py-1 text-[11.5px] font-bold leading-none",
        NOTIFICATION_STATUS_STYLE[status],
        className,
      )}
    >
      {NOTIFICATION_STATUS_LABEL[status]}
    </span>
  );
}

export function Avatar({
  last,
  first,
  color = "#40645c",
  size = "md",
  className,
}: {
  last?: string | null;
  first?: string | null;
  color?: string;
  size?: "xs" | "sm" | "md" | "lg" | "xl";
  className?: string;
}) {
  const sizes: Record<string, string> = {
    xs: "h-6 w-6 text-[9px]",
    sm: "h-8 w-8 text-[11px]",
    md: "h-10 w-10 text-xs",
    lg: "h-12 w-12 text-sm",
    xl: "h-16 w-16 text-lg",
  };
  const bg = color.startsWith("#") ? `${color}1f` : "rgba(64,100,92,0.12)";
  return (
    <span
      className={cn(
        "inline-flex shrink-0 select-none items-center justify-center rounded-full font-extrabold tracking-tight",
        sizes[size],
        className,
      )}
      style={{ backgroundColor: bg, color: color.startsWith("#") ? color : "#40645c" }}
      aria-hidden="true"
    >
      {initials(last, first)}
    </span>
  );
}

export function Spinner({ className }: { className?: string }) {
  return <Loader2 className={cn("h-5 w-5 animate-spin text-brand-600", className)} />;
}

export function PageLoader() {
  return (
    <div className="flex min-h-[280px] items-center justify-center">
      <div className="flex flex-col items-center gap-3 text-ink-400">
        <Spinner className="h-6 w-6" />
        <span className="text-[13px] font-medium">Загружаем данные…</span>
      </div>
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  description,
  action,
  className,
  compact = false,
}: {
  icon?: ReactNode;
  title: string;
  description?: string;
  action?: ReactNode;
  className?: string;
  compact?: boolean;
}) {
  return (
    <div className={cn("flex flex-col items-center justify-center px-6 text-center", compact ? "py-8" : "py-14", className)}>
      {icon ? (
        <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-ink-50 text-ink-400">{icon}</div>
      ) : null}
      <p className="text-[15px] font-bold text-ink-900">{title}</p>
      {description ? <p className="mt-1 max-w-sm text-[13px] leading-relaxed text-ink-500">{description}</p> : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

export function Switch({
  checked,
  onChange,
  disabled = false,
  label,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  disabled?: boolean;
  label?: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={cn(
        "relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        checked ? "bg-brand-600" : "bg-ink-200",
      )}
    >
      <span
        className={cn(
          "inline-block h-[18px] w-[18px] rounded-full bg-white shadow-sm transition-transform",
          checked ? "translate-x-[22px]" : "translate-x-[3px]",
        )}
      />
    </button>
  );
}

export function Segmented<T extends string>({
  value,
  onChange,
  options,
  size = "md",
  className,
}: {
  value: T;
  onChange: (value: T) => void;
  options: Array<{ value: T; label: ReactNode }>;
  size?: "sm" | "md";
  className?: string;
}) {
  return (
    <div className={cn("inline-flex rounded-xl bg-ink-100/80 p-1", className)} role="tablist">
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="tab"
          aria-selected={value === option.value}
          onClick={() => onChange(option.value)}
          className={cn(
            "inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg font-semibold transition",
            size === "sm" ? "h-7 px-2.5 text-xs" : "h-8 px-3.5 text-[13px]",
            value === option.value
              ? "bg-white text-ink-950 shadow-sm"
              : "text-ink-500 hover:text-ink-800",
          )}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

export function Skeleton({ className, style }: { className?: string; style?: React.CSSProperties }) {
  return <div className={cn("animate-pulse rounded-xl bg-ink-100", className)} style={style} />;
}

export function TableSkeleton({ rows = 5, cols = 5 }: { rows?: number; cols?: number }) {
  return (
    <div className="space-y-1 p-4">
      {Array.from({ length: rows }).map((_, rowIndex) => (
        <div key={rowIndex} className="grid gap-4 rounded-xl px-2 py-3" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
          {Array.from({ length: cols }).map((__, colIndex) => (
            <Skeleton key={colIndex} className={cn("h-4", colIndex === 0 ? "w-3/4" : "w-1/2")} />
          ))}
        </div>
      ))}
    </div>
  );
}

export function SectionHeader({
  title,
  description,
  action,
  className,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-wrap items-end justify-between gap-3", className)}>
      <div>
        <h2 className="text-[17px] font-extrabold tracking-tight text-ink-950">{title}</h2>
        {description ? <p className="mt-0.5 text-[13px] text-ink-500">{description}</p> : null}
      </div>
      {action}
    </div>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="inline-flex h-5 min-w-5 items-center justify-center rounded-md border border-ink-200 bg-white px-1.5 font-sans text-[10px] font-bold text-ink-500">
      {children}
    </kbd>
  );
}
