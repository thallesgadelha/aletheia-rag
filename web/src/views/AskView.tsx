import { ShieldCheck } from "lucide-react";
import { useReducer, useRef, useState } from "react";
import { api, ApiError, type AnswerCitation, type Source } from "../api/client";
import { readSSE } from "../api/sse";
import { AnswerCard } from "../components/AnswerCard";
import { QueryCapsule } from "../components/QueryCapsule";
import { SourcesPanel } from "../components/SourcesPanel";
import { cx } from "../components/ui";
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
  const idle = state.phase === "idle";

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

  const firstName = persona?.user.display_name.replace(/\s*\(.*\)/, "") ?? "";

  return (
    <div className="flex flex-col gap-6">
      <div className={cx("mx-auto flex w-full max-w-3xl flex-col items-center text-center transition-all", idle ? "pt-10 sm:pt-16" : "pt-0")}>
        {idle && (
          <>
            <span className="mb-5 inline-flex items-center gap-2 rounded-full bg-white/80 py-1 pr-3 pl-1 text-xs font-medium text-zinc-600 shadow-sm ring-1 ring-black/[0.04] backdrop-blur dark:bg-zinc-900/70 dark:text-zinc-300 dark:ring-white/10">
              <span className="rounded-full bg-zinc-900 px-2 py-0.5 text-[10px] font-semibold tracking-wide text-white dark:bg-white dark:text-zinc-900">
                RAG
              </span>
              Every claim with its source
            </span>
            <h1 className="text-4xl font-semibold tracking-tight text-balance sm:text-6xl">
              <span className="text-gradient">Truth, grounded</span>
              <br />
              in your knowledge.
            </h1>
            <p className="mt-4 max-w-xl text-[15px] text-pretty text-zinc-500 dark:text-zinc-400">
              Ask anything about the company handbook. Answers come only from documents{" "}
              {firstName ? <strong className="font-medium text-zinc-700 dark:text-zinc-200">{firstName}</strong> : "you"}{" "}
              is allowed to read — switch persona to see the difference.
            </p>
          </>
        )}

        <div className={cx("w-full", idle ? "mt-8" : "mt-0")}>
          <QueryCapsule
            label="Question"
            value={question}
            onChange={setQuestion}
            onSubmit={() => void ask(question)}
            placeholder={persona ? `Ask as ${firstName}…` : "Pick a persona first"}
            busy={busy}
            disabled={!persona}
            autoFocus
          />
        </div>

        <div className={cx("flex flex-wrap justify-center gap-2", idle ? "mt-5" : "mt-3")}>
          {EXAMPLES.map((example) => (
            <button
              key={example}
              type="button"
              disabled={busy || !persona}
              onClick={() => {
                setQuestion(example);
                void ask(example);
              }}
              className="rounded-full bg-white/70 px-3.5 py-1.5 text-xs text-zinc-600 ring-1 ring-black/[0.05] backdrop-blur transition hover:-translate-y-px hover:bg-white hover:text-zinc-900 hover:shadow-sm disabled:opacity-50 dark:bg-zinc-900/60 dark:text-zinc-300 dark:ring-white/10 dark:hover:bg-zinc-800 dark:hover:text-white"
            >
              {example}
            </button>
          ))}
        </div>

        {idle && (
          <p className="mt-10 inline-flex items-center gap-1.5 text-xs text-zinc-400 dark:text-zinc-500">
            <ShieldCheck className="size-3.5" aria-hidden />
            Access control is enforced in the database — restricted content never reaches the model.
          </p>
        )}
      </div>

      {!idle && (
        <div className="grid animate-rise grid-cols-1 items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,26rem)]">
          <AnswerCard state={state} activeSource={activeSource} onSelectSource={setActiveSource} />
          <div className="lg:sticky lg:top-24">
            <SourcesPanel
              sources={state.sources}
            citations={state.done?.status === "answered" || !state.done ? state.citations : []}
              activeSource={activeSource}
              onSelectSource={setActiveSource}
            />
          </div>
        </div>
      )}
    </div>
  );
}
