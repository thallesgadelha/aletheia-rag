import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api, type SearchRequest } from "../api/client";
import { Badge, Button, Card, ErrorNote } from "../components/ui";
import { useIdentity } from "../state/identity";

type Mode = NonNullable<SearchRequest["mode"]>;
type Strategy = NonNullable<SearchRequest["strategy"]>;

const MODES: Mode[] = ["hybrid", "vector", "lexical"];
const STRATEGIES: Strategy[] = ["structure", "recursive", "fixed"];

function Select<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: T[];
  onChange: (value: T) => void;
}) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <span className="text-slate-500 dark:text-slate-400">{label}</span>
      <select
        value={value}
        onChange={(e) => onChange(e.target.value as T)}
        className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 dark:border-slate-700 dark:bg-slate-950"
      >
        {options.map((o) => (
          <option key={o}>{o}</option>
        ))}
      </select>
    </label>
  );
}

export function SearchView() {
  const { persona } = useIdentity();
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<Mode>("hybrid");
  const [strategy, setStrategy] = useState<Strategy>("structure");
  const [rerank, setRerank] = useState(false);
  const search = useMutation({
    mutationFn: (body: SearchRequest) => api.search(persona!.identity, body),
  });

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (persona && query.trim().length >= 2) search.mutate({ query, mode, strategy, rerank, top_k: 10 });
  }

  return (
    <div className="flex flex-col gap-5">
      <Card className="p-4">
        <form onSubmit={onSubmit} className="flex flex-col gap-3">
          <div className="flex flex-col gap-3 sm:flex-row">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search the documents you can read…"
              aria-label="Search query"
              className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-3 py-2.5 dark:border-slate-700 dark:bg-slate-950"
            />
            <Button type="submit" disabled={!persona || search.isPending}>
              {search.isPending ? "Searching…" : "Search"}
            </Button>
          </div>
          <div className="flex flex-wrap items-center gap-4">
            <Select label="Mode" value={mode} options={MODES} onChange={setMode} />
            <Select label="Chunking" value={strategy} options={STRATEGIES} onChange={setStrategy} />
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={rerank} onChange={(e) => setRerank(e.target.checked)} />
              Rerank
            </label>
          </div>
        </form>
      </Card>

      {search.error && <ErrorNote>{search.error.message}</ErrorNote>}

      {search.data && (
        <Card className="p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <span className="font-mono text-xs text-slate-500">{search.data.config}</span>
            <span className="flex flex-wrap gap-1">
              {Object.entries(search.data.timings_ms).map(([k, v]) => (
                <Badge key={k}>
                  {k} {v.toFixed(0)} ms
                </Badge>
              ))}
            </span>
          </div>
          {search.data.hits.length === 0 ? (
            <p className="text-sm text-slate-500">No results in the documents you can read.</p>
          ) : (
            <ol className="flex flex-col gap-3">
              {search.data.hits.map((hit, i) => (
                <li key={hit.chunk_id} className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="min-w-0 truncate font-medium">
                      {i + 1}. {hit.title}
                      {hit.section && <span className="font-normal text-slate-500"> — {hit.section}</span>}
                    </span>
                    <span className="shrink-0 font-mono text-xs text-slate-500">{hit.score.toFixed(4)}</span>
                  </div>
                  <p className="mt-1 line-clamp-3 text-sm text-slate-600 [overflow-wrap:anywhere] dark:text-slate-300">{hit.content}</p>
                  <p className="mt-1 truncate font-mono text-[11px] text-slate-400">{hit.external_id}</p>
                </li>
              ))}
            </ol>
          )}
        </Card>
      )}
    </div>
  );
}
