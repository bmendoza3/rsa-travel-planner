import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { ApiError, setToken } from "./api";
import { Conflict } from "./Conflict";
import { Assistant, Bookings, Documents, Plan, type Ctx } from "./tabs";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setToken(null);
});

const snap = (over: Record<string, any> = {}): any => ({
  trip: { id: "t", name: "Lisbon", role: "editor", version: 3, startsOn: "2031-02-10", endsOn: "2031-02-12", destinations: ["Lisbon"] },
  itinerary: {
    tripVersion: 3, notes: [], issues: [],
    items: [{ id: "i1", position: 1, offerId: "o1", title: "Urban Stay", category: "accommodation", startsAt: "2031-02-10T14:00:00+00:00", endsAt: "2031-02-12T11:00:00+00:00", travelers: 2, validUntil: "2031-01-01T13:00:00+00:00", price: { amount: "190.00", currency: "USD" } }],
  },
  budget: {}, bookings: [], documents: [], members: null, ...over,
});
const ctx = (s: any, over: Partial<Ctx> = {}): Ctx => ({ snap: s, tripId: "t", run: vi.fn(), reload: vi.fn(), canEdit: true, ...over });

describe("login", () => {
  it("shows a readable error for bad credentials and does not store a token", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: "UNAUTHORIZED", message: "Invalid email or password." }), { status: 401 })));
    render(<App />);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect((await screen.findByRole("alert")).textContent).toContain("Invalid email or password");
    expect(sessionStorage.getItem("token")).toBeNull();
  });
});

describe("conflict explanation", () => {
  it("says nothing was saved and who changed what", () => {
    const err = new ApiError(409, "VERSION_CONFLICT", "changed", {
      yourVersion: 2, currentVersion: 4,
      changesSince: [
        { version: 3, action: "itinerary.item_added", summary: { title: "Boat tour" }, at: "2031-01-01T12:05:00+00:00", actor: { displayName: "Beto" } },
        { version: 4, action: "itinerary.item_removed", summary: {}, at: "2031-01-01T12:06:00+00:00", actor: { displayName: "Ana (organizer)" } },
      ],
    });
    render(<Conflict error={err} onDismiss={() => {}} />);
    const text = screen.getByRole("alert").textContent ?? "";
    expect(text).toContain("not saved");
    expect(text).toContain("Beto added an item (Boat tour)");
    expect(text).toContain("Ana (organizer) removed an item");
  });
});

describe("plan", () => {
  it("lets editors change the plan but not remove items that have a booking", () => {
    const s = snap({ bookings: [{ id: "b1", itemId: "i1", status: "confirmed" }] });
    render(<Plan {...ctx(s)} />);
    expect((screen.getByRole("button", { name: "Remove" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("Confirmed")).toBeTruthy();
  });
  it("hides every editing control from viewers", () => {
    render(<Plan {...ctx(snap({ trip: { ...snap().trip, role: "viewer" } }), { canEdit: false })} />);
    expect(screen.queryByRole("button", { name: "Remove" })).toBeNull();
    expect(screen.queryByText("Search options")).toBeNull();
  });
  it("sends the on-screen version as If-Match when removing", async () => {
    const run = vi.fn();
    render(<Plan {...ctx(snap(), { run })} />);
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(run).toHaveBeenCalledOnce();
    const f = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", f);
    await run.mock.calls[0][0]();
    expect((f.mock.calls[0][1] as RequestInit).headers).toMatchObject({ "If-Match": '"3"' });
  });
});

describe("bookings", () => {
  it("tells the user an unresolved booking must not be booked again and offers a refresh", () => {
    const s = snap({ bookings: [{ id: "b1", itemId: "i1", itemTitle: "Urban Stay", status: "unknown", acceptedPrice: null }] });
    render(<Bookings {...ctx(s)} />);
    expect(screen.getByText("Unresolved")).toBeTruthy();
    expect(screen.getAllByText(/Do not book it again/).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Refresh status" })).toBeTruthy();
  });
  it("requires accepting a changed price before it can be booked", async () => {
    const review = { items: [{ itemId: "i1", title: "Urban Stay", status: "price_changed", delta: "50.00", saved: { price: { amount: "190.00" } }, current: { offerRevision: "r2", price: { amount: "240.00", currency: "USD" } } }], alreadyBooked: [] };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(review), { status: 200 })));
    render(<Bookings {...ctx(snap())} />);
    await userEvent.click(screen.getByRole("button", { name: /Review current prices/ }));
    const book = await screen.findByRole("button", { name: "Confirm and book selected" });
    await userEvent.click(screen.getByLabelText("Select Urban Stay"));
    expect((book as HTMLButtonElement).disabled).toBe(true); // changed price not accepted yet
    await userEvent.click(screen.getByLabelText("I accept the new price"));
    await waitFor(() => expect((book as HTMLButtonElement).disabled).toBe(false));
  });
});

describe("documents", () => {
  it("shows waiting, in progress, complete and failed states with the right actions", () => {
    const docs = ["queued", "generating", "ready", "failed"].map((status, i) => ({ id: `d${i}`, status, tripVersion: i + 1, generatedAt: "2031-01-01T12:00:00+00:00", downloadUrl: "/x", errorMessage: "boom" }));
    render(<Documents {...ctx(snap({ documents: docs }))} />);
    for (const label of ["Waiting", "In progress", "Complete", "Failed"]) expect(screen.getByText(label)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Download PDF" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  });
});

describe("assistant answers (Markdown from the model is untrusted)", () => {
  async function ask(answer: string) {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ answer, toolCalls: [], limitations: [] }), { status: 200 })));
    const { container } = render(<Assistant {...ctx(snap())} />);
    await userEvent.type(screen.getByLabelText("Ask the assistant"), "hi");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    await screen.findByText(/Looked at/);
    return container;
  }

  it("renders bold, headings, lists and tables instead of raw symbols", async () => {
    const c = await ask("### Budget\n\n- **Total**: 1500 USD\n\n| Hotel | Price |\n|---|---|\n| Urban | 190.00 |");
    expect(c.querySelector("h3")?.textContent).toBe("Budget");
    expect(c.querySelector(".answer strong")?.textContent).toBe("Total");
    expect(c.querySelector("li")).not.toBeNull();
    expect(c.querySelector("table td")?.textContent).toBe("Urban");
    expect(c.textContent).not.toContain("**");
  });

  it("never turns model output into live HTML, scripts or links", async () => {
    const c = await ask('<img src=x onerror="alert(1)"><script>alert(2)</script> [click](http://evil.example)');
    expect(c.querySelector("img, script")).toBeNull();
    expect(c.querySelector("a")).toBeNull();
    expect(c.textContent).toContain("click");
  });
});
