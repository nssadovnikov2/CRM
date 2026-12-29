import { ChevronLeft, ChevronRight } from "lucide-react";
import { cn, pluralize } from "@/lib/utils";
import { IconButton } from "./Button";

export function Pagination({
  page,
  pageSize,
  total,
  onChange,
  className,
}: {
  page: number;
  pageSize: number;
  total: number;
  onChange: (page: number) => void;
  className?: string;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  if (total === 0) return null;
  const from = (page - 1) * pageSize + 1;
  const to = Math.min(page * pageSize, total);

  const pageNumbers: (number | "…")[] = [];
  for (let i = 1; i <= pages; i += 1) {
    if (i === 1 || i === pages || Math.abs(i - page) <= 1) {
      pageNumbers.push(i);
    } else if (pageNumbers[pageNumbers.length - 1] !== "…") {
      pageNumbers.push("…");
    }
  }

  return (
    <div className={cn("flex flex-wrap items-center justify-between gap-3 px-4 py-3.5 sm:px-5", className)}>
      <p className="text-[12.5px] text-ink-500">
        {from}–{to} из {pluralize(total, "записи", "записей", "записей")}
      </p>
      <div className="flex items-center gap-1">
        <IconButton
          label="Предыдущая страница"
          size="icon-sm"
          variant="outline"
          disabled={page <= 1}
          onClick={() => onChange(page - 1)}
        >
          <ChevronLeft className="h-4 w-4" />
        </IconButton>
        {pageNumbers.map((item, index) =>
          item === "…" ? (
            <span key={`gap-${index}`} className="px-1 text-xs text-ink-400">
              …
            </span>
          ) : (
            <button
              key={item}
              type="button"
              onClick={() => onChange(item)}
              aria-current={item === page ? "page" : undefined}
              className={cn(
                "h-8 min-w-8 rounded-lg px-2 text-[13px] font-semibold transition",
                item === page ? "bg-ink-950 text-white" : "text-ink-600 hover:bg-ink-50",
              )}
            >
              {item}
            </button>
          ),
        )}
        <IconButton
          label="Следующая страница"
          size="icon-sm"
          variant="outline"
          disabled={page >= pages}
          onClick={() => onChange(page + 1)}
        >
          <ChevronRight className="h-4 w-4" />
        </IconButton>
      </div>
    </div>
  );
}
