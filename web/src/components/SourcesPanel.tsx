import { FileText } from "lucide-react";
import { useEffect, useRef } from "react";
import type { AnswerCitation, Source } from "../api/client";
import { highlightSpans, sourceNumbers } from "../lib/answer";
import { Badge, SectionLabel, Surface, cx } from "./ui";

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
        "rounded-2xl transition-all",
        active
          ? "bg-white shadow-float ring-1 ring-lumen-300 dark:bg-zinc-900 dark:ring-lumen-500/40"
          : "bg-zinc-50 ring-1 ring-transparent hover:bg-white hover:ring-line dark:bg-zinc-900/40 dark:hover:bg-zinc-900 dark:hover:ring-line-dark",
        !cited && !active && "opacity-75",
      )}
    >
      <button type="button" onClick={onSelect} className="flex w-full items-start gap-3 p-3 text-left">
        <span
          className={cx(
            "mt-0.5 inline-flex size-7 shrink-0 items-center justify-center rounded-xl text-[11px] font-semibold",
            cited
              ? "bg-zinc-900 text-white dark:bg-white dark:text-zinc-900"
              : "bg-zinc-200/70 text-zinc-400 dark:bg-zinc-800",
          )}
        >
          {number ?? <FileText className="size-3.5" aria-hidden />}
        </span>
        <span className="min-w-0">
          <span className="block truncate text-sm font-medium">{source.title}</span>
          {source.section && (
            <span className="block truncate text-xs text-zinc-500 dark:text-zinc-400">{source.section}</span>
          )}
          <span className="mt-0.5 block truncate font-mono text-[10px] text-zinc-400">{source.external_id}</span>
        </span>
      </button>
      {active && (
        <p
          ref={textRef}
          className="relative mx-3 mb-3 max-h-72 overflow-y-auto rounded-xl bg-zinc-50 p-3 text-[13px] leading-6 whitespace-pre-wrap text-zinc-600 [overflow-wrap:anywhere] dark:bg-zinc-950/60 dark:text-zinc-300"
        >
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
    <Surface className="p-4 sm:p-5">
      <div className="mb-4 flex items-center justify-between gap-2">
        <SectionLabel>Sources</SectionLabel>
        <Badge>
          {sources.length} retrieved · {numbers.size} cited
        </Badge>
      </div>
      {sources.length === 0 ? (
        <p className="rounded-2xl bg-zinc-50 p-4 text-sm text-zinc-500 dark:bg-zinc-900/40 dark:text-zinc-400">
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
    </Surface>
  );
}
