import { useEffect, useRef } from "react";
import type { AnswerCitation, Source } from "../api/client";
import { highlightSpans, sourceNumbers } from "../lib/answer";
import { Badge, Card, cx } from "./ui";

function SourceCard({
  source,
  number,
  citations,
  active,
  onSelect,
}: {
  source: Source;
  number: number | undefined;
  citations: AnswerCitation[];
  active: boolean;
  onSelect: () => void;
}) {
  const ref = useRef<HTMLElement>(null);
  const textRef = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (!active) return;
    ref.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    // Bring the first cited span into view inside the (scrollable) chunk text.
    const box = textRef.current;
    const mark = box?.querySelector("mark");
    // The box is `relative`, so the mark's offsetTop is measured from the box itself.
    if (box && mark) box.scrollTop = Math.max(0, mark.offsetTop - box.clientHeight / 3);
  }, [active, citations]);
  const cited = number !== undefined;

  return (
    <article
      ref={ref}
      className={cx(
        "rounded-lg border p-3 transition",
        active
          ? "border-brand-400 bg-brand-50 dark:border-brand-500 dark:bg-brand-900/20"
          : "border-slate-200 dark:border-slate-800",
        !cited && "opacity-70",
      )}
    >
      <button type="button" onClick={onSelect} className="flex w-full items-start gap-2 text-left">
        <span
          className={cx(
            "mt-0.5 inline-flex size-5 shrink-0 items-center justify-center rounded text-[11px] font-semibold",
            cited ? "bg-slate-900 text-white dark:bg-brand-400 dark:text-slate-950" : "bg-slate-100 text-slate-400 dark:bg-slate-800",
          )}
        >
          {number ?? "·"}
        </span>
        <span className="min-w-0">
          <span className="block truncate font-medium">{source.title}</span>
          {source.section && (
            <span className="block truncate text-xs text-slate-500 dark:text-slate-400">{source.section}</span>
          )}
          <span className="block truncate font-mono text-[11px] text-slate-400">{source.external_id}</span>
        </span>
      </button>
      {active && (
        <p
          ref={textRef}
          className="relative mt-3 max-h-72 overflow-y-auto border-t [overflow-wrap:anywhere] border-slate-200 pt-3 text-sm leading-6 whitespace-pre-wrap text-slate-700 dark:border-slate-800 dark:text-slate-300">
          {highlightSpans(source, citations).map((part, i) =>
            part.cited ? <mark key={i}>{part.text}</mark> : <span key={i}>{part.text}</span>,
          )}
        </p>
      )}
    </article>
  );
}

export function SourcesPanel({
  sources,
  citations,
  activeSource,
  onSelectSource,
}: {
  sources: Source[];
  citations: AnswerCitation[];
  activeSource: number | null;
  onSelectSource: (index: number) => void;
}) {
  const numbers = sourceNumbers(citations);
  // Cited sources first, in citation order; then the rest of the evidence.
  const ordered = [...sources].sort(
    (a, b) => (numbers.get(a.index) ?? 1e9) - (numbers.get(b.index) ?? 1e9) || a.index - b.index,
  );

  return (
    <Card className="p-4">
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-semibold tracking-wide text-slate-500 uppercase dark:text-slate-400">Sources</h2>
        <Badge>{sources.length} retrieved · {numbers.size} cited</Badge>
      </div>
      {sources.length === 0 ? (
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Evidence appears here — only from documents you are allowed to read.
        </p>
      ) : (
        <div className="flex flex-col gap-2">
          {ordered.map((source) => (
            <SourceCard
              key={source.chunk_id}
              source={source}
              number={numbers.get(source.index)}
              citations={citations}
              active={activeSource === source.index}
              onSelect={() => onSelectSource(source.index)}
            />
          ))}
        </div>
      )}
    </Card>
  );
}
