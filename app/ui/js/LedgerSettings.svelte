<!-- The ledger's settings, in its files: owner, currency, number format, language, and the accounts of its
     statements. Saving writes the files (and a version); a change of the accounts goes to the agent as one message.
     It loads again on km-settings (loadSettings in settings.js). -->
<script>
  import { t, tAgent } from "./i18n.js";
  import { app } from "./app.svelte.js";
  import { banks, loadBanks, openPortal } from "./banks.svelte.js";
  import { accountLabel } from "./accounts.js";
  import { tell } from "./tasks.js";
  import Phones from "./Phones.svelte";
  import SubscriptionLedgers from "./SubscriptionLedgers.svelte";
  import { rpc } from "./util.js";

  let data = $state(null); // { settings, locales, accounts }
  let note = $state("");
  let error = $state("");
  const short = (n) => (n.length > 12 ? `${n.slice(0, 4)} ${n.slice(4, 8)} … ${n.slice(-4)}` : n);

  async function load() {
    const dir = app.current;
    const d = await rpc("settings", { lang: app.lang }).catch((e) => ((error = String(e)), null));
    // only an answer for the ledger still open: a failed or late load keeps the shown settings and number format;
    // a saved number format shows at once, before the ledger's state comes after the change of its files
    if (d && app.current === dir) {
      data = d;
      app.numberLocale = d.settings.locale;
    }
    loadBanks();
  }

  async function save(e) {
    e.preventDefault();
    const form = Object.fromEntries(new FormData(e.target));
    const before = data.settings.language;
    note = error = "";
    try {
      const r = await rpc("save_settings", { title: form.title ?? "", locale: form.locale ?? "", language: form.language ?? "" });
      error = r.error;
      if (r.changed) note = r.changed.length ? t("saved", { what: r.changed.join(", ") }) : t("nothingChanged");
    } catch (err) {
      return (error = String(err));
    }
    await load();
    // Fava picks its language when it draws a page; settings.js reloads it and follows with the app
    if (form.language && form.language !== before)
      document.body.dispatchEvent(new CustomEvent("km-ledger-language", { detail: { value: form.language } }));
  }

  async function askAgent(e) {
    e.preventDefault();
    const input = e.target.querySelector("wa-input");
    const text = (input.value ?? "").trim(); // an empty field has null
    if (!text) return input.focus();
    input.value = "";
    await tell(tAgent("accounts", { text }) + tAgent("save"), "", tAgent("beforeAccounts"));
  }

  $effect(() => {
    document.addEventListener("km-settings", load);
    return () => {
      document.removeEventListener("km-settings", load);
    };
  });
</script>

{#if data}
  {@const s = data.settings}
  <form class="inbox-page wa-stack wa-gap-l" onsubmit={save}>
    <h1>{t("settings")}</h1>

    <section class="wa-stack wa-gap-m">
      <header>
        <h2>{t("ledger")}</h2>
        <p class="muted">{t("ledgerNote")}</p>
      </header>
      <div class="wa-grid fields">
        <wa-input name="title" label={t("owner")} hint={t("ownerNote")} value={s.title} autocomplete="off"></wa-input>
        <wa-input label={t("currency")} hint={t("currencyNote")} value={s.currency} disabled></wa-input>
        <wa-select name="locale" label={t("numberFormat")} value={s.locale}>
          {#each data.locales as [code, label] (code)}<wa-option value={code}>{label}</wa-option>{/each}
        </wa-select>
        <wa-select name="language" label={t("language")} hint={t("languageNote")} value={s.language}>
          <wa-option value="en">English</wa-option>
          <wa-option value="sk">Slovenčina</wa-option>
        </wa-select>
      </div>
      <div class="wa-cluster wa-gap-s">
        <wa-button type="submit" variant="brand">{t("save")}</wa-button>
        {#if note}<span class="note">{note}</span>{/if}
      </div>
      {#if error}<p class="error">{error}</p>{/if}
    </section>
  </form>

  <div class="inbox-page wa-stack wa-gap-s">
    <h2>{t("accounts")}</h2>
    {#if data.accounts.length}
      <table class="rows">
        <tbody>
          {#each data.accounts as a (a.account + a.number)}
            {@const n = a.number.replaceAll(" ", "")}
            <tr>
              <td title={a.account}>
                {accountLabel(a.account)}
                {#if a.note}<div class="muted">{a.note}</div>{/if}
              </td>
              <td class="mono" title={n}>{short(n)}</td>
              <td>{a.currency}</td>
            </tr>
          {/each}
        </tbody>
      </table>
    {:else}
      <p class="muted">{t("noAccounts")}</p>
    {/if}

    <form class="wa-flank:end wa-gap-s" onsubmit={askAgent}>
      <wa-input name="text" placeholder={t("accountsAsk")} autocomplete="off"></wa-input>
      <wa-button type="submit" variant="brand"><wa-icon slot="start" class="agent-icon" name="sparkles"></wa-icon>{t("askAgent")}</wa-button>
    </form>
  </div>

  {#if banks.account?.available}
    {@const plan = banks.account.plan}
    <!-- no answer from the server (error): not known, so no Subscribe that could pay a second subscription -->
    {@const none = plan === "none" || (!plan && !banks.account.error)}
    <div class="inbox-page wa-stack wa-gap-xs">
      <h2>{t("billing")}</h2>
      {#if plan}
        <div class="row wa-split"><span>{t("billingPlan")}</span><span>{t(`plan_${plan}`)}</span></div>
      {/if}
      {#if none}<p class="muted">{t("billingNone")}</p>{/if}
      <div class="wa-cluster wa-gap-s">
        {#if none}
          <wa-button variant="brand" onclick={() => (banks.offer = true)}>{t("billingSubscribe")}</wa-button>
          {#if banks.account.join}
            <wa-button onclick={() => (banks.offer = "code")}>{t("billingUseOther")}</wa-button>
          {/if}
        {/if}
        <!-- an empty list: the ledger left its subscription, so it has no page at Stripe -->
        {#if plan && plan !== "owner" && banks.account.shared?.ledgers.length !== 0}
          <wa-button onclick={() => openPortal().catch((e) => (error = String(e)))}>{t("billingManage")}</wa-button>
        {/if}
      </div>
      <SubscriptionLedgers />
      {#if banks.account.error}<p class="error">{banks.account.error}</p>{/if}
    </div>
  {/if}
  {#if banks.status?.available && banks.status.server}
    <div class="inbox-page wa-stack wa-gap-xs">
      <h2>{t("banks")}</h2>
      <p class="muted">{t("bankServerNote")}</p>
      <div class="row wa-split"><span>{t("bankServer")}</span><span class="mono">{banks.status.server}</span></div>
      <div class="row wa-split">
        <span>{t("bankFingerprint")}</span><span class="mono">{banks.status.fingerprint ?? "—"}</span>
      </div>
    </div>
  {/if}
  <Phones />
{:else if error}
  <p class="error inbox-page">{error}</p>
{/if}
