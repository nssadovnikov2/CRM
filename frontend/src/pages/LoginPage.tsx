import { useState, type FormEvent } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { ArrowRight, BellRing, CalendarDays, Eye, EyeOff, RotateCcw, ShieldCheck, Sparkles, Users, Wallet } from "lucide-react";
import { ApiError, errorMessage, fieldErrorFrom } from "@/api/errors";
import { IS_DEMO } from "@/api";
import { resetDemoState } from "@/demo/engine";
import { Brand } from "@/components/layout/BrandMark";
import { Button } from "@/components/ui/Button";
import { FormError, Input } from "@/components/ui/Form";
import { useToast } from "@/lib/toast";
import { useAuthStore } from "@/store/auth";

const DEMO_ACCOUNTS = {
  admin: { email: "admin@demo.local", password: "demo12345" },
  employee: { email: "employee@demo.local", password: "demo12345" },
} as const;

const FEATURES = [
  { icon: CalendarDays, title: "Расписание без накладок", text: "День, неделя и месяц. Свободные слоты считаются с учётом буферов и графика специалистов." },
  { icon: Users, title: "Клиенты под рукой", text: "Карточка с историей визитов, оплатами, заметками и статистикой." },
  { icon: Wallet, title: "Оплаты и возвраты", text: "Предоплаты, частичные оплаты, возвраты и понятный остаток по каждой записи." },
  { icon: BellRing, title: "Уведомления клиентам", text: "Подтверждения, напоминания и переносы — очередь отправки с историей доставки." },
];

