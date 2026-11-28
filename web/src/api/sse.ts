/**
 * Server-Sent Events over fetch. EventSource only supports GET, and /v1/ask/stream is a POST.
 */

export interface SSEMessage {
  event: string;
  data: string;
}

/** Parse complete messages out of a buffer; return them plus the unfinished remainder. */
export function parseSSE(buffer: string): { messages: SSEMessage[]; rest: string } {
  const normalized = buffer.replace(/\r\n/g, "\n");
  const blocks = normalized.split("\n\n");
  const rest = blocks.pop() ?? "";
  const messages: SSEMessage[] = [];
  for (const block of blocks) {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith(":")) continue; // comment / keep-alive
      const colon = line.indexOf(":");
      const field = colon === -1 ? line : line.slice(0, colon);
      const value = colon === -1 ? "" : line.slice(colon + 1).replace(/^ /, "");
      if (field === "event") event = value;
      else if (field === "data") data.push(value);
    }
    if (data.length) messages.push({ event, data: data.join("\n") });
  }
  return { messages, rest };
}

export async function* readSSE(response: Response): AsyncGenerator<SSEMessage> {
  if (!response.body) return;
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += value;
    const { messages, rest } = parseSSE(buffer);
    buffer = rest;
    yield* messages;
  }
  const { messages } = parseSSE(buffer + "\n\n");
  yield* messages;
}
