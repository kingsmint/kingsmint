// The accounts page's data and the banks (`kingsmint psd2`), shared by its parts: the page (Inbox.svelte), the
// account's side panel (AccountPanel), the update dialog (SyncDialog), the connect dialog (ConnectDialog) and the
// subscription note (OfferDialog). The bank's page opens in the system browser, never in the app: the page hands the
// bank's answer to the kingsmint server, and connect asks psd2_complete until the consent is there.

import { app } from "./app.svelte.js";
import { t } from "./i18n.js";
import { refreshInbox } from "./inbox.js";
import { invoke, rpc } from "./util.js";

const WAIT = 10 * 60_000; // as long as the server keeps the bank's answer
const POLL = 3000;
export const SOON = 14; // days before a consent ends that the page warns

export const banks = $state({
  status: null, // psd2_status: { available, server, fingerprint, consents, banks, default_server }
  account: null, // billing_status: { available, plan, features, error }
  paying: null, // a payment page is open: { session_id, until }
  accounts: [], // accounts_overview: [{ account, currency, balance, iban, closed }]
  error: "",
  syncing: [], // the consent files being fetched
  results: {}, // file -> the last fetch of it: { error, reason, written, wait, left, at }
  sync: null, // the last import by the app (banks or statements): { transactions, uncategorized, messages, error, pending }
  importing: false, // the app imports statements of inbox/
  panel: null, // the account the side panel shows
  syncOpen: false, // the update dialog shows
  connectOpen: false, // the connect dialog shows
  renew: null, // the consent the connect dialog renews: { file, bank, bank_id }
  offer: false, // the subscription note shows
  waiting: null, // { bank, consent_id, link, until }
  viewer: null, // the statement viewer: { account, list (statements, oldest first), index }
  kept: null, // the ledger whose last update (sync, results) was restored
});

// A feature of the ledger's plan ("sync", "ai", "psd2"); unknown features (an older server or kingsmint, no answer)
// hide nothing.
export const has = (f) => !banks.account?.available || !banks.account.features || banks.account.features.includes(f);
// The ledger's kingsmint has `psd2`, the ledger a kingsmint server, and its plan the banks.
export const subscribed = () => !!(banks.status?.available && banks.status.server && has("psd2"));
export const consents = () => (banks.status?.available ? banks.status.consents : []);

// The last update from the banks (the page's list, each consent's result) outlives a restart of the app, for the day.
const keptKey = () => `km-bank-sync:${app.current}`;
function keep() {
  try {
    localStorage.setItem(
      keptKey(),
      JSON.stringify({ day: new Date().toDateString(), sync: banks.sync, results: banks.results }),
    );
  } catch {}
}
function restore() {
  banks.kept = app.current;
  let k = null;
  try {
    k = JSON.parse(localStorage.getItem(keptKey()) ?? "null");
  } catch {}
  const today = k?.day === new Date().toDateString();
  banks.sync = today ? k.sync : null;
  banks.results = today ? k.results : {};
}

