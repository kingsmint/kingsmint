<!-- The dialog "Connect a bank", or renew a consent (banks.renew): pick the bank (country, search); the bank opens in
     the system browser and the dialog waits until the user confirms there; then the accounts the bank showed: those
     the ledger has get their days, a new one can be added (name and owner proposed); "Done" fetches the bank. -->
<script>
  import { banks, connect, shortName, syncBanks } from "./banks.svelte.js";
  import { t } from "./i18n.js";
  import { invoke, rpc } from "./util.js";

  const COUNTRIES = ["SK", "CZ", "AT", "DE", "HU", "PL"];
  let country = $state("SK");
  let list = $state(null);
  let filter = $state("");
  let error = $state("");
  let done = $state(null); // the finished consent: { file, account_info, valid_until }
  let bankName = $state("");
  let found = $state([]); // the bank's accounts: { iban, currency, name, known, add, account }
  let saving = $state(false);
  const shown = $derived((list || []).filter((b) => b.name.toLowerCase().includes(filter.trim().toLowerCase())));

  async function load() {
    list = null;
    error = "";
    try {
      list = await rpc("psd2_banks", { country });
    } catch (e) {
      error = String(e);
    }
  }

  // Assets:Me:Bank:<the bank's first word, in ASCII>:<Current|Savings>, not one the ledger has
  function propose(bank, info, taken) {
    const word = bank.split(/\s+/)[0].normalize("NFD").replace(/[̀-ͯ]/g, "").replace(/[^A-Za-z0-9]/g, "");
    const short = word.charAt(0).toUpperCase() + word.slice(1);
    const kind = /spor|sav/i.test(info.name ?? "") ? "Savings" : "Current";
    let name = `Assets:Me:Bank:${short || "Bank"}:${kind}`;
    for (let i = 2; taken.has(name); i++) name = `Assets:Me:Bank:${short || "Bank"}:${kind}${i}`;
    taken.add(name);
    return name;
  }

  async function choose(bank) {
    error = "";
    bankName = bank.name;
    try {
      const r = await connect(bank);
      if (!r) return;
      done = r;
      const byIban = Object.fromEntries(banks.accounts.filter((a) => a.iban).map((a) => [a.iban, a.account]));
      const taken = new Set(banks.accounts.map((a) => a.account));
      found = (r.account_info ?? []).map((a) => ({
        ...a,
        known: byIban[a.iban] ?? null,
        add: !byIban[a.iban],
        account: byIban[a.iban] ? null : propose(bank.name, a, taken),
      }));
    } catch (e) {
      error = e?.message === "timeout" ? t("bankNoAnswer") : String(e);
    }
  }

  async function finish() {
    saving = true;
    error = "";
    try {
      const add = found.filter((a) => a.add && a.account).map((a) => ({ account: a.account, iban: a.iban, currency: a.currency ?? "EUR" }));
      if (add.length) {
        const r = await rpc("psd2_add_accounts", { accounts: add });
        if (r.error) error = r.error;
      }
      const file = done.file;
      banks.connectOpen = false;
      syncBanks([file]);
    } catch (e) {
      error = String(e);
    } finally {
      saving = false;
    }
  }

  const setOwner = (a, who) => (a.account = a.account.replace(/^Assets:[^:]+:/, `Assets:${who}:`));

  // each time it opens: a fresh start; a renewal goes to its bank at once while the server still lists that bank id,
  // else (the server moved the bank to another provider) to the list, filtered by the bank's name
  $effect(() => {
    if (!banks.connectOpen) return;
    done = null;
    found = [];
    const renew = banks.renew;
    filter = renew ? renew.bank : "";
    load().then(() => {
      const same = renew?.bank_id && list?.find((b) => b.id === renew.bank_id);
      if (same) choose(same);
    });
  });

  function closed(e) {
    if (e.target !== e.currentTarget) return; // a select inside closes too
    banks.connectOpen = false;
    banks.waiting = null;
    banks.renew = null;
  }
</script>

