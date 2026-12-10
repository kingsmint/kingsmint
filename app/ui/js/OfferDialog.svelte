<!-- The subscription, for a user without the banks who looks at them ("Connect a bank", "How it works") or chooses
     Subscribe in the settings. The plans come from the kingsmint server (Stripe); the payment page opens in the
     system browser and the dialog waits until the payment is there. A purchase on kingsmint.org gives an activation
     code instead. A plan without the banks yet: the note that they are coming. -->
<script>
  import { app } from "./app.svelte.js";
  import { activate, banks, subscribe } from "./banks.svelte.js";
  import { t } from "./i18n.js";
  import { rpc } from "./util.js";

  let plans = $state(null); // billing_plans: [{ price, plan, name, amount, currency, interval, trial_days }]
  let price = $state("");
  let code = $state("");
  let error = $state("");
  let busy = $state(false);

  const owned = $derived(!!banks.account?.plan && banks.account.plan !== "none"); // "none": the subscription ended

  $effect(() => {
    if (!banks.offer || owned || plans) return;
    rpc("billing_plans")
      .then((p) => {
        plans = p;
        price = p[0]?.price ?? "";
      })
      .catch((e) => (error = String(e)));
  });

  const money = (p) => new Intl.NumberFormat(app.lang, { style: "currency", currency: p.currency.toUpperCase() }).format(p.amount / 100);
  // the setup script's lookup keys: a founding member's price ends in _founding_<interval>
  const label = (p) =>
    `${p.name} · ${money(p)} / ${t(p.interval === "year" ? "billingYear" : "billingMonth")}${p.price.includes("_founding_") ? ` · ${t("billingFounding")}` : ""}`;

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
    banks.paying = null;
  }
</script>

{#if banks.offer}
<wa-dialog label={t("offerDialogHead")} open onwa-after-hide={closed} style="--width: 32rem">
  <div class="wa-stack wa-gap-s">
    <p>{t("offerDialogText")}</p>
    {#if owned}
      <p>{t("offerDialogSoon")}</p>
    {:else if banks.paying}
      <p>{t("billingWaiting")}</p>
    {:else}
      <p>{t("billingIntro")}</p>
      {#if plans?.length}
        <wa-radio-group label={t("billingPlan")} value={price} onchange={(e) => (price = e.target.value)}>
          {#each plans as p (p.price)}<wa-radio value={p.price}>{label(p)}</wa-radio>{/each}
        </wa-radio-group>
        {#if plans[0].trial_days}<p class="muted">{t("billingTrial", { n: plans[0].trial_days })}</p>{/if}
      {/if}
      <form class="wa-flank:end wa-gap-s" onsubmit={(e) => (e.preventDefault(), run(() => activate(code)))}>
        <wa-input label={t("billingCode")} hint={t("billingCodeHint")} value={code} oninput={(e) => (code = e.target.value ?? "")} autocomplete="off"></wa-input>
        <wa-button type="submit" disabled={busy || !code.trim()}>{t("billingActivate")}</wa-button>
      </form>
    {/if}
    {#if error}<p class="error">{error}</p>{/if}
  </div>
  {#if banks.paying}
    <wa-button slot="footer" onclick={() => (banks.paying = null)}>{t("cancel")}</wa-button>
  {:else if !owned && plans?.length}
    <wa-button slot="footer" variant="brand" loading={busy} onclick={() => run(() => subscribe(price))}>{t("billingSubscribe")}</wa-button>
  {:else}
    <wa-button slot="footer" variant="brand" onclick={() => (banks.offer = false)}>{t("understood")}</wa-button>
  {/if}
</wa-dialog>
{/if}