export async function loadBanks() {
  if (banks.kept !== app.current) restore();
  try {
    const [status, accounts, account] = await Promise.all([
      rpc("psd2_status"),
      rpc("accounts_overview").catch(() => []),
      rpc("billing_status").catch(() => null),
    ]);
    banks.status = status;
    banks.account = account;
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

// Fetches the given consents (all that can by default) and imports their days at once. `user`: the user asked;
// the app's own update (autoSync) is not the user, which the bank counts in its daily limit.
export async function syncBanks(files = null, user = true) {
  const only =
    files ??
    consents()
      .filter(canFetch)
      .map((c) => c.file);
  if (!only.length) return;
  banks.syncing = [...banks.syncing, ...only];
  banks.error = "";
  try {
    const r = await rpc("psd2_sync", { only, user });
    for (const c of r.consents) banks.results[c.file] = { ...c, at: Date.now() };
    banks.sync = { ...r.imported, pending: r.recent.filter((x) => x.status === "pending" && !x.expected) };
    keep();
    refreshInbox();
  } catch (e) {
    banks.error = String(e);
  } finally {
    banks.syncing = banks.syncing.filter((f) => !only.includes(f));
    loadBanks();
  }
}

const AUTO = 6 * 3600_000; // the app updates from the banks by itself when the last update is this old

// The app's own update: once the page loads, when the ledger has connected banks and the last update of this ledger
// on this computer is older than AUTO (the first open of the day, mostly). Kept in localStorage per ledger.
export function autoSync(ledger) {
  if (!subscribed() || !consents().length || banks.syncing.length) return;
  const key = `km-auto-sync:${ledger}`;
  let last = 0;
  try {
    last = Number(localStorage.getItem(key) || 0);
  } catch {}
  if (Date.now() - last < AUTO) return;
  try {
    localStorage.setItem(key, String(Date.now()));
  } catch {}
  syncBanks(null, false);
}

// Imports statements of inbox/ whose account kingsmint knows (the app, no agent): `names`, their file names.
export async function importStatements(names) {
  if (!names.length || banks.importing) return;
  banks.importing = true;
  banks.error = "";
  try {
    banks.sync = { ...(await rpc("import_statements", { names })), pending: [] };
    keep();
    refreshInbox();
  } catch (e) {
    banks.error = String(e);
  } finally {
    banks.importing = false;
    loadBanks();
  }
}

export async function setServer(url) {
  banks.status = await rpc("psd2_device", { server: url });
}

// The connect dialog; with `renew`, at that consent's renewal. Without a subscription: the note that it is planned.
export function openConnect(renew = null) {
  if (!subscribed()) {
    banks.offer = "banks"; // the dialog says first that the banks are coming
    return;
  }
  banks.renew = renew;
  banks.connectOpen = true;
}

// Opens Stripe's payment page for `price` and waits until the payment is there: true once this device is in the
// subscription's ledger, false when cancelled.
export async function subscribe(price) {
  const r = await rpc("billing_checkout", { price });
  const p = { session_id: r.session_id, until: Date.now() + WAIT };
  banks.paying = p;
  // banks is $state: banks.paying is a proxy of p, never p itself, so the session id says it is still this payment
  const mine = () => banks.paying?.session_id === p.session_id;
  await invoke("open_url", { url: r.url });
  try {
    while (mine()) {
      if ((await rpc("billing_activate", { session_id: p.session_id })).status !== "pending") {
        await loadBanks();
        return true;
      }
      if (Date.now() > p.until) throw new Error(t("billingTimeout"));
      await new Promise((ok) => setTimeout(ok, POLL));
    }
    return false;
  } finally {
    if (mine()) banks.paying = null;
  }
}

// The activation code of a purchase on the web (its checkout's session id).
export async function activate(code) {
  if ((await rpc("billing_activate", { session_id: code })).status === "pending") throw new Error(t("billingPending"));
  await loadBanks();
  return true;
}

export async function openPortal() {
  await invoke("open_url", { url: (await rpc("billing_portal")).url });
}

// Starts the consent, opens the bank in the browser, and waits for it: the finished consent (with the accounts the
// bank showed), or null when cancelled.
export async function connect(bank) {
  const renew = banks.renew;
  const r = await rpc("psd2_connect", { bank_id: bank.id });
  const w = { bank: bank.name, consent_id: r.consent_id, link: r.link, until: Date.now() + WAIT };
  banks.waiting = w;
  // banks is $state: banks.waiting is a proxy of w, never w itself, so the consent id says it is still this one
  const mine = () => banks.waiting?.consent_id === w.consent_id;
  await invoke("open_url", { url: r.link });
  try {
    while (mine()) {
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
    if (mine()) banks.waiting = null;
  }
}

// An account's short name: "Tatra · Bežný" from Assets:Me:Bank:Tatra:Current, the kind in the app's language.
export const shortName = (account) => {
  const [where, kind] = account.split(":").slice(-2);
  const word = t(`kind${kind}`);
  return `${where} · ${word.startsWith("kind") ? kind : word}`;
};
export const owner = (account) => account.split(":")[1];
