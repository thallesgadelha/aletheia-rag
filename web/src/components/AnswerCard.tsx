import { Clock, Coins, Cpu, Hash } from "lucide-react";
import type { ReactNode } from "react";
import type { AnswerState } from "../lib/answer";
import { sourceNumbers } from "../lib/answer";
import { Badge, ErrorNote, Orb, SectionLabel, Surface, ThinkingPill, cx } from "./ui";

const STATUS = {
  answered: { label: "Grounded answer", tone: "good" },
  not_found: { label: "Not in your documents", tone: "warn" },
  refused: { label: "Declined", tone: "bad" },
} as const;

function formatCost(cost: number | null | undefined): string {
  if (cost == null) return "—";
  if (cost === 0) return "$0";
  return cost < 0.01 ? `$${cost.toFixed(4)}` : `$${cost.toFixed(3)}`;
}

function Stat({ icon, label, children }: { icon: ReactNode; label: string; children: ReactNode }) {
  return (
    <div className="inline-flex items-center gap-1.5 rounded-full bg-zinc-100 px-2.5 py-1 dark:bg-zinc-800/80" title={label}>
      <span className="text-zinc-400" aria-hidden>
        {icon}
      </span>
      <dt className="sr-only">{label}</dt>
      <dd className="font-mono text-[11px] text-zinc-600 dark:text-zinc-300">{children}</dd>
    </div>
  );
}

export function AnswerCard({
  state,
  activeSource,
  onSelectSource,
}: {
  state: AnswerState;
  activeSource: number | null;
  onSelectSource: (index: number) => void;
}) {
  const numbers = sourceNumbers(state.citations);
  const done = state.done;
  // `done` is authoritative: a non-answer replaces whatever text was streamed.
  const showStreamed = !done || done.status === "answered";

  return (
    <Surface className="p-6 sm:p-7">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <Orb size={22} busy={state.phase === "retrieving" || state.phase === "streaming"} />
          <SectionLabel>Answer</SectionLabel>
        </div>
        {done && <Badge tone={STATUS[done.status].tone}>{STATUS[done.status].label}</Badge>}
        {state.phase === "retrieving" && <ThinkingPill label="Searching your documents…" />}
        {state.phase === "streaming" && <ThinkingPill label="Writing…" />}
      </div>

      {state.question && (
        <p className="mb-3 text-sm font-medium text-zinc-500 dark:text-zinc-400">“{state.question}”</p>
      )}

      {state.error && <ErrorNote>{state.error}</ErrorNote>}

      <div className="text-[16px] leading-8 whitespace-pre-wrap [overflow-wrap:anywhere]" aria-live="polite">
        {showStreamed
          ? state.segments.map((segment, i) => {
              if (segment.kind === "text") return <span key={i}>{segment.text}</span>;
              const citation = state.citations[segment.citation];
              if (!citation) return null;
              const n = numbers.get(citation.source_index);
              return (
                <button
                  key={i}
                  type="button"
                  onClick={() => onSelectSource(citation.source_index)}
                  title={`${citation.title}${citation.section ? ` — ${citation.section}` : ""}`}
                  className={cx(
                    "mx-0.5 inline-flex h-5 min-w-5 -translate-y-0.5 items-center justify-center rounded-full px-1.5 align-middle text-[11px] font-semibold transition",
                    activeSource === citation.source_index
                      ? "bg-zinc-900 text-white dark:bg-white dark:text-zinc-900"
                      : "bg-lumen-100 text-lumen-900 ring-1 ring-lumen-300 hover:bg-lumen-300 dark:bg-lumen-900/50 dark:text-lumen-100 dark:ring-lumen-500/40",
                  )}
                >
                  {n}
                </button>
              );
            })
          : done?.answer}
        {state.phase === "streaming" && (
          <span className="ml-0.5 inline-block h-5 w-[2px] translate-y-1 animate-pulse rounded bg-violet-500" aria-hidden />
        )}
      </div>

      {done?.usage && (
        <dl className="mt-6 flex flex-wrap gap-1.5 border-t border-line pt-4 dark:border-line-dark">
          <Stat icon={<Cpu className="size-3.5" />} label="Model">
            {done.usage.model}
          </Stat>
          <Stat icon={<Hash className="size-3.5" />} label="Tokens">
            {done.usage.input_tokens.toLocaleString()} in · {done.usage.output_tokens.toLocaleString()} out
          </Stat>
          <Stat icon={<Coins className="size-3.5" />} label="Cost">
            {formatCost(done.usage.cost_usd)}
          </Stat>
          {done.timings_ms.total != null && (
            <Stat icon={<Clock className="size-3.5" />} label="Time">
              {(done.timings_ms.total / 1000).toFixed(1)} s
            </Stat>
          )}
        </dl>
      )}
    </Surface>
  );
}
