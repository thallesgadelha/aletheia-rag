import type { AnswerState } from "../lib/answer";
import { sourceNumbers } from "../lib/answer";
import { Badge, Card, ErrorNote, Spinner } from "./ui";

const STATUS = {
  answered: { label: "Grounded answer", tone: "good" },
  not_found: { label: "Not in your documents", tone: "warn" },
  refused: { label: "Declined", tone: "bad" },
} as const;

function formatCost(cost: number | null | undefined): string {
  if (cost == null) return "—";
  return cost < 0.01 ? `$${cost.toFixed(4)}` : `$${cost.toFixed(3)}`;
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
    <Card className="p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold tracking-wide text-slate-500 uppercase dark:text-slate-400">
          Answer
        </h2>
        {done && <Badge tone={STATUS[done.status].tone}>{STATUS[done.status].label}</Badge>}
        {state.phase === "retrieving" && <Spinner label="Searching your documents…" />}
        {state.phase === "streaming" && <Spinner label="Writing…" />}
      </div>

      {state.error && <ErrorNote>{state.error}</ErrorNote>}

      <div className="text-[15px] leading-7 whitespace-pre-wrap [overflow-wrap:anywhere]" aria-live="polite">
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
                  className={
                    "mx-0.5 inline-flex -translate-y-1 items-center rounded px-1 align-baseline text-[11px] font-semibold " +
                    (activeSource === citation.source_index
                      ? "bg-brand-400 text-slate-950"
                      : "bg-slate-200 text-slate-700 hover:bg-brand-300 dark:bg-slate-700 dark:text-slate-200")
                  }
                >
                  {n}
                </button>
              );
            })
          : done?.answer}
      </div>

      {done?.usage && (
        <dl className="mt-4 flex flex-wrap gap-x-5 gap-y-1 border-t border-slate-100 pt-3 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
          <div className="flex gap-1">
            <dt>Model</dt>
            <dd className="font-mono">{done.usage.model}</dd>
          </div>
          <div className="flex gap-1">
            <dt>Tokens</dt>
            <dd className="font-mono">
              {done.usage.input_tokens.toLocaleString()} in · {done.usage.output_tokens.toLocaleString()} out
            </dd>
          </div>
          <div className="flex gap-1">
            <dt>Cost</dt>
            <dd className="font-mono">{formatCost(done.usage.cost_usd)}</dd>
          </div>
          {done.timings_ms.total != null && (
            <div className="flex gap-1">
              <dt>Time</dt>
              <dd className="font-mono">{(done.timings_ms.total / 1000).toFixed(1)} s</dd>
            </div>
          )}
        </dl>
      )}
    </Card>
  );
}
