import { describe, expect, it } from "vitest";
import { parseSSE, readSSE } from "./sse";

describe("parseSSE", () => {
  it("parses complete messages and keeps the unfinished remainder", () => {
    const { messages, rest } = parseSSE('event: delta\ndata: {"text":"Hi"}\n\nevent: done\ndata: {"st');
    expect(messages).toEqual([{ event: "delta", data: '{"text":"Hi"}' }]);
    expect(rest).toBe('event: done\ndata: {"st');
  });

  it("handles CRLF, comments, multi-line data and default event names", () => {
    const { messages } = parseSSE(": keep-alive\r\n\r\ndata: a\r\ndata: b\r\n\r\n");
    expect(messages).toEqual([{ event: "message", data: "a\nb" }]);
  });
});

describe("readSSE", () => {
  it("reassembles messages split across network chunks", async () => {
    const parts = ["event: sour", 'ces\ndata: {"sources":[]}\n', "\nevent: done\ndata: {}\n\n"];
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const p of parts) controller.enqueue(new TextEncoder().encode(p));
        controller.close();
      },
    });
    const seen = [];
    for await (const m of readSSE(new Response(body))) seen.push(m.event);
    expect(seen).toEqual(["sources", "done"]);
  });
});