{#if banks.connectOpen}
<wa-dialog
  label={done ? t("connectDone", { bank: bankName }) : banks.waiting ? t("connectTo", { bank: banks.waiting.bank }) : t("bankConnect")} open
  onwa-after-hide={closed}
  style="--width: 34rem"
>
  {#if done}
    <div class="wa-stack wa-gap-m">
      <p>{done.valid_until ? t("connectValid", { date: done.valid_until }) : ""} {found.length ? t("connectShowed", { n: found.length }) : ""}</p>
      {#each found as a (a.iban)}
        <div class="card wa-stack wa-gap-xs" class:new={!a.known}>
          <div class="wa-split">
            <strong>{a.name || t("bankAccount")} · {a.currency ?? ""}</strong>
            <span class="mono muted small">··{a.iban.slice(-4)}</span>
          </div>
          {#if a.known}
            <span class="ok small">{t("connectKnown", { account: shortName(a.known) })}</span>
          {:else}
            <wa-checkbox checked={a.add} onchange={(e) => (a.add = e.target.checked)}>{t("connectAdd")}</wa-checkbox>
            {#if a.add}
              <div class="wa-cluster wa-gap-s">
                <wa-input class="grow" size="small" label={t("connectName")} value={a.account}
                  oninput={(e) => (a.account = (e.target.value ?? "").trim())}></wa-input>
                <wa-select size="small" label={t("connectOwner")} value={a.account.split(":")[1]}
                  onchange={(e) => setOwner(a, e.target.value)}>
                  <wa-option value="Me">{t("ownerMe")}</wa-option>
                  <wa-option value="Co">{t("ownerCo")}</wa-option>
                </wa-select>
              </div>
            {/if}
          {/if}
        </div>
      {/each}
      <p class="muted small">{t("connectHistory")}</p>
    </div>
    <wa-button slot="footer" variant="brand" loading={saving} onclick={finish}>{t("connectFinish")}</wa-button>
  {:else if banks.waiting}
    <div class="wa-stack wa-gap-m wa-align-items-center center">
      <wa-spinner class="spin"></wa-spinner>
      <strong>{t("connectConfirm")}</strong>
      <span class="muted">{t("connectConfirmNote", { bank: banks.waiting.bank })}</span>
    </div>
    <wa-button slot="footer" appearance="plain" onclick={() => invoke("open_url", { url: banks.waiting.link })}
      >{t("bankOpenAgain")}</wa-button
    >
    <wa-button slot="footer" appearance="outlined" onclick={() => ((banks.waiting = null), (banks.connectOpen = false))}
      >{t("cancel")}</wa-button
    >
  {:else}
    <div class="wa-stack wa-gap-m">
      <p class="muted">{t("connectLead")}</p>
      <div class="wa-cluster wa-gap-s">
        <wa-select class="country" label={t("country")} value={country} onchange={(e) => ((country = e.target.value), load())}>
          {#each COUNTRIES as c (c)}<wa-option value={c}>{c}</wa-option>{/each}
        </wa-select>
        <wa-input class="grow" label={t("bankSearch")} value={filter} oninput={(e) => (filter = e.target.value ?? "")}></wa-input>
      </div>
      {#if !list && !error}
        <wa-spinner></wa-spinner>
      {:else if list}
        <div class="list">
          {#each shown as b (b.id)}
            <button class="bank" onclick={() => choose(b)}>
              <span>{b.name}</span>{#if b.bic}<span class="muted small">{b.bic}</span>{/if}
            </button>
          {/each}
        </div>
      {/if}
      <p class="muted small">{t("connectValidity")}</p>
    </div>
  {/if}
  {#if error}<p class="error">{error}</p>{/if}
</wa-dialog>
{/if}

<style>
  .country {
    width: 6rem;
  }
  .grow {
    flex: 1;
    min-width: 12rem;
  }
  .small {
    font-size: var(--wa-font-size-s);
  }
  .center {
    text-align: center;
    padding: var(--wa-space-l) 0;
  }
  .spin {
    font-size: 2rem;
  }
  .list {
    max-height: 18rem;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    border: 1px solid var(--wa-color-surface-border);
    border-radius: var(--wa-border-radius-m);
  }
  .bank {
    display: flex;
    justify-content: space-between;
    gap: var(--wa-space-m);
    padding: var(--wa-space-xs) var(--wa-space-s);
    border: none;
    border-bottom: 1px solid var(--wa-color-surface-border);
    background: none;
    font: inherit;
    color: inherit;
    text-align: left;
    cursor: pointer;
  }
  .bank:hover {
    background: var(--wa-color-neutral-fill-quiet);
  }
  .card {
    border: 1px solid var(--wa-color-surface-border);
    border-radius: var(--wa-border-radius-m);
    padding: var(--wa-space-s) var(--wa-space-m);
  }
  .card.new {
    border-color: var(--wa-color-brand-border-quiet);
    background: var(--wa-color-brand-fill-quiet);
  }
  .ok {
    color: var(--wa-color-success-on-quiet);
  }
</style>
