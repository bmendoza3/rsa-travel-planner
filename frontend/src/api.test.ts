import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, isConflict, request, setToken } from "./api";

function reply(status: number, body: unknown, headers: Record<string, string> = {}) {
  return vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status, headers }));
}

describe("api client", () => {
  beforeEach(() => setToken("tok-1"));
  afterEach(() => {
    vi.unstubAllGlobals();
    setToken(null);
  });

  it("sends the bearer token and If-Match as a quoted version", async () => {
    const f = reply(200, { ok: true }, { ETag: '"5"' });
    vi.stubGlobal("fetch", f);
    const r = await request("POST", "/api/x", { a: 1 }, { ifMatch: 4 });
    const init = f.mock.calls[0][1] as RequestInit;
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer tok-1");
    expect((init.headers as Record<string, string>)["If-Match"]).toBe('"4"');
    expect(r.version).toBe(5);
  });

  it("turns a version conflict into an ApiError carrying the explanation", async () => {
    vi.stubGlobal("fetch", reply(409, { code: "VERSION_CONFLICT", message: "changed", details: { currentVersion: 3, changesSince: [{ version: 3 }] } }));
    const err = await request("PUT", "/api/x", {}, { ifMatch: 2 }).catch((e) => e);
    expect(isConflict(err)).toBe(true);
    expect((err as ApiError).details?.currentVersion).toBe(3);
  });

  it("maps network failures to a readable error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("boom")));
    const err = await request("GET", "/api/x").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.code).toBe("NETWORK");
  });

  it("keeps field errors from validation failures", async () => {
    vi.stubGlobal("fetch", reply(422, { code: "VALIDATION_ERROR", message: "bad", errors: [{ field: "name", message: "required" }] }));
    const err = (await request("POST", "/api/x", {}).catch((e) => e)) as ApiError;
    expect(err.errors?.[0].field).toBe("name");
  });
});
