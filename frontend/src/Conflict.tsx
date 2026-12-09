import type { ApiError } from "./api";
import { when } from "./format";

const ACTION: Record<string, string> = {
  "itinerary.item_added": "added an item",
  "itinerary.item_removed": "removed an item",
  "itinerary.reordered": "reordered the itinerary",
  "trip.updated": "updated the trip details",
};

/** Explains a rejected edit: nothing was saved, who changed what, and how to continue. */
export function Conflict({ error, onDismiss }: { error: ApiError; onDismiss: () => void }) {
  const d = error.details ?? {};
  const changes: any[] = d.changesSince ?? [];
  return (
    <div className="banner warn" role="alert">
      <strong>Your change was not saved.</strong> Someone edited this trip after you loaded it (your version {d.yourVersion}, now {d.currentVersion}).
      The page already shows the latest data — review it and repeat your change if it still applies.
      <ul>
        {changes.map((c) => (
          <li key={c.version}>
            {c.actor?.displayName ?? "Someone"} {ACTION[c.action] ?? c.action}
            {c.summary?.title ? ` (${c.summary.title})` : ""} · {when(c.at)}
          </li>
        ))}
        {d.truncated && <li>…and more changes.</li>}
      </ul>
      <button onClick={onDismiss}>Got it</button>
    </div>
  );
}
