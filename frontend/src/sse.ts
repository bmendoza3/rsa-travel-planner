// Fetch-based SSE (EventSource cannot send an Authorization header). Events are only hints:
// callers must reload snapshots on every event, on `ready`, on `reset` and after reconnects.

export interface SseFrame {
  event: string;
  id?: string;
  data: string;
}

/** Incremental parser: feed text chunks, get complete frames (handles split chunks, comments). */
export class SseParser {
  private buffer = "";
  feed(chunk: string): SseFrame[] {
    this.buffer += chunk.replace(/\r\n/g, "\n");
    const frames: SseFrame[] = [];
    let index: number;
    while ((index = this.buffer.indexOf("\n\n")) >= 0) {
      const raw = this.buffer.slice(0, index);
      this.buffer = this.buffer.slice(index + 2);
      let event = "message";
      let id: string | undefined;
      const data: string[] = [];
      for (const line of raw.split("\n")) {
        if (line.startsWith(":") || line === "") continue;
        const colon = line.indexOf(":");
        const field = colon < 0 ? line : line.slice(0, colon);
        const value = colon < 0 ? "" : line.slice(colon + 1).replace(/^ /, "");
        if (field === "event") event = value;
        else if (field === "id") id = value;
        else if (field === "data") data.push(value);
      }
      if (data.length || event !== "message") frames.push({ event, id, data: data.join("\n") });
    }
    return frames;
  }
}

export interface Connection {
  close(): void;
}

export function connectTripEvents(
  tripId: string,
  token: string,
  handlers: { onSignal: () => void; onState: (live: boolean) => void },
  fetchImpl: typeof fetch = fetch,
): Connection {
  let stopped = false;
  let lastId: string | undefined;
  let controller: AbortController | undefined;

  async function loop(): Promise<void> {
    let delay = 500;
    while (!stopped) {
      controller = new AbortController();
      try {
        const headers: Record<string, string> = { Authorization: `Bearer ${token}` };
        if (lastId) headers["Last-Event-ID"] = lastId;
        const response = await fetchImpl(`/api/trips/${tripId}/events`, { headers, signal: controller.signal });
        if (!response.ok || !response.body) throw new Error(`status ${response.status}`);
        if (response.status === 401 || response.status === 404) {
          handlers.onState(false);
          return;
        }
        handlers.onState(true);
        handlers.onSignal(); // (re)connected: reload the snapshot, do not trust missed events
        delay = 500;
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        const parser = new SseParser();
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          for (const frame of parser.feed(decoder.decode(value, { stream: true }))) {
            if (frame.id) lastId = frame.id;
            if (frame.event === "ready") {
              if (!lastId) lastId = String(JSON.parse(frame.data).lastEventId);
            } else handlers.onSignal();
          }
        }
      } catch {
        if (stopped) return;
      }
      handlers.onState(false);
      await new Promise((r) => setTimeout(r, delay));
      delay = Math.min(delay * 2, 8000);
    }
  }
  void loop();
  return {
    close() {
      stopped = true;
      controller?.abort();
    },
  };
}