export function LoginPage() {
  const status = useAuthStore((state) => state.status);
  const login = useAuthStore((state) => state.login);
  const navigate = useNavigate();
  const location = useLocation();
  const toast = useToast();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [tenantSlug, setTenantSlug] = useState("");
  const [showTenant, setShowTenant] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [submitting, setSubmitting] = useState<string | null>(null);

  const from = (location.state as { from?: string } | null)?.from;

  if (status === "authenticated") {
    return <Navigate to={from && from !== "/login" ? from : "/"} replace />;
  }

  const doLogin = async (loginEmail: string, loginPassword: string, slug: string, source: string) => {
    setError(null);
    setFieldErrors({});
    setSubmitting(source);
    try {
      await login(loginEmail, loginPassword, slug.trim() || undefined);
      navigate(from && from !== "/login" ? from : "/", { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.code === "TENANT_SELECTION_REQUIRED") {
          setShowTenant(true);
          setError("Укажите код организации, чтобы войти.");
        } else {
          setError(err.message);
        }
        const next: Record<string, string> = {};
        for (const field of ["email", "password", "tenant_slug"]) {
          const message = fieldErrorFrom(err, field);
          if (message) next[field] = message;
        }
        setFieldErrors(next);
      } else {
        setError(errorMessage(err));
      }
    } finally {
      setSubmitting(null);
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    const errors: Record<string, string> = {};
    if (!email.trim()) errors.email = "Введите email";
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) errors.email = "Некорректный email";
    if (!password) errors.password = "Введите пароль";
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;
    void doLogin(email.trim(), password, tenantSlug, "form");
  };

  const handleDemo = (role: "admin" | "employee") => {
    const account = DEMO_ACCOUNTS[role];
    setEmail(account.email);
    setPassword(account.password);
    setShowTenant(false);
    setTenantSlug("");
    void doLogin(account.email, account.password, "", role);
  };

  const handleResetDemo = () => {
    resetDemoState();
    setError(null);
    setFieldErrors({});
    toast.success("Демо-данные восстановлены", "Можно снова войти под любым демо-пользователем");
  };

  return (
    <div className="min-h-dvh bg-[#f4f6f5] lg:grid lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)]">
      {/* Promo side */}
      <aside className="relative hidden overflow-hidden bg-ink-950 px-10 py-12 text-white lg:flex lg:flex-col xl:px-16">
        <div className="pointer-events-none absolute inset-0 bg-noise opacity-70" aria-hidden="true" />
        <div className="pointer-events-none absolute -right-40 -top-40 h-[520px] w-[520px] rounded-full bg-brand-500/25 blur-3xl" aria-hidden="true" />
        <div className="pointer-events-none absolute -bottom-52 -left-24 h-[440px] w-[440px] rounded-full bg-brand-400/10 blur-3xl" aria-hidden="true" />

        <div className="relative">
          <Brand dark />
        </div>

        <div className="relative my-auto max-w-xl py-10">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.06] px-3 py-1 text-[11.5px] font-bold uppercase tracking-[0.1em] text-brand-200">
            CRM для сервисного бизнеса
          </span>
          <h1 className="mt-5 text-balance text-[40px] font-extrabold leading-[1.08] tracking-tight xl:text-[46px]">
            Кабинет, который помнит всё о ваших клиентах
          </h1>
          <p className="mt-4 max-w-lg text-[15px] leading-relaxed text-white/60">
            Записи, специалисты, услуги, оплаты и уведомления — в одном спокойном интерфейсе. Создан для массажных кабинетов, салонов и клиник, подходит любому сервисному бизнесу.
          </p>

          <div className="mt-9 grid gap-4 sm:grid-cols-2">
            {FEATURES.map((feature) => {
              const Icon = feature.icon;
              return (
                <div key={feature.title} className="rounded-2xl border border-white/[0.07] bg-white/[0.04] p-4">
                  <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-brand-400/15 text-brand-200">
                    <Icon className="h-[18px] w-[18px]" />
                  </span>
                  <p className="mt-3 text-[13.5px] font-bold">{feature.title}</p>
                  <p className="mt-1 text-[12.5px] leading-relaxed text-white/50">{feature.text}</p>
                </div>
              );
            })}
          </div>
        </div>

        <div className="relative flex items-center gap-2 text-[12px] text-white/40">
          <ShieldCheck className="h-4 w-4 text-brand-300" />
          Изоляция данных организаций, роли администратора и специалиста, журнал действий
        </div>
      </aside>

      {/* Form side */}
      <main className="flex min-h-dvh flex-col px-5 py-6 sm:px-10 lg:justify-center lg:px-14 xl:px-20">
        <div className="mb-8 flex items-center justify-between lg:hidden">
          <Brand />
          {IS_DEMO ? (
            <span className="inline-flex items-center gap-1 rounded-full border border-brand-200/70 bg-brand-50 px-2.5 py-1 text-[11px] font-bold text-brand-700">
              <Sparkles className="h-3 w-3" />
              Демо
            </span>
          ) : null}
        </div>

        <div className="mx-auto w-full max-w-[420px] flex-1 lg:flex-none">
          <h2 className="text-[26px] font-extrabold tracking-tight text-ink-950 sm:text-[30px]">Вход в систему</h2>
          <p className="mt-1.5 text-[14px] leading-relaxed text-ink-500">
            Войдите, чтобы открыть расписание, клиентов и финансы вашего кабинета.
          </p>

          <form onSubmit={handleSubmit} className="mt-7 space-y-4" noValidate>
            <Input
              label="Email"
              type="email"
              autoComplete="username"
              placeholder="name@example.com"
              value={email}
              error={fieldErrors.email}
              onChange={(event) => {
                setEmail(event.target.value);
                if (error) setError(null);
              }}
            />
            <Input
              label="Пароль"
              type={showPassword ? "text" : "password"}
              autoComplete="current-password"
              placeholder="Введите пароль"
              value={password}
              error={fieldErrors.password}
              onChange={(event) => {
                setPassword(event.target.value);
                if (error) setError(null);
              }}
              trailing={
                <button
                  type="button"
                  onClick={() => setShowPassword((value) => !value)}
                  aria-label={showPassword ? "Скрыть пароль" : "Показать пароль"}
                  className="flex h-8 w-8 items-center justify-center rounded-lg text-ink-400 transition hover:bg-ink-50 hover:text-ink-800"
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              }
            />

            {showTenant ? (
              <Input
                label="Код организации"
                placeholder="Например, balance"
                value={tenantSlug}
                error={fieldErrors.tenant_slug}
                hint="Нужен, если ваш email привязан к нескольким организациям или на странице входа не удалось определить организацию."
                onChange={(event) => {
                  setTenantSlug(event.target.value);
                  if (error) setError(null);
                }}
                autoComplete="organization"
              />
            ) : (
              <button
                type="button"
                onClick={() => setShowTenant(true)}
                className="text-[12.5px] font-semibold text-ink-500 underline-offset-2 transition hover:text-ink-900 hover:underline"
              >
                Войти в другую организацию по коду
              </button>
            )}

            {error ? <FormError>{error}</FormError> : null}

            <Button type="submit" variant="primary" size="lg" className="w-full" loading={submitting === "form"} icon={<ArrowRight className="h-4 w-4" />}>
              Войти
            </Button>
          </form>

          {IS_DEMO ? (
            <div className="mt-6 rounded-2xl border border-brand-200/70 bg-white p-4 shadow-card">
              <div className="flex items-start gap-3">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-brand-50 text-brand-700">
                  <Sparkles className="h-[18px] w-[18px]" />
                </span>
                <div className="min-w-0">
                  <p className="text-[13.5px] font-extrabold text-ink-950">Демо-режим</p>
                  <p className="mt-0.5 text-[12.5px] leading-relaxed text-ink-500">
                    Интерфейс работает прямо в браузере: данные хранятся локально и уже наполнены примерами. Сервер не нужен.
                  </p>
                </div>
              </div>
              <div className="mt-3.5 grid gap-2">
                <Button
                  variant="secondary"
                  className="w-full justify-between"
                  loading={submitting === "admin"}
                  disabled={submitting !== null}
                  onClick={() => handleDemo("admin")}
                >
                  <span>Войти как администратор</span>
                  <span className="rounded-md bg-white/15 px-1.5 py-0.5 text-[11px] font-semibold">admin@demo.local</span>
                </Button>
                <Button
                  variant="outline"
                  className="w-full justify-between"
                  loading={submitting === "employee"}
                  disabled={submitting !== null}
                  onClick={() => handleDemo("employee")}
                >
                  <span>Войти как специалист</span>
                  <span className="rounded-md bg-ink-50 px-1.5 py-0.5 text-[11px] font-semibold text-ink-500">employee@demo.local</span>
                </Button>
              </div>
              <div className="mt-3 flex items-center justify-between gap-2 text-[11.5px] text-ink-400">
                <span>Пароль для обоих аккаунтов: demo12345</span>
                <button
                  type="button"
                  onClick={handleResetDemo}
                  className="inline-flex shrink-0 items-center gap-1 font-semibold text-ink-500 transition hover:text-ink-900"
                >
                  <RotateCcw className="h-3 w-3" />
                  Сбросить данные
                </button>
              </div>
            </div>
          ) : null}
        </div>

        <p className="mx-auto mt-8 w-full max-w-[420px] text-center text-[11.5px] leading-relaxed text-ink-400 lg:mt-10">
          {IS_DEMO
            ? "Демонстрационная версия · данные не покидают ваш браузер"
            : "Баланс CRM · API доступен по адресу /api/v1"}
        </p>
      </main>
    </div>
  );
}
