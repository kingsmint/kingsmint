<!-- An account's side panel, from the accounts page: its balance, the bank that brings its days (with the day its
     access ends, and renewing it), its statements and gaps, adding a statement; without a subscription, for a bank
     kingsmint can connect, one quiet note that its days could come by themselves (it can be hidden). -->
<script>
  import { banks, consents, daysLeft, openConnect, shortName, SOON, subscribed } from "./banks.svelte.js";
  import { t } from "./i18n.js";

  let { rows = [], money, onadd } = $props();
  const r = $derived(rows.find((x) => x.account === banks.panel));
  const consent = $derived(r?.bank ? consents().find((c) => c.bank === r.bank) : null);
  let hideOffer = $state(false);
  try {
    hideOffer = localStorage.getItem("km-bank-offer") === "hidden";
  } catch {}
  const offer = $derived(!!r && !!banks.status?.available && !subscribed() && !!r.iban && !r.bank && !hideOffer);

  function hide() {
    hideOffer = true;
    try {
      localStorage.setItem("km-bank-offer", "hidden");
    } catch {}
  }

  function closed(e) {
    if (e.target === e.currentTarget) banks.panel = null;
  }
</script>

<wa-drawer label={r ? shortName(r.account) : ""} placement="end" open={!!banks.panel} onwa-after-hide={closed} style="--size: 26rem">
  {#if r}
    <div class="wa-stack wa-gap-l">
      <div class="wa-stack wa-gap-2xs">
        <span class="mono muted small">{r.account}</span>
        <span class="balance">{money(r)}</span>
      </div>

      {#if r.bank}
        <section class="box wa-stack wa-gap-2xs">
          <strong>{t("bankLink")}</strong>
          <span>{r.bank} · {t("bankDaily")}</span>
          {#if consent?.valid_until}
            {@const left = daysLeft(consent)}
            <span class={left !== null && left <= SOON ? "warn" : "muted"}>{t("bankValid", { date: consent.valid_until })}</span>
          {/if}
          {#if consent}
            <div><wa-button size="small" appearance="outlined" onclick={() => openConnect(consent)}>{t("bankRenew")}</wa-button></div>
          {/if}
        </section>
      {/if}

      <section class="wa-stack wa-gap-2xs">
        <strong>{t("statementsHead")}</strong>
        <span>{r.period ?? t("neverImported")}</span>
        {#if r.missing.length}<span class="gap">{t("missingShort", { period: r.missing.join(", ") })}</span>{/if}
        {#if r.bank}<span class="muted small">{t("statementReplaces")}</span>{/if}
        <div>
          <wa-button size="small" appearance="outlined" onclick={onadd}>
            <wa-icon slot="start" name="plus"></wa-icon>{t("addStatementTo")}
          </wa-button>
        </div>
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
    </div>
  {/if}
</wa-drawer>

<style>
  .small {
    font-size: var(--wa-font-size-s);
  }
  .balance {
    font-size: var(--wa-font-size-2xl);
    font-weight: var(--wa-font-weight-semibold);
    font-variant-numeric: tabular-nums;
  }
  .box {
    border: 1px solid var(--wa-color-surface-border);
    border-radius: var(--wa-border-radius-m);
    padding: var(--wa-space-m);
  }
  .offer {
    border: 1px solid var(--wa-color-brand-border-quiet);
    background: var(--wa-color-brand-fill-quiet);
    border-radius: var(--wa-border-radius-m);
    padding: var(--wa-space-m);
  }
  .warn {
    color: var(--wa-color-warning-on-quiet);
  }
  .gap {
    color: var(--wa-color-danger-on-quiet);
  }
</style>
