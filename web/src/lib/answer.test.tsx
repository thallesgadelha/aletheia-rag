import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { AnswerCitation, Source } from "../api/client";
import { AnswerCard } from "../components/AnswerCard";
import { answerReducer, highlightSpans, initialAnswer, sourceNumbers, type AnswerAction } from "./answer";

const source: Source = {
  index: 0,
  chunk_id: "c0",
  document_id: "d0",
  external_id: "content/handbook/finance/expenses.md",
  title: "Expenses",
  section: "Travel > Meals",
  char_start: 1000,
  char_end: 1060,
  score: 0.9,
  content: "Meals while traveling are reimbursable up to 120 USD per day.",
};

const citation: AnswerCitation = {
  source_index: 0,
  document_id: "d0",
  external_id: source.external_id,
  title: "Expenses",
  section: "Travel > Meals",
  cited_text: "reimbursable up to 120 USD per day",
  char_start: 1026,
  char_end: 1060,
};

function run(actions: AnswerAction[]) {
  return actions.reduce(answerReducer, initialAnswer);
}

describe("answerReducer", () => {
  it("merges deltas and places citation markers after the text they support", () => {
    const state = run([
      { type: "start", question: "q" },
      { type: "sources", sources: [source] },
      { type: "delta", text: "Up to " },
      { type: "delta", text: "120 USD a day." },
      { type: "citation", citation },
    ]);
    expect(state.segments).toEqual([
      { kind: "text", text: "Up to 120 USD a day." },
      { kind: "cite", citation: 0 },
    ]);
    expect(state.phase).toBe("streaming");
  });

  it("numbers sources by first citation", () => {
    const second = { ...citation, source_index: 3 };
    expect([...sourceNumbers([second, citation, second])]).toEqual([
      [3, 1],
      [0, 2],
    ]);
  });
});

describe("highlightSpans", () => {
  it("marks exactly the cited span inside the chunk text", () => {
    const parts = highlightSpans(source, [citation]);
    expect(parts.filter((p) => p.cited).map((p) => p.text)).toEqual(["reimbursable up to 120 USD per day"]);
    expect(parts.map((p) => p.text).join("")).toBe(source.content);
  });
});

describe("AnswerCard", () => {
  it("shows streamed text with numbered citation markers when grounded", () => {
    const state = run([
      { type: "start", question: "q" },
      { type: "delta", text: "Up to 120 USD a day." },
      { type: "citation", citation },
      {
        type: "done",
        done: { status: "answered", answer: "Up to 120 USD a day.", citations: [citation], usage: null, timings_ms: {} },
      },
    ]);
    render(<AnswerCard state={state} activeSource={null} onSelectSource={() => {}} />);
    expect(screen.getByText("Up to 120 USD a day.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "1" })).toHaveAttribute("title", "Expenses — Travel > Meals");
    expect(screen.getByText("Grounded answer")).toBeInTheDocument();
  });

  it("replaces streamed text with the refusal when the answer was not grounded", () => {
    const state = run([
      { type: "start", question: "q" },
      { type: "delta", text: "Probably restart the server." },
      {
        type: "done",
        done: {
          status: "not_found",
          answer: "I couldn't find this in the documents you have access to.",
          citations: [],
          usage: null,
          timings_ms: {},
        },
      },
    ]);
    render(<AnswerCard state={state} activeSource={null} onSelectSource={() => {}} />);
    expect(screen.queryByText(/restart the server/)).not.toBeInTheDocument();
    expect(screen.getByText(/couldn't find this/)).toBeInTheDocument();
    expect(screen.getByText("Not in your documents")).toBeInTheDocument();
  });
});
