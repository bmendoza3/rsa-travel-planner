import { useCallback, useEffect, useState } from "react";
import { ApiError, get, getToken, messageOf, request, setToken } from "./api";
import TripView from "./TripView";

interface TripSummary { id: string; name: string; destinations: string[]; startsOn: string; endsOn: string; role: string }

const DEMO_USERS = [
  ["ana@example.com", "Ana (organizer)"],
  ["beto@example.com", "Beto"],
  ["carla@example.com", "Carla"],
  ["dan@example.com", "Dan"],
];

function Login({ onDone }: { onDone: () => void }) {
  const [email, setEmail] = useState(DEMO_USERS[0][0]);
  const [password, setPassword] = useState("demo-password");
  const [error, setError] = useState<string | null>(null);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const { data } = await request("POST", "/api/auth/login", { email, password });
      setToken(data.accessToken);
      onDone();
    } catch (err) {
      setError(messageOf(err));
    }
  }
  return (
    <main>
      <form className="card" onSubmit={submit} aria-label="Sign in">
        <h1>Travel planner</h1>
        <p className="muted">Demo identities (seeded test users, not a production identity system).</p>
        <label>
          User
          <select value={email} onChange={(e) => setEmail(e.target.value)}>
            {DEMO_USERS.map(([value, name]) => <option key={value} value={value}>{name}</option>)}
          </select>
        </label>
        <label>
          Password
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
        </label>
        <div><button className="primary" type="submit">Sign in</button></div>
        {error && <div role="alert" className="banner bad">{error}</div>}
      </form>
    </main>
  );
}

function TripsPage({ onOpen }: { onOpen: (id: string) => void }) {
  const [trips, setTrips] = useState<TripSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({ name: "", destination: "Lisbon", startsOn: "2031-02-10", endsOn: "2031-02-12", budget: "1500.00" });
  const load = useCallback(async () => {
    try {
      const { data } = await get("/api/trips");
      setTrips(Array.isArray(data) ? data : data.trips);
    } catch (e) {
      setError(messageOf(e));
    }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function create(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      const { data } = await request("POST", "/api/trips", {
        name: form.name, destinations: [form.destination], startsOn: form.startsOn, endsOn: form.endsOn, budget: form.budget,
      });
      onOpen(data.id);
    } catch (err) {
      setError(err instanceof ApiError && err.errors?.length ? err.errors.map((x) => `${x.field}: ${x.message}`).join("; ") : messageOf(err));
    }
  }
  return (
    <main>
      <h1>Your trips</h1>
      {error && <div role="alert" className="banner bad">{error}</div>}
      {trips === null && !error && <p>Loading…</p>}
      {trips?.length === 0 && <p className="muted">No trips yet. Create one below.</p>}
      {trips?.map((t) => (
        <div className="card row spread" key={t.id}>
          <div>
            <strong>{t.name}</strong> <span className="badge info">{t.role}</span>
            <div className="muted">{t.destinations.join(", ")} · {t.startsOn} → {t.endsOn}</div>
          </div>
          <button onClick={() => onOpen(t.id)}>Open</button>
        </div>
      ))}
      <form className="card" onSubmit={create}>
        <h2>New trip</h2>
        <label>Name<input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
        <label>Destination<input required value={form.destination} onChange={(e) => setForm({ ...form, destination: e.target.value })} /></label>
        <label>Starts<input type="date" required value={form.startsOn} onChange={(e) => setForm({ ...form, startsOn: e.target.value })} /></label>
        <label>Ends<input type="date" required value={form.endsOn} onChange={(e) => setForm({ ...form, endsOn: e.target.value })} /></label>
        <label>Budget (USD)<input required pattern="[0-9]+\.[0-9]{2}" title="e.g. 1500.00" value={form.budget} onChange={(e) => setForm({ ...form, budget: e.target.value })} /></label>
        <div><button className="primary" type="submit">Create trip</button></div>
      </form>
    </main>
  );
}

export default function App() {
  const [authed, setAuthed] = useState(Boolean(getToken()));
  const [tripId, setTripId] = useState<string | null>(null);
  if (!authed) return <Login onDone={() => setAuthed(true)} />;
  return (
    <>
      <header className="top">
        <strong onClick={() => setTripId(null)} style={{ cursor: "pointer" }}>Travel planner</strong>
        <span>
          {tripId && <button onClick={() => setTripId(null)}>All trips</button>}
          <button onClick={() => { setToken(null); setAuthed(false); setTripId(null); }}>Sign out</button>
        </span>
      </header>
      {tripId ? <TripView tripId={tripId} onSessionExpired={() => { setToken(null); setAuthed(false); }} /> : <TripsPage onOpen={setTripId} />}
    </>
  );
}
