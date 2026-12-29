import { Link } from "react-router-dom";
import { ArrowLeft, Compass } from "lucide-react";
import { BrandMark } from "@/components/layout/BrandMark";

export function NotFoundPage() {
  return (
    <div className="flex min-h-[70dvh] flex-col items-center justify-center px-4 py-16 text-center">
      <div className="mb-6">
        <BrandMark size="lg" />
      </div>
      <span className="inline-flex items-center gap-1.5 rounded-full border border-ink-950/10 bg-white px-3 py-1 text-[11.5px] font-bold uppercase tracking-[0.1em] text-ink-500">
        <Compass className="h-3.5 w-3.5" />
        Ошибка 404
      </span>
      <h1 className="mt-4 text-[30px] font-extrabold leading-tight tracking-tight text-ink-950 sm:text-[38px]">
        Страница не найдена
      </h1>
      <p className="mt-2 max-w-md text-[14px] leading-relaxed text-ink-500">
        Возможно, ссылка устарела или в адресе опечатка. Вернитесь на главную — там всегда можно продолжить работу с записями и клиентами.
      </p>
      <Link
        to="/"
        className="mt-6 inline-flex h-10 items-center justify-center gap-2 rounded-xl bg-ink-950 px-4 text-sm font-semibold text-white shadow-sm transition hover:bg-ink-800 active:bg-ink-900"
      >
        <ArrowLeft className="h-4 w-4" />
        На главную
      </Link>
    </div>
  );
}
