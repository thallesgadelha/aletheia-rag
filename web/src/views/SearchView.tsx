import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api, type SearchRequest } from "../api/client";
import { QueryCapsule } from "../components/QueryCapsule";
import { Badge, ErrorNote, SectionLabel, Segmented, Surface, Switch } from "../components/ui";
import { useIdentity } from "../state/identity";

type Mode = NonNullable<SearchRequest["mode"]>;
type Strategy = NonNullable<SearchRequest["strategy"]>;

const MODES: { value: Mode; label: string }[] = [
  { value: "hybrid", label: "Hybrid" },
  { value: "vector", label: "Vector" },
  { value: "lexical", label: "Lexical" },
];
const STRATEGIES: { value: Strategy; label: string }[] = [
  { value: "structure", label: "Structure" },
  { value: "recursive", label: "Recursive" },
  { value: "fixed", label: "Fixed" },
];

export function SearchView() {
  const { persona } = useIdentity();
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<Mode>("hybrid");
  const [strategy, setStrategy] = useState<Strategy>("structure");
  const [rerank, setRerank] = useState(false);
  const search = useMutation({
    mutationFn: (body: SearchRequest) => api.search(persona!.identity, body),
  });
  const hits = search.data?.hits ?? [];
  const top = Math.max(...hits.map((h) => h.score), 1e-9);

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6">
      <div className="text-center">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Search the evidence</h1>
        <p className="mt-2 text-sm text-zinc-500 dark:text-zinc-400">
          The retrieval layer on its own — compare search modes and chunking strategies.
        </p>
      </div>

      <QueryCapsule
        icon="search"
        label="Search query"
        value={query}
        onChange={setQuery}
        minLength={2}
        onSubmit={() => search.mutate({ query, mode, strategy, rerank, top_k: 10 })}
        placeholder="Search the documents you can read…"
        busy={search.isPending}
        disabled={!persona}
      />

      <div className="flex flex-wrap items-center justify-center gap-3">
        <Segmented label="Mode" value={mode} onChange={setMode} options={MODES} size="sm" />
        <Segmented label="Chunking" value={strategy} onChange={setStrategy} options={STRATEGIES} size="sm" />
        <Switch checked={rerank} onChange={setRerank} label="Rerank" />
      </div>

      {search.error && <ErrorNote>{search.error.message}</ErrorNote>}

      {search.data && (
        <Surface className="animate-rise p-4 sm:p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <SectionLabel>{hits.length} results</SectionLabel>
            <span className="flex flex-wrap gap-1.5">
              {Object.entries(search.data.timings_ms).map(([k, v]) => (
                <Badge key={k}>
                  {k} <span className="font-mono">{v.toFixed(0)} ms</span>
                </Badge>
              ))}
            </span>
          </div>
          {hits.length === 0 ? (
            <p className="rounded-2xl bg-zinc-50 p-4 text-sm text-zinc-500 dark:bg-zinc-900/40">
              No results in the documents you can read.
            </p>
          ) : (
            <ol className="flex flex-col gap-2">
              {hits.map((hit, i) => (
                <li
                  key={hit.chunk_id}
                  className="rounded-2xl bg-zinc-50 p-4 transition hover:bg-white hover:shadow-float dark:bg-zinc-900/40 dark:hover:bg-zinc-900"
                >
                  <div className="flex items-start justify-between gap-4">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-medium">
                        <span className="mr-2 font-mono text-xs text-zinc-400">{String(i + 1).padStart(2, "0")}</span>
                        {hit.title}
                      </p>
                      {hit.section && (
                        <p className="truncate text-xs text-zinc-500 dark:text-zinc-400">{hit.section}</p>
                      )}
                    </div>
                    <div className="flex shrink-0 flex-col items-end gap-1">
                      <span className="font-mono text-[11px] text-zinc-500">{hit.score.toFixed(4)}</span>
                      <span className="h-1 w-16 overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-800">
                        <span
                          className="block h-full rounded-full bg-gradient-to-r from-violet-500 to-lumen-400"
                          style={{ width: `${Math.max(6, (hit.score / top) * 100)}%` }}
                        />
                      </span>
                    </div>
                  </div>
                  <p className="mt-2 line-clamp-3 text-sm leading-6 text-zinc-600 [overflow-wrap:anywhere] dark:text-zinc-300">
                    {hit.content}
                  </p>
                  <p className="mt-2 truncate font-mono text-[10px] text-zinc-400">{hit.external_id}</p>
                </li>
              ))}
            </ol>
          )}
        </Surface>
      )}
    </div>
  );
}
