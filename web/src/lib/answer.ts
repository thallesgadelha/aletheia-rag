import type { AnswerCitation, Source, Usage } from "../api/client";

/** The `done` event: the authoritative final result. */
export interface AnswerDone {
  status: "answered" | "not_found" | "refused";
  answer: string;
  citations: AnswerCitation[];
  usage: Usage | null;
  timings_ms: Record<string, number>;
}

export type Segment = { kind: "text"; text: string } | { kind: "cite"; citation: number };

export interface AnswerState {
  phase: "idle" | "retrieving" | "streaming" | "done" | "error";
  question: string;
  sources: Source[];
  segments: Segment[];
  citations: AnswerCitation[];
  done: AnswerDone | null;
  error: string | null;
}

export type AnswerAction =
  | { type: "start"; question: string }
  | { type: "sources"; sources: Source[] }
  | { type: "delta"; text: string }
  | { type: "citation"; citation: AnswerCitation }
  | { type: "done"; done: AnswerDone }
  | { type: "error"; detail: string };

export const initialAnswer: AnswerState = {
  phase: "idle",
  question: "",
  sources: [],
  segments: [],
  citations: [],
  done: null,
  error: null,
};

export function answerReducer(state: AnswerState, action: AnswerAction): AnswerState {
  switch (action.type) {
    case "start":
      return { ...initialAnswer, phase: "retrieving", question: action.question };
    case "sources":
      return { ...state, sources: action.sources };
    case "delta": {
      const segments = [...state.segments];
      const last = segments.at(-1);
      if (last?.kind === "text") segments[segments.length - 1] = { kind: "text", text: last.text + action.text };
      else segments.push({ kind: "text", text: action.text });
      return { ...state, phase: "streaming", segments };
    }
    case "citation":
      return {
        ...state,
        citations: [...state.citations, action.citation],
        // A citation marks the text streamed just before it.
        segments: [...state.segments, { kind: "cite", citation: state.citations.length }],
      };
    case "done":
      return { ...state, phase: "done", done: action.done };
    case "error":
      return { ...state, phase: "error", error: action.detail };
  }
}

/** Stable display numbers [1], [2]… per source, in order of first citation. */
export function sourceNumbers(citations: AnswerCitation[]): Map<number, number> {
  const numbers = new Map<number, number>();
  for (const c of citations) {
    if (!numbers.has(c.source_index)) numbers.set(c.source_index, numbers.size + 1);
  }
  return numbers;
}

/** Split chunk text around cited spans, using absolute offsets from the API. */
export function highlightSpans(
  source: Source,
  citations: AnswerCitation[],
): { text: string; cited: boolean }[] {
  const spans = citations
    .filter((c) => c.source_index === source.index)
    .map((c) => [Math.max(0, c.char_start - source.char_start), Math.min(source.content.length, c.char_end - source.char_start)] as const)
    .filter(([a, b]) => b > a)
    .sort((x, y) => x[0] - y[0]);
  const parts: { text: string; cited: boolean }[] = [];
  let cursor = 0;
  for (const [start, end] of spans) {
    if (end <= cursor) continue;
    const from = Math.max(start, cursor);
    if (from > cursor) parts.push({ text: source.content.slice(cursor, from), cited: false });
    parts.push({ text: source.content.slice(from, end), cited: true });
    cursor = end;
  }
  if (cursor < source.content.length) parts.push({ text: source.content.slice(cursor), cited: false });
  return parts;
}
