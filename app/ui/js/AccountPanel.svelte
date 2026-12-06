<!-- An account's side panel, from the accounts page: its balance; the bank that brings its days (one line: until when,
     renew); its statements as a grid of months (a year a row: a statement's month, the bank's days where no statement
     has them, a missing month), where a statement opens in the statement viewer and a missing month adds one; editing
     the account (owner, name) behind a confirmation, as `kingsmint rename` changes it everywhere. Without a
     subscription, for a bank kingsmint can connect, one quiet note that its days could come by themselves. -->
<script>
  import { app } from "./app.svelte.js";
  import { banks, consents, daysLeft, loadBanks, openConnect, shortName, SOON, subscribed } from "./banks.svelte.js";
  import { t } from "./i18n.js";
  import { refreshInbox } from "./inbox.js";
  import { rpc } from "./util.js";

  let { rows = [], money, onadd } = $props();
  const r = $derived(rows.find((x) => x.account === banks.panel));
  const consent = $derived(r?.bank ? consents().find((c) => c.bank === r.bank) : null);
  let docs = $state(null); // { statements, bank_days, bank_months }
  let allYears = $state(false);
  let editing = $state(false);
  let name = $state("");
  let confirm = $state(null); // the new name waiting for the user's yes
  let renaming = $state(false);
  let error = $state("");
  let hideOffer = $state(false);
  try {
    hideOffer = localStorage.getItem("km-bank-offer") === "hidden";
  } catch {}
  const offer = $derived(!!r && !!banks.status?.available && !subscribed() && !!r.iban && !r.bank && !hideOffer);
  const locale = $derived(app.lang === "sk" ? "sk-SK" : "en-GB");
  const months = $derived(
    Array.from({ length: 12 }, (_, i) => new Date(2000, i, 1).toLocaleDateString(locale, { month: "narrow" })),
  );

  const ym = (d) => d.slice(0, 7);
  function* monthsBetween(a, b) {
    let [y, m] = a.split("-").map(Number);
    const [y2, m2] = b.split("-").map(Number);
    while (y < y2 || (y === y2 && m <= m2)) {
      yield `${y}-${String(m).padStart(2, "0")}`;
      [y, m] = m === 12 ? [y + 1, 1] : [y, m + 1];
    }
  }

  // month -> { kind: "pdf"|"csv"|"bank"|"missing", s }: a statement of about a month is its last month (a statement
  // from 31. 5. to 30. 6. is June); a longer one, a history export, fills every month it covers
  const grid = $derived.by(() => {
    const cells = {};
    for (const s of [...(docs?.statements ?? [])].reverse()) {
      const long = Date.parse(s.end) - Date.parse(s.start) > 40 * 86_400_000;
      for (const m of long ? monthsBetween(ym(s.start), ym(s.end)) : [ym(s.end)])
        if (!cells[m] || cells[m].kind === "csv") cells[m] = { kind: s.kind === "csv" ? "csv" : "pdf", s };
    }
    for (const m of docs?.bank_months ?? []) cells[m] ??= { kind: "bank" };
    for (const range of r?.missing ?? []) {
      const [a, b] = range.split(" – ");
      for (const m of monthsBetween(ym(a), ym(b))) cells[m] ??= { kind: "missing" };
    }
    return cells;
  });
  const years = $derived.by(() => {
    const keys = Object.keys(grid);
    if (!keys.length) return [];
    const first = Number(keys.sort()[0].slice(0, 4));
    const now = new Date().getFullYear();
    return Array.from({ length: now - first + 1 }, (_, i) => now - i);
  });
  const today = ym(new Date().toISOString());
  const cell = (y, i) => {
    const m = `${y}-${String(i + 1).padStart(2, "0")}`;
    return { m, future: m > today, ...(grid[m] ?? { kind: "none" }) };
  };
  const monthName = (m) => new Date(`${m}-01T00:00`).toLocaleDateString(locale, { month: "long", year: "numeric" });
  const title = (c) =>
    c.kind === "pdf" || c.kind === "csv"
      ? `${monthName(c.m)} · ${c.s.name}`
      : c.kind === "bank"
        ? `${monthName(c.m)} · ${t("fromBank")}`
        : c.kind === "missing"
          ? `${monthName(c.m)} · ${t("missingShort", { period: "" }).trim()}`
          : monthName(c.m);

  function open(c) {
    if (c.kind === "pdf" || c.kind === "csv") {
      const list = [...docs.statements].sort((a, b) => a.end.localeCompare(b.end));
      banks.viewer = { account: r.account, list, index: list.indexOf(c.s) };
      banks.panel = null;
    } else if (c.kind === "bank") {
      // the bank's days have no file to show: the account's transactions of that month, in the overview's detail of
      // the account (as an agent's link to an account opens it, fava.js openLink)
      const account = r.account;
      banks.panel = null;
      const path = `/ledger/account/${account}/?time=${c.m}`;
      document.dispatchEvent(new CustomEvent("km-account", { detail: { account, time: c.m, path } }));
    } else if (c.kind === "missing") onadd();
  }

  $effect(() => {
    const account = banks.panel;
    docs = null;
    error = "";
    allYears = false;
    editing = false;
    confirm = null;
    name = account ?? "";
    if (account)
      rpc("account_documents", { account })
        .then((d) => banks.panel === account && (docs = d))
        .catch((e) => (error = String(e)));
  });

  function hide() {
    hideOffer = true;
    try {
      localStorage.setItem("km-bank-offer", "hidden");
    } catch {}
  }

  async function rename() {
    const to = confirm;
    confirm = null;
    renaming = true;
    error = "";
    try {
      const res = await rpc("account_rename", { old: r.account, new: to });
      if (res.error) error = res.error;
      else {
        banks.panel = to;
        editing = false;
      }
      await loadBanks();
      refreshInbox();
    } catch (e) {
      error = String(e);
    } finally {
      renaming = false;
    }
  }

  const ownerOf = (account) => account.split(":")[1];
  const withOwner = (account, who) => account.replace(/^Assets:[^:]+:/, `Assets:${who}:`);

  function closed(e) {
    if (e.target === e.currentTarget) banks.panel = null;
  }
