<!-- The accounts page (the rail's first view; was the inbox): what kingsmint needs from the user ("To do": statements to
     import, a missing statement with its action, the month close, uncategorized and pending payments, a bank's access
     that ends), then the accounts by owner with their balance, the source of their days (statements, or a connected
     bank) and their gaps; an account opens its side panel. A new ledger shows the welcome: statements first, the
     banks as one quiet line. Free: statements and the agent. With a kingsmint server (the subscription), the banks:
     update, connect. It loads again on km-inbox (refreshInbox in inbox.js). -->
<script>
  import AccountPanel from "./AccountPanel.svelte";
  import { app } from "./app.svelte.js";
  import {
    autoSync,
    banks,
    consents,
    importStatements,
    daysLeft,
    loadBanks,
    openConnect,
    owner,
    shortName,
    SOON,
    subscribed,
  } from "./banks.svelte.js";
  import ConnectDialog from "./ConnectDialog.svelte";
  import { t, tAgent } from "./i18n.js";
  import { INBOX_ACTIONS, removeFile } from "./inbox.js";
  import { active, assign } from "./state.js";
  import StatementViewer from "./StatementViewer.svelte";
  import SyncDialog from "./SyncDialog.svelte";
  import { tell } from "./tasks.js";
  import { showView } from "./rail.js";
  import { rpc } from "./util.js";

  let inbox = $state(null); // { statements, coverage, imported, month }
  let error = $state("");
  // each action for 3 s after its click: one task per click, other actions still work
  const busy = $state({ add: false, import: false, close: false });
  let help = $state(false);
  let showClosed = $state(false);
  const agent = $derived((inbox, app.installed.length ? active?.agent || app.installed[0] : ""));
  const psd2 = $derived(banks.status?.available ? banks.status : null);
  const sub = $derived(subscribed());
  const linked = $derived(consents());
  const year = 365 * 86_400_000;

  // the accounts: the balance (accounts_overview) with the imported periods (coverage), the bank of their days
  const rows = $derived.by(() => {
    if (!inbox) return [];
    const cov = Object.fromEntries(inbox.coverage.map((c) => [c.account, c]));
    const names = [...new Set([...banks.accounts.map((a) => a.account), ...inbox.coverage.map((c) => c.account)])];
    return names.map((account) => {
      const a = banks.accounts.find((x) => x.account === account) ?? {};
      const c = cov[account] ?? { period: null, missing: [] };
      const end = c.period?.split(" – ")[1] ?? null;
      const bank = psd2?.banks?.[account] ?? null;
      const old = end && Date.now() - Date.parse(end) > year;
      return { account, ...a, period: c.period, end, missing: c.missing, bank, closed: !!a.closed || !!old };
    });
  });
  const groups = $derived(
    [
      ["Me", t("ownerMe")],
      ["Co", t("ownerCo")],
    ]
      .map(([key, label]) => ({ label, rows: rows.filter((r) => !r.closed && owner(r.account) === key) }))
      .concat([{ label: t("ownerOther"), rows: rows.filter((r) => !r.closed && !["Me", "Co"].includes(owner(r.account))) }])
      .filter((g) => g.rows.length),
  );
  const headings = $derived(groups.length > 1); // one owner: no heading
  const closed = $derived(rows.filter((r) => r.closed));
  const welcome = $derived(inbox && !inbox.imported && !rows.length && !linked.length);
  const ending = $derived(linked.filter((c) => (daysLeft(c) ?? Infinity) <= SOON));
  const missing = $derived(rows.filter((r) => !r.closed && (r.missing.length || !r.period)));
  const last = $derived(linked.map((c) => c.fetched).filter(Boolean).sort()[0]);
  // statements whose account kingsmint knows: the app imports them; the others (a new account, a bank kingsmint
  // cannot read) go to the agent
  const known = $derived((inbox?.statements ?? []).filter((s) => s.account && s.account !== "NEW" && !s.detail.startsWith("FAIL")));
  const other = $derived((inbox?.statements ?? []).filter((s) => !known.includes(s)));
  const knownAccounts = $derived([...new Set(known.map((s) => shortName(s.account)))].join(", "));
  const todo = $derived(
    !!inbox &&
      (inbox.statements.length || missing.length || inbox.imported || ending.length || banks.sync?.transactions || banks.sync?.pending?.length),
  );

  const money = (r) => {
    if (r.balance === undefined || r.balance === null) return "";
    const n = Number(r.balance);
    const locale = app.lang === "sk" ? "sk-SK" : "en-GB";
    try {
      return new Intl.NumberFormat(locale, { style: "currency", currency: r.currency }).format(n);
    } catch {
      return `${new Intl.NumberFormat(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n)} ${r.currency ?? ""}`;
    }
  };

  async function load() {
    loadBanks().then(() => autoSync(app.current));
    try {
      inbox = await rpc("inbox", { lang: app.lang });
      error = app.inboxError; // an error of the last action, shown once
      assign({ inboxError: "" });
    } catch (e) {
      error = String(e);
    }
  }

  async function act(name) {
    if (busy[name]) return;
    busy[name] = true;
    try {
      await INBOX_ACTIONS[name]();
    } finally {
      setTimeout(() => (busy[name] = false), 3000);
    }
  }

  function withAgent() {
    const items = (banks.sync?.pending ?? []).map((x) => `${x.date} ${x.amount} ${x.currency} ${x.account} ${x.text}`).join("; ");
    tell(tAgent("banks") + (items ? tAgent("banksPending", { items }) : "") + tAgent("save"), "", tAgent("beforeBanks"));
  }

  $effect(() => {
    document.addEventListener("km-inbox", load);
    return () => {
      document.removeEventListener("km-inbox", load);
    };
  });
