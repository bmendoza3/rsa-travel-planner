export const usd = (m?: { amount: string } | null): string => (m ? `$${m.amount}` : "—");

export const when = (iso?: string | null): string => (iso ? iso.replace("T", " ").slice(0, 16) + " UTC" : "—");

export const BOOKING_LABEL: Record<string, { text: string; tone: string; hint: string }> = {
  confirmed: { text: "Confirmed", tone: "ok", hint: "The provider confirmed this booking." },
  pending: { text: "Pending", tone: "warn", hint: "The provider accepted it but has not finished. Refresh to check." },
  failed: { text: "Failed", tone: "bad", hint: "Not booked. Nothing was charged for this item." },
  unknown: {
    text: "Unresolved",
    tone: "warn",
    hint: "We could not confirm the outcome. Do not book it again; refresh to reconcile with the provider.",
  },
  submitting: { text: "Sending…", tone: "warn", hint: "The request is being sent." },
};

export const DOC_LABEL: Record<string, { text: string; tone: string }> = {
  queued: { text: "Waiting", tone: "warn" },
  generating: { text: "In progress", tone: "warn" },
  ready: { text: "Complete", tone: "ok" },
  failed: { text: "Failed", tone: "bad" },
};
