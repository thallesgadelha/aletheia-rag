import { ArrowUp, Search, Sparkles } from "lucide-react";
import { useId, type FormEvent } from "react";
import { cx } from "./ui";

/** The large white search capsule: icon, input, round send button. */
export function QueryCapsule({
  value,
  onChange,
  onSubmit,
  placeholder,
  label,
  busy = false,
  disabled = false,
  icon = "sparkles",
  minLength = 3,
  autoFocus = false,
}: {
  value: string;
  onChange: (value: string) => void;
  onSubmit: () => void;
  placeholder: string;
  label: string;
  busy?: boolean;
  disabled?: boolean;
  icon?: "sparkles" | "search";
  minLength?: number;
  autoFocus?: boolean;
}) {
  const id = useId();
  const Icon = icon === "search" ? Search : Sparkles;
  const canSubmit = !disabled && !busy && value.trim().length >= minLength;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (canSubmit) onSubmit();
  }

  return (
    <form
      onSubmit={submit}
      className={cx(
        "group flex items-center gap-2 rounded-full bg-white p-1.5 pl-5 shadow-float ring-1 ring-black/[0.04] transition focus-within:ring-2 focus-within:ring-violet-400/60 dark:bg-zinc-900 dark:ring-white/10",
      )}
    >
      <Icon className="size-5 shrink-0 text-zinc-400 transition group-focus-within:text-violet-500" aria-hidden />
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <input
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        aria-label={label}
        autoFocus={autoFocus}
        autoComplete="off"
        className="min-w-0 flex-1 bg-transparent py-2.5 text-[15px] placeholder:text-zinc-400 focus:outline-none dark:placeholder:text-zinc-500"
      />
      <button
        type="submit"
        disabled={!canSubmit}
        aria-label={busy ? "Working" : "Submit"}
        className="inline-flex size-10 shrink-0 items-center justify-center rounded-full bg-zinc-900 text-white transition hover:scale-105 hover:bg-zinc-800 active:scale-95 disabled:scale-100 disabled:bg-zinc-200 disabled:text-zinc-400 dark:bg-white dark:text-zinc-900 dark:disabled:bg-zinc-800 dark:disabled:text-zinc-600"
      >
        {busy ? (
          <span className="size-4 animate-spin rounded-full border-2 border-current border-t-transparent" />
        ) : (
          <ArrowUp className="size-5" aria-hidden />
        )}
      </button>
    </form>
  );
}
