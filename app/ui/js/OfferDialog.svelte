<!-- The subscription: Subscribe in the settings, or "Connect a bank" without a plan that has the banks (banks.offer
     is "banks": the dialog says first that they are coming). Two plans side by side, a year or a month; a founding
     member's price, when Stripe has one, in place of the year's. The payment page opens in the system browser and the
     dialog waits until the payment is there. A purchase on kingsmint.org gives an activation code, behind a link.
     With banks.offer "code" it has only the field for a code made in another ledger (SubscriptionLedgers.svelte). -->
<script>
  import { app } from "./app.svelte.js";
  import { activate, banks, cancelPayment, subscribe } from "./banks.svelte.js";
  import { t } from "./i18n.js";
  import { rpc } from "./util.js";

  let plans = $state(null); // billing_plans: [{ price, plan, name, amount, currency, interval, trial_days }]
  let interval = $state("year");
  let plan = $state("kingsmint");
  let code = $state("");
  let withCode = $state(false);
  let off = $state(false); // the server sells no subscriptions (no Stripe key): it has no /v1/billing
  let error = $state("");
  let busy = $state(false);

  const owned = $derived(!!banks.account?.plan && banks.account.plan !== "none"); // "none": the subscription ended
  const unknown = $derived(!!banks.account?.error); // the server did not answer: the ledger may have a subscription

  $effect(() => {
    if (!banks.offer) code = error = ""; // closed: nothing of this attempt in the next one
    if (!banks.offer || banks.offer === "code" || owned || unknown || plans) return;
    rpc("billing_plans")
      .then((p) => ((plans = p), (off = false), (error = "")))
      .catch((e) => ((off = /HTTP 404/.test(e)), (error = off ? "" : String(e))));
  });

  // the setup script's lookup keys: a founding member's price ends in _founding_<interval>
  const founding = (p) => p.price.includes("_founding_");
  // a plan's offer in an interval: the founding price when there is one, with the regular price it replaces
  const offer = (name, iv) => {
    const of = (plans ?? []).filter((p) => p.plan === name && p.interval === iv);
    const regular = of.find((p) => !founding(p));
    return { price: of.find(founding) ?? regular, regular };
  };
  const names = $derived([...new Set((plans ?? []).map((p) => p.plan))]);
  const intervals = $derived([...new Set((plans ?? []).map((p) => p.interval))]);
  const chosen = $derived(offer(plan, interval).price);
  const money = (p) => new Intl.NumberFormat(app.lang, { style: "currency", currency: p.currency.toUpperCase() }).format(p.amount / 100);

  async function run(f) {
    error = "";
    busy = true;
    try {
      if (await f()) banks.offer = false;
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
    } finally {
      busy = false;
    }
  }

  function closed(e) {
    if (e.target !== e.currentTarget) return;
    banks.offer = false;
    cancelPayment().catch(() => {}); // paid, but not turned on: the page after the payment has the code
  }
</script>

{#snippet codeForm(label, hint)}
  <form class="wa-flank:end wa-gap-s" onsubmit={(e) => (e.preventDefault(), run(() => activate(code)))}>
    <wa-input {label} {hint} value={code} oninput={(e) => (code = e.target.value ?? "")} autocomplete="off"></wa-input>
    <wa-button type="submit" disabled={busy || !code.trim()}>{t("billingActivate")}</wa-button>
  </form>
{/snippet}

{#if banks.offer}
<wa-dialog label={t("billingHead")} open onwa-after-hide={closed} style="--width: 36rem">
  <div class="wa-stack wa-gap-m">
    {#if banks.offer === "banks"}<p class="note">{t("billingBanksSoon")}</p>{/if}
    {#if owned}
      <p>{t("offerDialogSoon")}</p>
    {:else if unknown}
      <p class="error">{banks.account.error}</p>
    {:else if banks.paying}
      <p>{t("billingWaiting")}</p>
    {:else if banks.offer === "code"}
      <p>{t("billingOtherLead")}</p>
      {@render codeForm(t("billingLedgerCode"), t("billingLedgerCodeHint"))}
    {:else if off}
      <p>{t("billingLead")}</p>
      <p class="note">{t("billingOff")}</p>
    {:else}
      <p>{t("billingLead")}</p>
      {#if plans?.length}
        {#if intervals.length > 1}
          <wa-radio-group orientation="horizontal" value={interval} onchange={(e) => (interval = e.target.value)}>
            <wa-radio appearance="button" value="year">{t("billingYearly")}</wa-radio>
            <wa-radio appearance="button" value="month">{t("billingMonthly")}</wa-radio>
          </wa-radio-group>
        {/if}
        <div class="plans">
          {#each names as name (name)}
            {@const o = offer(name, interval)}
            {#if o.price}
              <button type="button" class="plan" class:on={plan === name} aria-pressed={plan === name} onclick={() => (plan = name)}>
                <b>{t(`plan_${name}`)}</b>
                <span class="price">
                  {money(o.price)} <small>/ {t(interval === "year" ? "billingYear" : "billingMonth")}</small>
                </span>
                {#if founding(o.price) && o.regular}
                  <small class="muted"><s>{money(o.regular)}</s> · {t("billingFounding")}</small>
                {/if}
                <small>{t(`billingFeat_${name}`)}</small>
              </button>
            {/if}
          {/each}
        </div>
        <!-- a ledger the server knows ("none") pays from the first day -->
        {#if chosen?.trial_days && !banks.account?.plan}<p class="muted">{t("billingTrial", { n: chosen.trial_days })}</p>{/if}
      {/if}
      {#if withCode}
        {@render codeForm(t("billingCode"), t("billingCodeHint"))}
      {:else}
        <button type="button" class="link" onclick={() => (withCode = true)}>{t("billingHaveCode")}</button>
      {/if}
    {/if}
    {#if error}<p class="error">{error}</p>{/if}
  </div>
  {#if banks.paying}
    <wa-button slot="footer" onclick={() => run(cancelPayment)}>{t("cancel")}</wa-button>
  {:else if !owned && !unknown && chosen && banks.offer !== "code"}
    <wa-button slot="footer" variant="brand" loading={busy} onclick={() => run(() => subscribe(chosen.price))}>{t("billingSubscribe")}</wa-button>
  {:else}
    <wa-button slot="footer" variant="brand" onclick={() => (banks.offer = false)}>{t("understood")}</wa-button>
  {/if}
</wa-dialog>
{/if}

<style>
  .plans {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr));
    gap: var(--wa-space-s);
  }
  .plan {
    display: flex;
    flex-direction: column;
    gap: var(--wa-space-2xs);
    text-align: start;
    padding: var(--wa-space-m);
    border: var(--wa-border-width-s) solid var(--wa-color-surface-border);
    border-radius: var(--wa-border-radius-m);
    background: none;
    color: inherit;
    font: inherit;
    cursor: pointer;
  }
  .plan.on {
    border-color: var(--wa-color-brand-fill-loud);
    box-shadow: 0 0 0 1px var(--wa-color-brand-fill-loud);
  }
  .price {
    font-size: var(--wa-font-size-l);
    font-weight: var(--wa-font-weight-semibold);
  }
  .note {
    padding: var(--wa-space-s) var(--wa-space-m);
    border-radius: var(--wa-border-radius-m);
    background: var(--wa-color-brand-fill-quiet);
  }
  .link {
    align-self: start;
    padding: 0;
    border: 0;
    background: none;
    color: var(--wa-color-brand-on-quiet);
    font: inherit;
    text-decoration: underline;
    cursor: pointer;
  }
</style>
