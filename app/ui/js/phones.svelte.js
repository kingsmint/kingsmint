// The phones' changes (`kingsmint sync`): sync_apply writes the changes the phones sent and uploads a new snapshot when
// the files changed; when a ledger opens and every minute while the app runs. Quiet unless something came.
import { app } from "./app.svelte.js";
import { rpc } from "./util.js";

const EVERY = 60_000;

export const phones = $state({ last: null }); // the last sync_apply that brought news: { applied, errors }

export async function syncPhones() {
  if (!app.current) return;
  try {
    const r = await rpc("sync_apply");
    // an op that waits, or one for another computer, comes every minute: news only once, so it hides no refusal
    const news = (r.errors ?? []).filter((e) => !e.waiting && !e.foreign);
    if (r.applied || news.length) phones.last = { applied: r.applied, errors: news };
    if (r.applied) document.dispatchEvent(new Event("km-ledger")); // the views show the phones' changes
  } catch (e) {
    console.warn("sync_apply", e); // offline, or the ledger's kingsmint has no sync: the next minute tries again
  }
}

export function initPhones() {
  let busy = false;
  const run = async () => {
    if (busy) return;
    busy = true;
    await syncPhones();
    busy = false;
  };
  // a ledger opened; our own reload after a change dispatches it too, and that second run finds nothing new
  document.addEventListener("km-ledger", run);
  setInterval(run, EVERY);
}
