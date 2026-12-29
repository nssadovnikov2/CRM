import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from "lucide-react";
import { cn, randomId } from "./utils";

type ToastTone = "success" | "error" | "info" | "warning";

interface ToastItem {
  id: string;
  tone: ToastTone;
  title: string;
  description?: string;
}

interface ToastContextValue {
  toast: (tone: ToastTone, title: string, description?: string) => void;
  success: (title: string, description?: string) => void;
  error: (title: string, description?: string) => void;
  info: (title: string, description?: string) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

const TONE_STYLE: Record<ToastTone, string> = {
  success: "border-brand-200 bg-white text-ink-950",
  error: "border-rose-200 bg-white text-ink-950",
  info: "border-sky-200 bg-white text-ink-950",
  warning: "border-amber-200 bg-white text-ink-950",
};

const TONE_ICON_STYLE: Record<ToastTone, string> = {
  success: "bg-brand-100 text-brand-700",
  error: "bg-rose-100 text-rose-600",
  info: "bg-sky-100 text-sky-600",
  warning: "bg-amber-100 text-amber-700",
};

function ToastIcon({ tone }: { tone: ToastTone }) {
  const className = "h-[18px] w-[18px]";
  if (tone === "success") return <CheckCircle2 className={className} />;
  if (tone === "error") return <XCircle className={className} />;
  if (tone === "warning") return <AlertTriangle className={className} />;
  return <Info className={className} />;
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);

  const remove = useCallback((id: string) => {
    setItems((current) => current.filter((item) => item.id !== id));
  }, []);

  const toast = useCallback(
    (tone: ToastTone, title: string, description?: string) => {
      const id = randomId("toast-");
      setItems((current) => [...current.slice(-3), { id, tone, title, description }]);
      window.setTimeout(() => remove(id), tone === "error" ? 6000 : 4200);
    },
    [remove],
  );

  const value = useMemo<ToastContextValue>(
    () => ({
      toast,
      success: (title, description) => toast("success", title, description),
      error: (title, description) => toast("error", title, description),
      info: (title, description) => toast("info", title, description),
    }),
    [toast],
  );

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed inset-x-0 top-3 z-[100] flex flex-col items-center gap-2 px-3 sm:inset-x-auto sm:right-5 sm:top-5 sm:items-end"
      >
        {items.map((item) => (
          <div
            key={item.id}
            role="status"
            className={cn(
              "pointer-events-auto flex w-full max-w-sm animate-scale-in items-start gap-3 rounded-2xl border p-3.5 shadow-pop",
              TONE_STYLE[item.tone],
            )}
          >
            <span className={cn("mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-full", TONE_ICON_STYLE[item.tone])}>
              <ToastIcon tone={item.tone} />
            </span>
            <div className="min-w-0 flex-1 pt-0.5">
              <p className="text-sm font-bold leading-snug">{item.title}</p>
              {item.description ? (
                <p className="mt-0.5 text-[13px] leading-snug text-ink-500">{item.description}</p>
              ) : null}
            </div>
            <button
              type="button"
              onClick={() => remove(item.id)}
              className="rounded-lg p-1 text-ink-400 transition hover:bg-ink-50 hover:text-ink-700"
              aria-label="Закрыть уведомление"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  const context = useContext(ToastContext);
  if (!context) throw new Error("useToast must be used within ToastProvider");
  return context;
}
