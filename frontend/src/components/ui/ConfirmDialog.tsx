import { useState, type ReactNode } from "react";
import { Button } from "./Button";
import { Modal } from "./Modal";
import { Textarea } from "./Form";

export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel = "Подтвердить",
  cancelLabel = "Отмена",
  tone = "primary",
  loading = false,
  onConfirm,
  children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  description?: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: "primary" | "danger";
  loading?: boolean;
  onConfirm: () => void | Promise<void>;
  children?: ReactNode;
}) {
  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      title={title}
      description={description}
      size="sm"
      footer={
        <>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={loading}>
            {cancelLabel}
          </Button>
          <Button variant={tone === "danger" ? "danger" : "primary"} loading={loading} onClick={() => void onConfirm()}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      {children}
    </Modal>
  );
}

export function ReasonDialog({
  open,
  onOpenChange,
  title,
  description,
  label = "Комментарий",
  placeholder = "Необязательно",
  confirmLabel = "Подтвердить",
  tone = "primary",
  required = false,
  loading = false,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  label?: string;
  placeholder?: string;
  confirmLabel?: string;
  tone?: "primary" | "danger";
  required?: boolean;
  loading?: boolean;
  onConfirm: (value: string) => void | Promise<void>;
}) {
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | undefined>();

  const close = (next: boolean) => {
    if (!next) {
      setValue("");
      setError(undefined);
    }
    onOpenChange(next);
  };

  const submit = async () => {
    if (required && !value.trim()) {
      setError("Пожалуйста, укажите причину");
      return;
    }
    await onConfirm(value.trim());
    setValue("");
    setError(undefined);
  };

  return (
    <Modal
      open={open}
      onOpenChange={close}
      title={title}
      description={description}
      size="sm"
      footer={
        <>
          <Button variant="outline" onClick={() => close(false)} disabled={loading}>
            Отмена
          </Button>
          <Button variant={tone === "danger" ? "danger" : "primary"} loading={loading} onClick={() => void submit()}>
            {confirmLabel}
          </Button>
        </>
      }
    >
      <Textarea
        label={label}
        placeholder={placeholder}
        value={value}
        error={error}
        onChange={(event) => {
          setValue(event.target.value);
          if (error) setError(undefined);
        }}
        autoFocus
      />
    </Modal>
  );
}
