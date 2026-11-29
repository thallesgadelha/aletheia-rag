import {
  useLayoutEffect,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ReactNode,
} from "react";

export function cx(...classes: (string | false | null | undefined)[]): string {
  return classes.filter(Boolean).join(" ");
}

/** White rounded object floating on the grey canvas. */
export function Surface({ children, className }: { children: ReactNode; className?: string }) {
  return <section className={cx("surface", className)}>{children}</section>;
}

/** Kept for existing imports: a Surface with default padding. */
export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return <Surface className={cx("p-5", className)}>{children}</Surface>;
}

export function SectionLabel({ children }: { children: ReactNode }) {
  return (
    <h2 className="text-[11px] font-semibold tracking-[0.14em] text-zinc-500 uppercase dark:text-zinc-400">
      {children}
    </h2>
  );
}

/** Pill button; `primary` is ink-on-canvas with a slow shimmer sweep on hover. */
export function Button({
  variant = "primary",
  className,
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "soft" }) {
  return (
    <button
      {...props}
      className={cx(
        "group relative inline-flex items-center justify-center gap-2 overflow-hidden rounded-full px-5 py-2.5 text-sm font-medium transition-all duration-200 disabled:cursor-not-allowed disabled:opacity-40",
        variant === "primary" &&
          "bg-zinc-900 text-white shadow-[0_6px_16px_-6px_rgb(0_0_0/0.5)] hover:bg-zinc-800 active:scale-[0.98] dark:bg-white dark:text-zinc-900 dark:hover:bg-zinc-100",
        variant === "soft" &&
          "bg-zinc-100 text-zinc-700 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-200 dark:hover:bg-zinc-700",
        variant === "ghost" && "text-zinc-600 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800",
        className,
      )}
    >
      {variant === "primary" && (
        <span
          aria-hidden
          className="pointer-events-none absolute inset-y-0 left-0 w-1/3 bg-gradient-to-r from-transparent via-white/25 to-transparent opacity-0 group-hover:animate-shimmer group-hover:opacity-100 group-disabled:hidden dark:via-zinc-900/10"
        />
      )}
      <span className="relative inline-flex items-center gap-2">{children}</span>
    </button>
  );
}

export function IconButton({
  label,
  className,
  children,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { label: string }) {
  return (
    <button
      {...props}
      aria-label={label}
      title={label}
      className={cx(
        "inline-flex size-9 items-center justify-center rounded-full text-zinc-500 transition hover:bg-zinc-100 hover:text-zinc-900 disabled:opacity-40 dark:text-zinc-400 dark:hover:bg-zinc-800 dark:hover:text-white",
        className,
      )}
    >
      {children}
    </button>
  );
}

const TONES = {
  neutral: "bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-300",
  good: "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200 dark:bg-emerald-500/10 dark:text-emerald-300 dark:ring-emerald-500/30",
  warn: "bg-amber-50 text-amber-800 ring-1 ring-amber-200 dark:bg-amber-500/10 dark:text-amber-300 dark:ring-amber-500/30",
  bad: "bg-rose-50 text-rose-700 ring-1 ring-rose-200 dark:bg-rose-500/10 dark:text-rose-300 dark:ring-rose-500/30",
} as const;

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: keyof typeof TONES }) {
  return (
    <span className={cx("inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium", TONES[tone])}>
      {tone !== "neutral" && <span className="size-1.5 rounded-full bg-current" aria-hidden />}
      {children}
    </span>
  );
}

/** Morphing gradient blob — the "AI is thinking" mark. */
export function Orb({ size = 20, busy = true }: { size?: number; busy?: boolean }) {
  return (
    <span
      aria-hidden
      className={cx(
        "relative inline-block shrink-0 bg-[conic-gradient(from_120deg,#4f46e5,#a78bfa,#fbbf24,#6366f1,#4f46e5)] shadow-[inset_0_-3px_6px_rgb(0_0_0/0.25),0_2px_8px_-2px_rgb(99_102_241/0.6)]",
        busy ? "animate-morph" : "rounded-full",
      )}
      style={{ width: size, height: size }}
    >
      <span className={cx("absolute inset-0 rounded-[inherit] bg-[radial-gradient(circle_at_30%_25%,rgb(255_255_255/0.75),transparent_45%)]", busy && "animate-spin-slow")} />
    </span>
  );
}

/** "Searching your documents…" status capsule. */
export function ThinkingPill({ label }: { label: string }) {
  return (
    <span
      role="status"
      className="inline-flex items-center gap-2 rounded-full bg-white py-1 pr-3.5 pl-1.5 text-xs font-medium text-zinc-600 shadow-float ring-1 ring-black/[0.04] dark:bg-zinc-900 dark:text-zinc-300 dark:ring-white/10"
    >
      <Orb size={18} />
      {label}
    </span>
  );
}

/** Kept for existing imports. */
export function Spinner({ label }: { label: string }) {
  return <ThinkingPill label={label} />;
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return (
    <p className="rounded-2xl bg-rose-50 px-4 py-3 text-sm text-rose-800 ring-1 ring-rose-200 dark:bg-rose-500/10 dark:text-rose-200 dark:ring-rose-500/30">
      {children}
    </p>
  );
}

/**
 * Segmented control with a highlight that glides to the active option (morphing-tab style).
 */
export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
  size = "md",
}: {
  value: T;
  options: { value: T; label: ReactNode; title?: string }[];
  onChange: (value: T) => void;
  label: string;
  size?: "sm" | "md";
}) {
  const refs = useRef(new Map<T, HTMLButtonElement>());
  const [box, setBox] = useState<{ left: number; width: number } | null>(null);

  useLayoutEffect(() => {
    const measure = () => {
      const el = refs.current.get(value);
      if (el) setBox({ left: el.offsetLeft, width: el.offsetWidth });
    };
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  }, [value, options.length]);

  return (
    <div
      role="radiogroup"
      aria-label={label}
      className="relative inline-flex items-center rounded-full bg-zinc-100 p-1 dark:bg-zinc-800/80"
    >
      {box && (
        <span
          aria-hidden
          className="absolute top-1 bottom-1 rounded-full bg-white shadow-sm ring-1 ring-black/[0.04] transition-all duration-300 ease-[cubic-bezier(0.2,0.8,0.2,1)] dark:bg-zinc-700 dark:ring-white/10"
          style={{ left: box.left, width: box.width }}
        />
      )}
      {options.map((option) => (
        <button
          key={option.value}
          ref={(el) => {
            if (el) refs.current.set(option.value, el);
          }}
          type="button"
          role="radio"
          aria-checked={option.value === value}
          title={option.title}
          onClick={() => onChange(option.value)}
          className={cx(
            "relative z-10 inline-flex items-center gap-1.5 rounded-full font-medium transition-colors",
            size === "sm" ? "px-2.5 py-1 text-xs" : "px-3.5 py-1.5 text-sm",
            option.value === value
              ? "text-zinc-900 dark:text-white"
              : "text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200",
          )}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

export function Switch({
  checked,
  onChange,
  label,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
}) {
  return (
    <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-zinc-600 dark:text-zinc-300">
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        onClick={() => onChange(!checked)}
        className={cx(
          "relative h-6 w-10 rounded-full transition-colors",
          checked ? "bg-zinc-900 dark:bg-white" : "bg-zinc-200 dark:bg-zinc-700",
        )}
      >
        <span
          className={cx(
            "absolute top-0.5 left-0.5 size-5 rounded-full bg-white shadow transition-transform dark:bg-zinc-900",
            checked && "translate-x-4",
          )}
        />
      </button>
      {label}
    </label>
  );
}
