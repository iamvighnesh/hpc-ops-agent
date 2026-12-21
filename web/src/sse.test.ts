import { describe, expect, it } from "vitest";

import { SseParser, readEvents } from "./sse";

describe("SseParser", () => {
  it("joins an event split across chunks", () => {
    const parser = new SseParser();
    expect(parser.push("event: to")).toEqual([]);
    expect(parser.push('ol\ndata: {"a":')).toEqual([]);
    expect(parser.push("1}\n\n")).toEqual([{ event: "tool", data: '{"a":1}' }]);
  });

  it("accepts CRLF, also when a CRLF is split between chunks", () => {
    const parser = new SseParser();
    expect(parser.push("event: run\r\ndata: x\r")).toEqual([]);
    expect(parser.push("\n\r\n")).toEqual([{ event: "run", data: "x" }]);
  });

  it("joins multi-line data with newlines and skips comments", () => {
    const parser = new SseParser();
    const events = parser.push(": ping\n\ndata: one\ndata: two\n\n");
    expect(events).toEqual([{ event: "message", data: "one\ntwo" }]);
  });
});

describe("readEvents", () => {
  it("yields every event, including a last one without its blank line", async () => {
    const encoder = new TextEncoder();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode("event: a\ndata: 1\n\nevent: b\n"));
        controller.enqueue(encoder.encode("data: 2"));
        controller.close();
      },
    });
    const events = [];
    for await (const event of readEvents(body)) events.push(event);
    expect(events).toEqual([
      { event: "a", data: "1" },
      { event: "b", data: "2" },
    ]);
  });
});