</script>

{#if !!banks.panel}
  <wa-drawer label={r ? shortName(r.account) : ""} placement="end" open onwa-after-hide={closed} style="--size: 28rem">
    {#if r}
      <div class="wa-stack wa-gap-l">
        <div class="wa-stack wa-gap-2xs">
          <span class="balance">{r.holdings ? t("holdings", { n: r.holdings }) : money(r)}</span>
          {#if r.bank}
            {@const left = consent ? daysLeft(consent) : null}
            <span class="wa-cluster wa-gap-xs small">
              <wa-icon name="landmark" class="bank"></wa-icon>
              <span>{r.bank}</span>
              {#if consent?.valid_until}
                <span class={left !== null && left <= SOON ? "warn" : "muted"}>· {t("bankValid", { date: consent.valid_until })}</span>
              {/if}
              {#if consent}<button class="link" onclick={() => openConnect(consent)}>{t("bankRenew")}</button>{/if}
            </span>
          {/if}
        </div>

        <section class="wa-stack wa-gap-xs">
          <div class="wa-split">
            <strong>{t("statementsHead")}</strong>
            <wa-button size="small" appearance="outlined" onclick={onadd}>
              <wa-icon slot="start" name="plus"></wa-icon>{t("addStatement")}
            </wa-button>
          </div>
          {#if docs && !years.length}
            {#if docs.with}
              <span class="small"
                >{t("statementsWith")} <button class="link" onclick={() => (banks.panel = docs.with)}>{shortName(docs.with)}</button></span
              >
            {:else}
              <span class="muted small">{t("noStatements")}</span>
            {/if}
          {:else if docs}
            <div class="grid" role="grid">
              <span></span>
              {#each months as m, i (i)}<span class="head">{m}</span>{/each}
              {#each allYears ? years : years.slice(0, 3) as y (y)}
                <span class="year">{y}</span>
                {#each Array(12) as _, i (i)}
                  {@const c = cell(y, i)}
                  {#if c.future}
                    <span></span>
                  {:else}
                    <button
                      class="cell {c.kind}"
                      title={title(c)}
                      aria-label={title(c)}
                      disabled={c.kind === "none"}
                      onclick={() => open(c)}
                    ></button>
                  {/if}
                {/each}
              {/each}
            </div>
            {#if years.length > 3 && !allYears}
              <button class="link small" onclick={() => (allYears = true)}>{t("olderYears", { n: years.length - 3 })}</button>
            {/if}
            <div class="legend small muted">
              {#if docs.statements.some((s) => s.kind !== "csv")}<span><i class="cell pdf"></i>{t("legendStatement")}</span>{/if}
              {#if docs.statements.some((s) => s.kind === "csv")}<span><i class="cell csv"></i>{t("legendExport")}</span>{/if}
              {#if docs.bank_months.length}<span><i class="cell bank"></i>{t("fromBank")}</span>{/if}
              {#if r.missing.length}<span><i class="cell missing"></i>{t("legendMissing")}</span>{/if}
            </div>
            {#if r.bank}<span class="muted small">{t("statementReplaces")}</span>{/if}
          {:else}
            <wa-spinner></wa-spinner>
          {/if}
        </section>

        {#if offer}
          <section class="offer wa-stack wa-gap-2xs">
            <div class="wa-split">
              <strong>{t("offerHead")}</strong>
              <wa-button size="small" appearance="plain" onclick={hide}><wa-icon name="x" label={t("hide")}></wa-icon></wa-button>
            </div>
            <span>{t("offerText")}</span>
            <div><wa-button size="small" appearance="plain" onclick={() => openConnect()}>{t("howItWorks")}</wa-button></div>
          </section>
        {/if}

        <section class="wa-stack wa-gap-xs">
          {#if !editing}
            <button class="link small" onclick={() => (editing = true)}>{t("editAccount")}</button>
          {:else if confirm}
            <div class="confirm wa-stack wa-gap-s">
              <span>{t("renameConfirm", { from: r.account, to: confirm })}</span>
              <div class="wa-cluster wa-gap-s">
                <wa-button size="small" variant="brand" loading={renaming} onclick={rename}>{t("renameYes")}</wa-button>
                <wa-button size="small" appearance="plain" onclick={() => (confirm = null)}>{t("cancel")}</wa-button>
              </div>
            </div>
          {:else}
            <strong>{t("editAccount")}</strong>
            {#if ["Me", "Co"].includes(ownerOf(r.account))}
              <wa-select size="small" label={t("connectOwner")} value={ownerOf(name)} onchange={(e) => (name = withOwner(name, e.target.value))}>
                <wa-option value="Me">{t("ownerMe")}</wa-option>
                <wa-option value="Co">{t("ownerCo")}</wa-option>
              </wa-select>
            {/if}
            <wa-input size="small" label={t("accountName")} value={name} oninput={(e) => (name = (e.target.value ?? "").trim())}></wa-input>
            <span class="muted small">{t("renameNote")}</span>
            <div class="wa-cluster wa-gap-s">
              <wa-button size="small" appearance="outlined" disabled={!name || name === r.account} onclick={() => (confirm = name)}
                >{t("rename")}</wa-button
              >
              <wa-button size="small" appearance="plain" onclick={() => ((editing = false), (name = r.account))}>{t("cancel")}</wa-button>
            </div>
          {/if}
        </section>
        {#if error}<p class="error">{error}</p>{/if}
      </div>
    {/if}
  </wa-drawer>
{/if}

<style>
  .small {
    font-size: var(--wa-font-size-s);
  }
  .balance {
    font-size: var(--wa-font-size-2xl);
    font-weight: var(--wa-font-weight-semibold);
    font-variant-numeric: tabular-nums;
  }
  .bank {
    color: var(--wa-color-brand-on-quiet);
  }
  .grid {
    display: grid;
    grid-template-columns: 3rem repeat(12, minmax(0, 1fr));
    gap: 0.25rem;
    align-items: center;
  }
  .head {
    text-align: center;
    font-size: var(--wa-font-size-xs);
    color: var(--wa-color-text-quiet);
  }
  .year {
    font-size: var(--wa-font-size-s);
    color: var(--wa-color-text-quiet);
  }
  .cell {
    display: inline-block;
    aspect-ratio: 1;
    width: 100%;
    max-width: 1.5rem;
    justify-self: center;
    border-radius: 0.25rem;
    border: 1px solid transparent;
    padding: 0;
    background: var(--wa-color-neutral-fill-quiet);
  }
  button.cell {
    cursor: pointer;
  }
  button.cell:disabled {
    cursor: default;
  }
  .cell.pdf {
    background: var(--wa-color-brand-fill-loud);
  }
  .cell.csv {
    background: var(--wa-color-brand-fill-normal);
  }
  .cell.bank {
    background: var(--wa-color-brand-fill-quiet);
    border-color: var(--wa-color-brand-border-normal);
    border-style: dashed;
  }
  .cell.missing {
    background: none;
    border-color: var(--wa-color-danger-border-loud);
  }
  button.cell.pdf:hover,
  button.cell.csv:hover,
  button.cell.missing:hover {
    outline: 2px solid var(--wa-color-focus);
  }
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: var(--wa-space-m);
  }
  .legend span {
    display: inline-flex;
    align-items: center;
    gap: var(--wa-space-2xs);
  }
  .legend i {
    width: 0.8rem;
    max-width: 0.8rem;
  }
  .offer {
    border: 1px solid var(--wa-color-brand-border-quiet);
    background: var(--wa-color-brand-fill-quiet);
    border-radius: var(--wa-border-radius-m);
    padding: var(--wa-space-m);
  }
  .confirm {
    border: 1px solid var(--wa-color-warning-border-quiet);
    background: var(--wa-color-warning-fill-quiet);
    border-radius: var(--wa-border-radius-m);
    padding: var(--wa-space-m);
  }
  .link {
    border: none;
    background: none;
    padding: 0;
    color: var(--wa-color-brand-on-quiet);
    font: inherit;
    cursor: pointer;
    text-align: left;
  }
  .warn {
    color: var(--wa-color-warning-on-quiet);
  }
</style>