</script>

<div class="inbox-page wa-stack wa-gap-xl">
  {#if welcome}
    <header class="wa-stack wa-gap-xs">
      <h1>{t("welcomeHead")}</h1>
      <p class="lead">{t("welcomeLead")}</p>
    </header>
    <div class="welcome-drop wa-stack wa-gap-s wa-align-items-center">
      <wa-icon name="upload" class="big"></wa-icon>
      <strong>{t("welcomeDrop")}</strong>
      <span class="muted">{t("welcomeDropNote")}</span>
      <wa-button variant="brand" disabled={busy.add} onclick={() => act("add")}>{t("chooseFiles")}</wa-button>
    </div>
    <div class="wa-stack wa-gap-2xs">
      <button class="link" onclick={() => (help = !help)}>{help ? "▾" : "▸"} {t("whereStatement")}</button>
      {#if help}<p class="muted">{t("whereStatementNote")}</p>{/if}
    </div>
    {#if psd2}
      <p class="muted small quiet">
        {t("welcomeBanks")} <button class="link" onclick={() => openConnect()}>{t("howItWorks")}</button>
      </p>
    {/if}
  {:else}
    <header class="wa-split wa-align-items-end">
      <div class="wa-stack wa-gap-2xs">
        <h1>{t("inbox")}</h1>
        <p class="lead">{linked.length && last ? t("upToDate", { date: last }) : t("accountsLead")}</p>
      </div>
      <div class="wa-cluster wa-gap-s">
        {#if linked.length}
          <wa-button appearance="outlined" onclick={() => (banks.syncOpen = true)}>
            <wa-icon slot="start" name="refresh-cw"></wa-icon>{t("bankUpdate")}
          </wa-button>
        {/if}
        {#if psd2}
          <wa-button appearance="outlined" onclick={() => openConnect()}>
            <wa-icon slot="start" name="landmark"></wa-icon>{t("bankConnect")}
          </wa-button>
        {/if}
        <wa-button variant="brand" disabled={busy.add} onclick={() => act("add")}>
          <wa-icon slot="start" name="plus"></wa-icon>{t("addStatements")}
        </wa-button>
      </div>
    </header>
  {/if}
  {#if error}<p class="error">{error}</p>{/if}
  {#if banks.error}<p class="error">{banks.error}</p>{/if}

  {#if inbox && (inbox.statements.length || !welcome)}
    <section class="wa-stack wa-gap-xs">
      <h2>{t("todo")}</h2>
      <div class="todo">
        {#if known.length}
          <div class="item">
            <span class="dot info"></span>
            <span class="what">{t("statementsFor", { n: known.length, accounts: knownAccounts })}</span>
            <wa-button size="small" appearance="filled" loading={banks.importing} onclick={() => importStatements(known.map((s) => s.name))}
              >{t("import")}</wa-button
            >
          </div>
          {#each known as s (s.name)}
            <div class="sub wa-split">
              <span class="muted small">{s.name} · {s.detail}</span>
              <wa-button size="small" appearance="plain" title={t("removeFile")} onclick={() => removeFile(s.name)}
                ><wa-icon name="x" label={t("removeFile")}></wa-icon></wa-button
              >
            </div>
          {/each}
        {/if}
        {#if other.length}
          <div class="item">
            <span class="dot warn"></span>
            <span class="what">{t(inbox.imported ? "statementsForAgent" : "statementsWaiting", { n: other.length })}</span>
            <wa-button size="small" appearance="filled" disabled={busy.import} onclick={() => act("import")}>
              <wa-icon slot="start" class="agent-icon" name="sparkles"></wa-icon>
              {agent ? t(inbox.imported ? "importWith" : "setupWith", { agent }) : t("import")}
            </wa-button>
          </div>
          {#each other as s (s.name)}
            <div class="sub wa-split">
              <span class="muted small"
                >{s.name} · {s.state === "new" ? t("newAccount") : s.state === "bank" ? t("newBankNote") : s.state === "other" ? t("forAgentNote") : s.detail}</span
              >
              <wa-button size="small" appearance="plain" title={t("removeFile")} onclick={() => removeFile(s.name)}
                ><wa-icon name="x" label={t("removeFile")}></wa-icon></wa-button
              >
            </div>
          {/each}
        {/if}

        {#if banks.sync && (banks.sync.transactions || banks.sync.pending?.length || banks.sync.messages?.length)}
          <div class="item">
            <span class="dot info"></span>
            <span class="what">
              {[
                t("bankNew", { n: banks.sync.transactions }),
                banks.sync.uncategorized && t("bankUncategorized", { n: banks.sync.uncategorized }),
                banks.sync.pending.length && t("bankPendingCount", { n: banks.sync.pending.length }),
              ]
                .filter(Boolean)
                .join(" · ")}
            </span>
            {#if banks.sync.ids?.length}
              <wa-button size="small" appearance="plain" onclick={() => showView({ name: "txns", ids: banks.sync.ids, all: true })}
                >{t("bankShowNew")}</wa-button
              >
            {/if}
            {#if banks.sync.uncategorized || banks.sync.pending.length}
              <wa-button size="small" appearance="filled" onclick={withAgent}>
                <wa-icon slot="start" class="agent-icon" name="sparkles"></wa-icon>{t("bankWithAgent")}
              </wa-button>
            {/if}
          </div>
          {#each banks.sync.messages ?? [] as m (m)}<div class="sub"><span class="muted small">{m}</span></div>{/each}
          {#each banks.sync.pending as x, i (i)}
            <div class="sub wa-split">
              <span class="muted small">{x.date} · {shortName(x.account)} · {x.text || t("bankNoText")}</span>
              <span class="small amount">{money({ balance: x.amount, currency: x.currency })}</span>
            </div>
          {/each}
        {/if}

        {#each ending as c (c.file)}
          <div class="item">
            <span class="dot warn"></span>
            <span class="what"
              >{daysLeft(c) < 0 ? t("bankEnded", { bank: c.bank }) : t("bankEnds", { bank: c.bank, n: daysLeft(c) })}</span
            >
            <wa-button size="small" appearance="filled" onclick={() => openConnect(c)}>{t("bankRenew")}</wa-button>
          </div>
        {/each}

        {#each missing as r (r.account)}
          <div class="item">
            <span class="dot warn"></span>
            <span class="what"
              >{shortName(r.account)}: {r.period ? t("missingStatement", { period: r.missing.join(", ") }) : t("neverImported")}</span
            >
            <span class="wa-cluster wa-gap-2xs">
              {#if psd2 && r.iban && !r.bank}
                <wa-button size="small" appearance="plain" onclick={() => openConnect()}>{t("bankConnect")}</wa-button>
              {/if}
              <wa-button size="small" appearance="filled" onclick={() => act("add")}>
                <wa-icon slot="start" name="plus"></wa-icon>{t("addStatement")}
              </wa-button>
            </span>
          </div>
        {/each}

        {#if inbox.imported}
          <div class="item">
            <span class="dot info"></span>
            <span class="what">{t("closeRow", { month: inbox.month })}</span>
            <wa-button size="small" appearance="filled" disabled={busy.close} onclick={() => act("close")}>
              <wa-icon slot="start" class="agent-icon" name="sparkles"></wa-icon>{t("closeMonth", { month: inbox.month })}
            </wa-button>
          </div>
        {/if}

        {#if !todo}<div class="item"><span class="what muted">{t("allDone")}</span></div>{/if}
      </div>
    </section>
  {/if}

  {#if !welcome}
    {#each groups as g (g.label)}
      <section class="wa-stack wa-gap-3xs">
        {#if headings}<h2>{g.label}</h2>{:else}<h2>{t("accountsHead")}</h2>{/if}
        {#each g.rows as r (r.account)}
          <button class="account" onclick={() => (banks.panel = r.account)}>
            <span class="wa-stack wa-gap-3xs">
              <span class="name">{shortName(r.account)}</span>
              <span class="muted small source">
                {#if r.bank}<wa-icon name="landmark" class="bank" label={t("fromBank")}></wa-icon>{/if}
                {r.end ? t(r.bank ? "bankUntil" : "statementsUntil", { date: r.end }) : t("neverImported")}
                {#if r.missing.length}<span class="gap"> · {t("missingShort", { period: r.missing.join(", ") })}</span>{/if}
              </span>
            </span>
            <span class="balance">{r.holdings ? t("holdings", { n: r.holdings }) : money(r)}</span>
          </button>
        {/each}
      </section>
    {/each}
    {#if closed.length}
      <section class="wa-stack wa-gap-3xs">
        <button class="link" onclick={() => (showClosed = !showClosed)}
          >{showClosed ? "▾" : "▸"} {t("closedAccounts", { n: closed.length })}</button
        >
        {#if showClosed}
          {#each closed as r (r.account)}
            <button class="account closed" onclick={() => (banks.panel = r.account)}>
              <span class="name">{shortName(r.account)}</span>
              <span class="muted small">{r.end ? t("statementsUntil", { date: r.end }) : ""}</span>
            </button>
          {/each}
        {/if}
      </section>
    {/if}
  {/if}
</div>

<AccountPanel {rows} {money} onadd={() => act("add")} />
<SyncDialog />
<ConnectDialog />
<StatementViewer />

<style>
  h1 {
    margin: 0;
  }
  .small {
    font-size: var(--wa-font-size-s);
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
  .quiet {
    border-top: 1px solid var(--wa-color-surface-border);
    padding-top: var(--wa-space-m);
  }
  .welcome-drop {
    border: 2px dashed var(--wa-color-surface-border);
    border-radius: var(--wa-border-radius-l);
    padding: var(--wa-space-2xl) var(--wa-space-l);
    text-align: center;
  }
  .big {
    font-size: 2.5rem;
    color: var(--wa-color-brand-on-quiet);
  }
  .todo {
    border: 1px solid var(--wa-color-surface-border);
    border-radius: var(--wa-border-radius-l);
    overflow: hidden;
  }
  .item {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--wa-space-s);
    padding: var(--wa-space-s) var(--wa-space-m);
    border-top: 1px solid var(--wa-color-surface-border);
  }
  .item:first-child {
    border-top: none;
  }
  .what {
    flex: 1;
    min-width: 12rem;
  }
  .sub {
    box-sizing: border-box; /* wa-split is as wide as the card: the padding pushed the button out of it */
    flex-wrap: nowrap;
    padding: 0 var(--wa-space-m) var(--wa-space-2xs) calc(var(--wa-space-m) + 1.25rem);
  }
  .sub > span:first-child {
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .sub > wa-button {
    flex: none;
  }
  .amount {
    flex: none;
    white-space: nowrap;
  }
  .dot {
    width: 0.5rem;
    height: 0.5rem;
    border-radius: 50%;
    flex: none;
  }
  .dot.info {
    background: var(--wa-color-brand-fill-loud);
  }
  .dot.warn {
    background: var(--wa-color-warning-fill-loud);
  }
  .account {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: var(--wa-space-xs) var(--wa-space-m);
    padding: var(--wa-space-s);
    border: none;
    border-bottom: 1px solid var(--wa-color-surface-border);
    background: none;
    color: inherit;
    font: inherit;
    text-align: left;
    cursor: pointer;
    border-radius: var(--wa-border-radius-s);
  }
  .account:hover {
    background: var(--wa-color-neutral-fill-quiet);
  }
  .account.closed {
    opacity: 0.75;
  }
  .name {
    font-weight: var(--wa-font-weight-semibold);
  }
  .source {
    display: inline-flex;
    align-items: center;
    gap: var(--wa-space-2xs);
  }
  .bank {
    color: var(--wa-color-brand-on-quiet);
  }
  .gap {
    color: var(--wa-color-danger-on-quiet);
  }
  .balance {
    font-variant-numeric: tabular-nums;
  }
</style>
