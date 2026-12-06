// The accounts page's data and the banks (`kingsmint psd2`), shared by its parts: the page (Inbox.svelte), the
// account's side panel (AccountPanel), the update dialog (SyncDialog), the connect dialog (ConnectDialog) and the
// subscription note (OfferDialog). The bank's page opens in the system browser, never in the app: the page hands the
// bank's answer to the kingsmint server, and connect asks psd2_complete until the consent is there.

import { refreshInbox } from "./inbox.js";
import { invoke, rpc } from "./util.js";

const WAIT = 10 * 60_000; // as long as the server keeps the bank's answer
const POLL = 3000;
export const SOON = 14; // days before a consent ends that the page warns

export const banks = $state({
  status: null, // psd2_status: { available, server, fingerprint, consents, banks, default_server }
  accounts: [], // accounts_overview: [{ account, currency, balance, iban, closed }]
  error: "",
  syncing: [], // the consent files being fetched
  results: {}, // file -> the last fetch of it: { error, reason, written, wait, left, at }
  sync: null, // the last psd2_sync's import: { transactions, uncategorized, messages, error, pending }
  panel: null, // the account the side panel shows
  syncOpen: false, // the update dialog shows
  connectOpen: false, // the connect dialog shows
  renew: null, // the consent the connect dialog renews: { file, bank, bank_id }
  offer: false, // the subscription note shows
  waiting: null, // { bank, consent_id, link, until }
});

// The ledger's kingsmint has `psd2`, and the ledger a kingsmint server: the subscription's features are on.
export const subscribed = () => !!(banks.status?.available && banks.status.server);
export const consents = () => (banks.status?.available ? banks.status.consents : []);

export async function loadBanks() {
  try {
    const [status, accounts] = await Promise.all([rpc("psd2_status"), rpc("accounts_overview").catch(() => [])]);
    banks.status = status;
    banks.accounts = accounts;
    banks.error = "";
  } catch (e) {
    banks.error = String(e);
  }
}

// Days until a consent ends (negative: ended), or null when its end is not known.
export function daysLeft(c) {
  if (!c.valid_until) return null;
  return Math.round((Date.parse(c.valid_until) - Date.now()) / 86_400_000);
}

// Minutes until a consent can be fetched again (the server's pause), 0 when it can now.
export const pausedFor = (c) =>
  c.next_fetch ? Math.max(0, Math.ceil((Date.parse(c.next_fetch) - Date.now()) / 60_000)) : 0;
export const canFetch = (c) => !banks.syncing.includes(c.file) && pausedFor(c) === 0 && c.left !== 0;

// Fetches the given consents (all that can by default) as the user, and imports their days at once.
export async function syncBanks(files = null) {
  const only = files ?? consents().filter(canFetch).map((c) => c.file);
  if (!only.length) return;
  banks.syncing = [...banks.syncing, ...only];
  banks.error = "";
  try {
    const r = await rpc("psd2_sync", { only, user: true });
    for (const c of r.consents) banks.results[c.file] = { ...c, at: Date.now() };
    banks.sync = { ...r.imported, pending: r.recent.filter((x) => x.status === "pending" && !x.expected) };
    refreshInbox();
  } catch (e) {
    banks.error = String(e);
  } finally {
    banks.syncing = banks.syncing.filter((f) => !only.includes(f));
    loadBanks();
  }
}

export async function setServer(url) {
  banks.status = await rpc("psd2_device", { server: url });
}

// The connect dialog; with `renew`, at that consent's renewal. Without a subscription: the note that it is planned.
export function openConnect(renew = null) {
  if (!subscribed()) {
    banks.offer = true;
    return;
  }
  banks.renew = renew;
  banks.connectOpen = true;
}

// Starts the consent, opens the bank in the browser, and waits for it: the finished consent (with the accounts the
// bank showed), or null when cancelled.
export async function connect(bank) {
  const renew = banks.renew;
  const r = await rpc("psd2_connect", { bank_id: bank.id });
  const w = { bank: bank.name, consent_id: r.consent_id, link: r.link, until: Date.now() + WAIT };
  banks.waiting = w;
  await invoke("open_url", { url: r.link });
  try {
    while (banks.waiting === w) {
      const done = await rpc("psd2_complete", {
        consent_id: w.consent_id,
        bank: bank.name,
        bank_id: bank.id,
        replaces: renew?.file ?? null,
      });
      if (done.status !== "pending") {
        await loadBanks();
        return done;
      }
      if (Date.now() > w.until) throw new Error("timeout");
      await new Promise((ok) => setTimeout(ok, POLL));
    }
    return null;
  } finally {
    if (banks.waiting === w) banks.waiting = null;
  }
}

// An account's short name: "Tatra · Current" from Assets:Me:Bank:Tatra:Current.
export const shortName = (account) => account.split(":").slice(-2).join(" · ");
export const owner = (account) => account.split(":")[1];
