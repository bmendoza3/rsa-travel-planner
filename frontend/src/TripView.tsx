import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, get, getToken, isConflict, messageOf } from "./api";
import { connectTripEvents } from "./sse";
import { Assistant, Bookings, Budget, Documents, Members, Plan } from "./tabs";
import { Conflict } from "./Conflict";

export interface Snapshot {
  trip: any;
  itinerary: any;
  budget: any;
  bookings: any[];
  documents: any[];
  members: any[] | null;
}

const TABS = ["Plan", "Budget", "Bookings", "Documents", "Assistant", "Sharing"] as const;
type Tab = (typeof TABS)[number];

export default function TripView({ tripId, onSessionExpired }: { tripId: string; onSessionExpired: () => void }) {
  const [snap, setSnap] = useState<Snapshot | null>(null);
  const [tab, setTab] = useState<Tab>("Plan");
  const [error, setError] = useState<string | null>(null);
  const [live, setLive] = useState(false);
  const [conflict, setConflict] = useState<ApiError | null>(null);
  const timer = useRef<number | undefined>(undefined);

  const reload = useCallback(async () => {
    try {
      const base = `/api/trips/${tripId}`;
      const [trip, itinerary, budget, bookings, documents] = await Promise.all([
        get(base), get(`${base}/itinerary`), get(`${base}/budget`), get(`${base}/bookings`), get(`${base}/documents`),
      ]);
      const members = trip.data.role === "organizer" ? (await get(`${base}/members`)).data : null;
      setSnap({
        trip: trip.data, itinerary: itinerary.data, budget: budget.data,
        bookings: bookings.data.bookings, documents: documents.data.documents, members,
      });
      setError(null);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) return onSessionExpired();
      setError(messageOf(e));
    }
  }, [tripId, onSessionExpired]);

  // Debounced: a burst of events causes one reload; the snapshot is the source of truth.
  const scheduleReload = useCallback(() => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => void reload(), 150);
  }, [reload]);

  useEffect(() => {
    void reload();
    const token = getToken();
    if (!token) return;
    const conn = connectTripEvents(tripId, token, { onSignal: scheduleReload, onState: setLive });
    return () => { conn.close(); window.clearTimeout(timer.current); };
  }, [tripId, reload, scheduleReload]);

  /** Runs a mutation; a version conflict is explained to the user instead of being retried silently. */
  const run = useCallback(async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
      setConflict(null);
    } catch (e) {
      if (isConflict(e)) setConflict(e as ApiError);
      else setError(messageOf(e));
    }
    await reload();
  }, [reload]);

  if (!snap) return <main>{error ? <div role="alert" className="banner bad">{error}</div> : <p>Loading…</p>}</main>;
  const canEdit = snap.trip.role !== "viewer";
  const ctx = { snap, tripId, run, reload, canEdit };
  return (
    <main>
      <div className="row spread">
        <div>
          <h1>{snap.trip.name}</h1>
          <div className="muted">
            {snap.trip.destinations.join(", ")} · {snap.trip.startsOn} → {snap.trip.endsOn} · you are <strong>{snap.trip.role}</strong> · version {snap.trip.version}
          </div>
        </div>
        <span className={`live ${live ? "on" : "off"}`} title="Live updates use server-sent events; the page reloads its data whenever it reconnects.">
          {live ? "● live" : "○ reconnecting…"}
        </span>
      </div>
      {error && <div role="alert" className="banner bad">{error}</div>}
      {conflict && <Conflict error={conflict} onDismiss={() => setConflict(null)} />}
      <div className="tabs" role="tablist">
        {TABS.map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} className={tab === t ? "active" : ""} onClick={() => setTab(t)}>{t}</button>
        ))}
      </div>
      {tab === "Plan" && <Plan {...ctx} />}
      {tab === "Budget" && <Budget {...ctx} />}
      {tab === "Bookings" && <Bookings {...ctx} />}
      {tab === "Documents" && <Documents {...ctx} />}
      {tab === "Assistant" && <Assistant {...ctx} />}
      {tab === "Sharing" && <Members {...ctx} />}
    </main>
  );
}
