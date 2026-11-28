import { useReducer, useRef, useState, type FormEvent } from "react";
import { api, ApiError, type AnswerCitation, type Source } from "../api/client";
import { readSSE } from "../api/sse";
import { AnswerCard } from "../components/AnswerCard";
import { SourcesPanel } from "../components/SourcesPanel";
import { Button, Card } from "../components/ui";
import { answerReducer, initialAnswer, type AnswerDone } from "../lib/answer";
import { useIdentity } from "../state/identity";

const EXAMPLES = [
  "How do I report a phishing email?",
  "What is the daily limit for meals when traveling?",
  "Who approves an exception during a production change lock?",
  "How long is parental leave?",
  "How quickly must a critical vulnerability be fixed?",
];

export function AskView() {
  const { persona } = useIdentity();
  const [question, setQuestion] = useState("");
  const [state, dispatch] = useReducer(answerReducer, initialAnswer);
  const [activeSource, setActiveSource] = useState<number | null>(null);
  const abort = useRef<AbortController | null>(null);
  const busy = state.phase === "retrieving" || state.phase === "streaming";

  async function ask(text: string) {
    if (!persona || !text.trim()) return;
    abort.current?.abort();
    const controller = new AbortController();
    abort.current = controller;
    setActiveSource(null);
    dispatch({ type: "start", question: text });
    try {
      const response = await api.askStream(persona.identity, { question: text }, controller.signal);
      for await (const message of readSSE(response)) {
        const data: unknown = JSON.parse(message.data);
        switch (message.event) {
          case "sources":
            dispatch({ type: "sources", sources: (data as { sources: Source[] }).sources });
            break;
          case "delta":
            dispatch({ type: "delta", text: (data as { text: string }).text });
            break;
          case "citation": {
            const citation = data as AnswerCitation;
            dispatch({ type: "citation", citation });
            setActiveSource((current) => current ?? citation.source_index);
            break;
          }
          case "done":
            dispatch({ type: "done", done: data as AnswerDone });
            break;
          case "error":
            dispatch({ type: "error", detail: (data as { detail: string }).detail });
            break;
        }
      }
    } catch (error) {
      if (controller.signal.aborted) return;
      dispatch({
        type: "error",
        detail: error instanceof ApiError ? error.message : "Could not reach the server.",
      });
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault();
    void ask(question);
  }

  return (
    <div className="flex flex-col gap-5">
      <Card className="p-4">
        <form onSubmit={onSubmit} className="flex flex-col gap-3 sm:flex-row">
          <label className="sr-only" htmlFor="question">
            Question
          </label>
          <input
            id="question"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder={persona ? `Ask as ${persona.user.display_name}…` : "Pick a persona first"}
            className="min-w-0 flex-1 rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-[15px] dark:border-slate-700 dark:bg-slate-950"
            autoFocus
          />
          <Button type="submit" disabled={!persona || busy || question.trim().length < 3}>
            {busy ? "Asking…" : "Ask"}
          </Button>
        </form>
        <div className="mt-3 flex flex-wrap gap-2">
          {EXAMPLES.map((example) => (
            <button
              key={example}
              type="button"
              disabled={busy || !persona}
              onClick={() => {
                setQuestion(example);
                void ask(example);
              }}
              className="rounded-full border border-slate-200 px-3 py-1 text-xs text-slate-600 transition hover:border-brand-400 hover:text-slate-900 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300 dark:hover:text-white"
            >
              {example}
            </button>
          ))}
        </div>
      </Card>

      {state.phase !== "idle" && (
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,26rem)]">
          <AnswerCard state={state} activeSource={activeSource} onSelectSource={setActiveSource} />
          <SourcesPanel
            sources={state.sources}
            citations={state.done?.status === "answered" || !state.done ? state.citations : []}
            activeSource={activeSource}
            onSelectSource={setActiveSource}
          />
        </div>
      )}
    </div>
  );
}
