import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useState } from "react";
import { ApiError, downloadFile, messageOf, request } from "./api";
import { BOOKING_LABEL, DOC_LABEL, usd, when } from "./format";
import type { Snapshot } from "./TripView";

export interface Ctx {
  snap: Snapshot;
  tripId: string;
  run: (fn: () => Promise<unknown>) => Promise<void>;
  reload: () => Promise<void>;
  canEdit: boolean;
}

const Badge = ({ tone, children, title }: { tone: string; children: React.ReactNode; title?: string }) => (
  <span className={`badge ${tone}`} title={title}>{children}</span>
);

function BookingBadge({ status }: { status?: string | null }) {
  if (!status) return null;
  const l = BOOKING_LABEL[status] ?? { text: status, tone: "info", hint: "" };
  return <Badge tone={l.tone} title={l.hint}>{l.text}</Badge>;
}

// ---------------------------------------------------------------------------------------- Plan
export function Plan(ctx: Ctx) {
  const { snap, tripId, run, canEdit } = ctx;
  const it = snap.itinerary;
  const base = `/api/trips/${tripId}/itinerary`;
  const active = new Map(snap.bookings.filter((b) => b.status !== "failed").map((b) => [b.itemId, b]));
  const move = (index: number, delta: number) => {
    const ids = it.items.map((i: any) => i.id);
    const target = index + delta;
    if (target < 0 || target >= ids.length) return;
    [ids[index], ids[target]] = [ids[target], ids[index]];
    void run(() => request("PUT", `${base}/order`, { itemIds: ids }, { ifMatch: it.tripVersion }));
  };
  return (
    <>
      <section className="card">
        <h2>Itinerary</h2>
        {it.items.length === 0 && <p className="muted">Nothing selected yet. Search options below and add the ones you like.</p>}
        <table>
          <tbody>
            {it.items.map((item: any, index: number) => (
              <tr key={item.id}>
                <td>{item.position}</td>
                <td>
                  <strong>{item.title}</strong> <span className="muted">({item.category})</span>
                  <div className="muted">{when(item.startsAt)} → {when(item.endsAt)} · {item.travelers} traveler(s)</div>
                  <div className="muted">Quote valid until {when(item.validUntil)} · price covers the whole option</div>
                </td>
                <td className="right">
                  {usd(item.price)} <div className="muted">estimate</div>
                  <BookingBadge status={active.get(item.id)?.status} />
                </td>
                {canEdit && (
                  <td className="right">
                    <button disabled={index === 0} onClick={() => move(index, -1)} aria-label={`Move ${item.title} up`}>↑</button>
                    <button disabled={index === it.items.length - 1} onClick={() => move(index, 1)} aria-label={`Move ${item.title} down`}>↓</button>
                    <button
                      disabled={active.has(item.id)}
                      title={active.has(item.id) ? "This item has a booking and cannot be removed." : ""}
                      onClick={() => run(() => request("DELETE", `${base}/items/${item.id}`, undefined, { ifMatch: it.tripVersion }))}
                    >Remove</button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        {it.issues.length > 0 && (
          <div className="banner warn">
            <strong>Things to check</strong>
            <ul>{it.issues.map((i: any, n: number) => <li key={n}><Badge tone={i.severity === "error" ? "bad" : "warn"}>{i.code}</Badge> {i.message}</li>)}</ul>
          </div>
        )}
        <details><summary className="muted">How checks work (simplifications)</summary><ul>{it.notes.map((n: string) => <li key={n} className="muted">{n}</li>)}</ul></details>
      </section>
      {canEdit ? <Search {...ctx} /> : <p className="muted">Viewers can look at the plan but cannot change it.</p>}
    </>
  );
}

function Search({ snap, tripId, run }: Ctx) {
  const [form, setForm] = useState({ category: "accommodation", origin: "", startsOn: snap.trip.startsOn, endsOn: snap.trip.endsOn, travelers: 2 });
  const [result, setResult] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function search(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null); setResult(null);
    try {
      const body: any = { category: form.category, startsOn: form.startsOn, endsOn: form.endsOn, travelers: Number(form.travelers) };
      if (form.category === "transport") body.origin = form.origin;
      setResult((await request("POST", `/api/trips/${tripId}/search`, body)).data);
    } catch (err) {
      setError(err instanceof ApiError && err.code.startsWith("PROVIDER") ? `Search failed: ${err.message} Nothing was found or booked — try again shortly.` : messageOf(err));
    } finally { setBusy(false); }
  }
  const inItinerary = new Set(snap.itinerary.items.map((i: any) => i.offerId));
  return (
    <section className="card">
      <h2>Search options</h2>
      <form onSubmit={search} className="row">
        <label>Type
          <select value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })}>
            <option value="accommodation">Accommodation</option><option value="transport">Transport</option><option value="activity">Activity</option>
          </select>
        </label>
        {form.category === "transport" && <label>From<input required value={form.origin} onChange={(e) => setForm({ ...form, origin: e.target.value })} /></label>}
        <label>From date<input type="date" value={form.startsOn} onChange={(e) => setForm({ ...form, startsOn: e.target.value })} /></label>
        <label>To date<input type="date" value={form.endsOn} onChange={(e) => setForm({ ...form, endsOn: e.target.value })} /></label>
        <label>Travelers<input type="number" min={1} max={20} value={form.travelers} onChange={(e) => setForm({ ...form, travelers: Number(e.target.value) })} /></label>
        <button className="primary" disabled={busy}>{busy ? "Searching…" : "Search"}</button>
      </form>
      {error && <div role="alert" className="banner bad">{error}</div>}
      {result && (
        <>
          {result.status === "partial" && <div className="banner warn">Partial results: {result.warnings.map((w: any) => `${w.providerId} (${w.code})`).join(", ")} did not answer. Offers below are still valid but the list may be incomplete.</div>}
          {result.status === "empty" && <div className="banner info">No options match this search.</div>}
          <p className="muted">Retrieved {when(result.retrievedAt)}. {result.notice}</p>
          <table><tbody>
            {result.offers.map((o: any) => (
              <tr key={o.id}>
                <td><strong>{o.title}</strong><div className="muted">{o.description}</div>
                  <div className="muted">{when(o.startsAt)} → {when(o.endsAt)} · {o.providerId}</div>
                  {o.restrictions.length > 0 && <div className="muted">Restrictions: {o.restrictions.join("; ")}</div>}
                  <div className="muted">Quote valid until {when(o.validUntil)}</div></td>
                <td className="right">{usd(o.price)}<div className="muted">whole option, {o.travelers} traveler(s)</div>
                  {!o.available && <Badge tone="bad">Unavailable</Badge>}</td>
                <td className="right">
                  <button disabled={!o.available || inItinerary.has(o.id)}
                    onClick={() => run(() => request("POST", `/api/trips/${tripId}/itinerary/items`, { offerId: o.id }, { ifMatch: snap.itinerary.tripVersion }))}>
                    {inItinerary.has(o.id) ? "Added" : "Add to plan"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody></table>
        </>
      )}
    </section>
  );
}

// -------------------------------------------------------------------------------------- Budget
export function Budget({ snap }: Ctx) {
  const b = snap.budget;
  return (
    <section className="card">
      <h2>Budget (USD)</h2>
      <div className={`banner ${b.status === "over" ? "bad" : "ok"}`}>
        Total {usd(b.total)} of {usd(b.budget)} — remaining {usd(b.remaining)} ({b.status === "over" ? "over budget" : "within budget"}, {b.usedPercent}% used)
      </div>
      <table>
        <thead><tr><th>Item</th><th>Kind</th><th className="right">Amount</th></tr></thead>
        <tbody>
          {b.lines.map((l: any) => (
            <tr key={l.itemId}>
              <td>{l.title}</td>
              <td><Badge tone={l.kind === "confirmed" ? "ok" : "info"}>{l.kind === "confirmed" ? "Confirmed price" : "Estimate"}</Badge> {l.bookingStatus && l.kind !== "confirmed" && <BookingBadge status={l.bookingStatus} />}</td>
              <td className="right">{usd(l.amount)}{l.quotedAmount && <div className="muted">quoted {usd(l.quotedAmount)}</div>}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr><td colSpan={2}>Confirmed</td><td className="right">{usd(b.confirmedTotal)}</td></tr>
          <tr><td colSpan={2}>Estimated</td><td className="right">{usd(b.estimatedTotal)}</td></tr>
          <tr><td colSpan={2}><strong>Total</strong></td><td className="right"><strong>{usd(b.total)}</strong></td></tr>
        </tfoot>
      </table>
      <details><summary className="muted">Pricing and rounding rules</summary><ul>{b.notes.map((n: string) => <li key={n} className="muted">{n}</li>)}</ul></details>
    </section>
  );
}

// ------------------------------------------------------------------------------------- Bookings
export function Bookings({ snap, tripId, reload, canEdit }: Ctx) {
  const [review, setReview] = useState<any | null>(null);
  const [selected, setSelected] = useState<Record<string, boolean>>({});
  const [accepted, setAccepted] = useState<Record<string, boolean>>({});
  const [results, setResults] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const base = `/api/trips/${tripId}`;

  async function loadReview() {
    setBusy(true); setError(null); setResults(null);
    try { setReview((await request("GET", `${base}/booking-review`)).data); setSelected({}); setAccepted({}); }
    catch (e) { setError(messageOf(e)); } finally { setBusy(false); }
  }
  async function checkout() {
    const items = review.items.filter((i: any) => selected[i.itemId] && i.current).map((i: any) => ({
      itemId: i.itemId, expectedOfferRevision: i.current.offerRevision, expectedPrice: i.current.price,
    }));
    if (!items.length) return;
    setBusy(true); setError(null);
    try { setResults((await request("POST", `${base}/checkout`, { items })).data); setReview(null); await reload(); }
    catch (e) { setError(messageOf(e)); } finally { setBusy(false); }
  }
  async function refresh(id: string) {
    setError(null);
    try { await request("POST", `${base}/bookings/${id}/refresh`); await reload(); } catch (e) { setError(messageOf(e)); }
  }
  const canBook = (i: any) => i.status === "ready" || (i.status === "price_changed" && accepted[i.itemId]);
  return (
    <>
      <section className="card">
        <h2>Bookings</h2>
        <p className="muted">Nothing is booked until you confirm below. Real payments, cancellations and refunds are out of scope in this demo.</p>
        {snap.bookings.length === 0 && <p className="muted">No bookings yet.</p>}
        <table><tbody>
          {snap.bookings.map((b) => (
            <tr key={b.id}>
              <td><strong>{b.itemTitle}</strong>
                <div className="muted">{BOOKING_LABEL[b.status]?.hint}</div>
                {b.status === "failed" && b.failure && <div className="muted">Reason: {b.failure.message}</div>}</td>
              <td className="right"><BookingBadge status={b.status} />{b.acceptedPrice && <div>{usd(b.acceptedPrice)} accepted</div>}</td>
              <td className="right">{canEdit && ["unknown", "pending", "submitting"].includes(b.status) && <button onClick={() => refresh(b.id)}>Refresh status</button>}</td>
            </tr>
          ))}
        </tbody></table>
        {canEdit && <button className="primary" onClick={loadReview} disabled={busy}>Review current prices to book…</button>}
      </section>
      {error && <div role="alert" className="banner bad">{error}</div>}
      {review && (
        <section className="card">
          <h2>Review before booking</h2>
          {review.items.length === 0 && <p className="muted">All items already have a booking, or the itinerary is empty.</p>}
          <table><tbody>
            {review.items.map((i: any) => (
              <tr key={i.itemId}>
                <td><input type="checkbox" aria-label={`Select ${i.title}`} disabled={!(i.status === "ready" || i.status === "price_changed")} checked={Boolean(selected[i.itemId])} onChange={(e) => setSelected({ ...selected, [i.itemId]: e.target.checked })} /></td>
                <td><strong>{i.title}</strong>
                  {i.status === "ready" && <div className="muted">Price and availability confirmed just now: {usd(i.current.price)}</div>}
                  {i.status === "price_changed" && (<div className="banner warn">The price changed from {usd(i.saved.price)} to <strong>{usd(i.current.price)}</strong> ({i.delta} USD).
                    <label><span><input type="checkbox" checked={Boolean(accepted[i.itemId])} onChange={(e) => setAccepted({ ...accepted, [i.itemId]: e.target.checked })} /> I accept the new price</span></label></div>)}
                  {i.status === "unavailable" && <Badge tone="bad">No longer available — it cannot be booked</Badge>}
                  {i.status === "not_found" && <Badge tone="bad">The provider no longer lists this option</Badge>}
                  {i.status === "check_failed" && <Badge tone="warn">Could not check right now ({i.reason}) — try again</Badge>}
                </td>
              </tr>
            ))}
          </tbody></table>
          <button className="primary" disabled={busy || !review.items.some((i: any) => selected[i.itemId] && canBook(i))} onClick={checkout}>Confirm and book selected</button>
        </section>
      )}
      {results && (
        <section className="card">
          <h2>Result</h2>
          {results.results.map((r: any) => {
            const title = snap.itinerary.items.find((x: any) => x.id === r.itemId)?.title ?? r.booking?.itemTitle ?? r.itemId;
            const tone = r.outcome === "confirmed" ? "ok" : r.outcome === "failed" || r.outcome === "unavailable" ? "bad" : "warn";
            return (
              <div key={r.itemId} className={`banner ${tone}`}>
                <strong>{title}</strong>: {r.outcome.replace("_", " ")}
                {r.currentTerms && <> — new price {usd(r.currentTerms.price)}; review again to confirm it.</>}
                <ul>{r.nextSteps.map((s: string) => <li key={s}>{s}</li>)}</ul>
              </div>
            );
          })}
        </section>
      )}
    </>
  );
}

// ------------------------------------------------------------------------------------ Documents
export function Documents({ snap, tripId, reload, canEdit }: Ctx) {
  const [error, setError] = useState<string | null>(null);
  const base = `/api/trips/${tripId}/documents`;
  const act = async (fn: () => Promise<unknown>) => { setError(null); try { await fn(); } catch (e) { setError(messageOf(e)); } await reload(); };
  return (
    <section className="card">
      <h2>Trip documents</h2>
      <p className="muted">A document is a snapshot: later edits do not change an existing document. You can keep working while it is prepared.</p>
      {canEdit && <button className="primary" onClick={() => act(() => request("POST", base))}>Generate document</button>}
      {error && <div role="alert" className="banner bad">{error}</div>}
      <table><tbody>
        {[...snap.documents].reverse().map((d) => (
          <tr key={d.id}>
            <td>Trip version {d.tripVersion}<div className="muted">as of {when(d.generatedAt)}</div></td>
            <td><Badge tone={DOC_LABEL[d.status].tone}>{DOC_LABEL[d.status].text}</Badge>
              {d.status === "failed" && <div className="muted">{d.errorMessage ?? "Generation failed."}</div>}</td>
            <td className="right">
              {d.status === "ready" && <button onClick={() => act(() => downloadFile(d.downloadUrl, `trip-v${d.tripVersion}.pdf`))}>Download PDF</button>}
              {d.status === "failed" && canEdit && <button onClick={() => act(() => request("POST", `${base}/${d.id}/retry`))}>Retry</button>}
            </td>
          </tr>
        ))}
      </tbody></table>
      {snap.documents.length === 0 && <p className="muted">No documents yet.</p>}
    </section>
  );
}

// ------------------------------------------------------------------------------------- Assistant
export function Assistant({ tripId }: Ctx) {
  const [log, setLog] = useState<{ q: string; a?: any; err?: string }[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  async function ask(e: React.FormEvent) {
    e.preventDefault();
    const q = text.trim();
    if (!q) return;
    setText(""); setBusy(true);
    const history = log.flatMap((t) => (t.a ? [{ role: "user", content: t.q }, { role: "assistant", content: t.a.answer }] : [])).slice(-10);
    try {
      const { data } = await request("POST", `/api/trips/${tripId}/assistant`, { message: q, history });
      setLog((l) => [...l, { q, a: data }]);
    } catch (err) { setLog((l) => [...l, { q, err: messageOf(err) }]); } finally { setBusy(false); }
  }
  return (
    <section className="card">
      <h2>Assistant</h2>
      <p className="muted">Read-only: it can look at this trip and search options, but it cannot change your plan or book anything. Check prices before booking.</p>
      {log.map((t, i) => (
        <div key={i}>
          <p><strong>You:</strong> {t.q}</p>
          {t.err && <div role="alert" className="banner bad">{t.err}</div>}
          {t.a && (<div className="banner info">
            <div className="answer"><Markdown remarkPlugins={[remarkGfm]} disallowedElements={["img", "script"]} unwrapDisallowed components={{ a: ({ children }) => <>{children}</> }}>{t.a.answer}</Markdown></div>
            <div className="muted">Looked at: {t.a.toolCalls.map((c: any) => `${c.name}${c.ok ? "" : " (failed)"}`).join(", ") || "nothing"}</div>
            {t.a.limitations.length > 0 && <div className="muted">Limits: {t.a.limitations.join(" · ")}</div>}
          </div>)}
        </div>
      ))}
      <form className="row" onSubmit={ask}>
        <input style={{ flex: 1 }} aria-label="Ask the assistant" maxLength={2000} placeholder="e.g. Find me a hotel that fits the remaining budget" value={text} onChange={(e) => setText(e.target.value)} />
        <button className="primary" disabled={busy}>{busy ? "Thinking…" : "Ask"}</button>
      </form>
    </section>
  );
}

// -------------------------------------------------------------------------------------- Members
export function Members({ snap, tripId, run }: Ctx) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState("editor");
  if (snap.trip.role !== "organizer" || !snap.members)
    return <section className="card"><h2>Sharing</h2><p className="muted">Only the organizer manages who can access this trip. Your role: {snap.trip.role}.</p></section>;
  const base = `/api/trips/${tripId}/members`;
  return (
    <section className="card">
      <h2>Sharing</h2>
      <table><tbody>
        {snap.members.map((m: any) => (
          <tr key={m.userId}>
            <td>{m.displayName}<div className="muted">{m.email}</div></td>
            <td>{m.role === "organizer" ? <Badge tone="info">organizer</Badge> : (
              <select aria-label={`Role of ${m.displayName}`} value={m.role} onChange={(e) => run(() => request("PATCH", `${base}/${m.userId}`, { role: e.target.value }))}>
                <option value="editor">editor</option><option value="viewer">viewer</option>
              </select>)}</td>
            <td className="right">{m.role !== "organizer" && <button onClick={() => run(() => request("DELETE", `${base}/${m.userId}`))}>Remove</button>}</td>
          </tr>
        ))}
      </tbody></table>
      <form className="row" onSubmit={(e) => { e.preventDefault(); void run(() => request("POST", base, { email, role })).then(() => setEmail("")); }}>
        <label>Add by email<input required type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <label>Role<select value={role} onChange={(e) => setRole(e.target.value)}><option value="editor">editor</option><option value="viewer">viewer</option></select></label>
        <button className="primary">Add</button>
      </form>
    </section>
  );
}
