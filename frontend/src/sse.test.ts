import { describe, expect, it } from "vitest";
import { SseParser, connectTripEvents } from "./sse";

describe("SseParser", () => {
  it("parses frames with id, event and data", () => {
    const frames = new SseParser().feed('id: 7\nevent: invalidate\ndata: {"topic":"trip"}\n\n');
    expect(frames).toEqual([{ event: "invalidate", id: "7", data: '{"topic":"trip"}' }]);
  });
  it("handles frames split across chunks", () => {
    const p = new SseParser();
    expect(p.feed("event: ready\nda")).toEqual([]);
    expect(p.feed('ta: {"lastEventId":3}\n')).toEqual([]);
    expect(p.feed("\n")).toEqual([{ event: "ready", id: undefined, data: '{"lastEventId":3}' }]);
  });
  it("ignores heartbeat comments and handles CRLF", () => {
    const frames = new SseParser().feed(": heartbeat\n\r\nevent: x\r\ndata: 1\r\n\r\n");
    expect(frames).toEqual([{ event: "x", id: undefined, data: "1" }]);
  });
  it("returns several frames from one chunk", () => {
    expect(new SseParser().feed("data: a\n\ndata: b\n\n").map((f) => f.data)).toEqual(["a", "b"]);
  });
});

function streamOf(chunks: string[]): ReadableStream<Uint8Array> {
  const enc = new TextEncoder();
  return new ReadableStream({
    start(c) {
      chunks.forEach((x) => c.enqueue(enc.encode(x)));
      c.close();
    },
  });
}

describe("connectTripEvents", () => {
  it("signals on connect and events, then resumes with Last-Event-ID after a drop", async () => {
    const seen: (string | undefined)[] = [];
    let call = 0;
    const fetchImpl = (async (_url: string, init: RequestInit) => {
      seen.push((init.headers as Record<string, string>)["Last-Event-ID"]);
      call += 1;
      const body = call === 1 ? streamOf(['event: ready\ndata: {"lastEventId":5}\n\n', 'id: 6\nevent: invalidate\ndata: {}\n\n']) : streamOf([]);
      return new Response(body, { status: 200 });
    }) as unknown as typeof fetch;
    let signals = 0;
    const conn = connectTripEvents("t", "tok", { onSignal: () => (signals += 1), onState: () => {} }, fetchImpl);
    await new Promise((r) => setTimeout(r, 900));
    conn.close();
    expect(seen[0]).toBeUndefined();
    expect(seen[1]).toBe("6");
    expect(signals).toBeGreaterThanOrEqual(3); // connect + event + reconnect
  });
  it("stops for good when access is revoked (404)", async () => {
    let calls = 0;
    const fetchImpl = (async () => {
      calls += 1;
      return new Response("{}", { status: 404 });
    }) as unknown as typeof fetch;
    const states: boolean[] = [];
    connectTripEvents("t", "tok", { onSignal: () => {}, onState: (s) => states.push(s) }, fetchImpl);
    await new Promise((r) => setTimeout(r, 300));
    expect(calls).toBe(1);
  });
});
