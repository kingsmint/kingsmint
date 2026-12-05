<!-- An asset that no statement shows (server/edit.py add_asset, revalue), in property.beancount: a new one, an asset
     (a property, an investment platform, money lent, another thing owned) or a debt, with what it was worth or what
     was owed on a day; or, given `account`, its value on a day (a debt's: what is owed, in positive); given also `at`
     ({date, value}), that value changed. An investment's buys, sales and prices: TradeEntry.svelte. A new investment
     may start with units of a ticker and what they were worth in all. It takes the cash payment's look
     (.cash-entry); a choice of a few is a row of buttons, not a menu. -->
<script>
  import { untrack } from "svelte";
  import { accountLabel } from "./accounts.js";
  import { t } from "./i18n.js";
  import { rpc } from "./util.js";

  // account: the asset to value, or none for a new one; at: its value to change; company: the ledger has a company's
  // accounts (Assets:Co:), so a new asset asks whose it is; done(r): after a save, what rpc gave and the date; after a
  // cancel, null
  let { account = null, at = null, company = false, done } = $props();

  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  // what a new one is: tiles, the debt last
  const KINDS = { property: "house", investments: "trending-up", loans: "hand-coins", other: "package" };
  let kind = $state("property"); // or liabilities, a debt
  let owner = $state("Me");
  let name = $state("");
  // the value to change only starts the form: what one types then is the form's
  let date = $state(untrack(() => at?.date) ?? today);
  let value = $state(untrack(() => (at?.value == null ? "" : String(at.value))));
  let tick = $state(""); // a new investment's ticker
  let units = $state("");
  let busy = $state(false);
  let error = $state("");
  const bad = $derived(/["\\]/.test(name) ? t("assetNameChars") : "");
  const debt = $derived(account ? account.startsWith("Liabilities:") : kind === "liabilities");
  // what one types, with a comma or a dot: the server takes both
  const num = (v) => Number(String(v ?? "").trim().replace(",", "."));
  const blank = (v) => String(v ?? "").trim() === "";
  const has = (v) => !blank(v) && num(v) >= 0;
  const priced = $derived(!account && !debt && kind === "investments" && !!tick.trim());
  const ok = $derived(
    date &&
      !bad &&
      (account ? has(value) : name.trim() && (priced ? num(units) > 0 && has(value) : blank(value) || has(value))),
  );
  const valueLabel = $derived(
    priced
      ? t("assetTotal")
      : debt
        ? t(account ? "debtValue" : "debtValueOptional")
        : t(account ? "assetValue" : "assetValueOptional"),
  );
  const note = $derived(
    t(
      account
        ? debt
          ? "debtValueNote"
          : "assetValueNote"
        : priced
          ? "assetTickerNote"
          : debt
            ? "debtNewNote"
            : kind === "investments"
              ? "assetInvestNote"
              : "assetNewNote",
    ),
  );

  async function submit() {
    if (!ok || busy) return;
    busy = true;
    const v = blank(value) ? null : String(value).trim();
    const r = await (account
      ? rpc("asset_value", { account, date, value: v, replace: at?.date })
      : rpc("asset_save", {
          kind,
          owner,
          name,
          date,
          value: v,
          ...(priced && { ticker: tick, units: String(units).trim() }),
        })
    ).catch((e) => ({ error: String(e) }));
    busy = false;
    if (r.saved) done({ ...r, date });
    else error = r.error;
  }
  const focus = (el) => el.focus();
  const enter = (e) => e.key === "Enter" && submit();
</script>

<section class="cash-entry asset-entry">
  <h2>{at ? t("assetValueChange") : account ? t("assetValueOf", { name: accountLabel(account) }) : t("assetNew")}</h2>
  <div class="wa-stack wa-gap-s">
  {#if !account}
    <!-- what it is, once, as tiles: the fields below change with it -->
    <div class="wa-cluster wa-gap-s" role="radiogroup" aria-label={t("assetWhat")}>
      {#each [...Object.entries(KINDS), ["liabilities", "credit-card"]] as [k, icon]}
        <button type="button" role="radio" class="kind wa-stack wa-gap-2xs wa-align-items-center wa-body-s"
          aria-checked={kind === k} onclick={() => (kind = k)}><wa-icon name={icon}></wa-icon><span>{t(`kind_${k}`)}</span></button>
      {/each}
    </div>
    <div class="fields">
      <label class="payee">
        <span>{t("assetName")}</span>
        <input type="text" bind:value={name} placeholder={t(`assetNameHint_${kind}`)} use:focus onkeydown={enter} />
      </label>
      {#if company && !debt}
        <!-- whose: only a ledger with a company's accounts asks -->
        <div class="owner">
          <span>{t("assetOwner")}</span>
          <wa-radio-group orientation="horizontal" size="small" value={owner} onchange={(e) => (owner = e.currentTarget.value)}>
            <wa-radio appearance="button" value="Me">{t("assetOwnerMe")}</wa-radio>
            <wa-radio appearance="button" value="Co">{t("assetOwnerCo")}</wa-radio>
          </wa-radio-group>
        </div>
      {/if}
      {#if !debt && kind === "investments"}
        <label class="ticker">
          <span>{t("assetTicker")}</span>
          <input type="text" bind:value={tick} placeholder="VWCE.DE" onkeydown={enter} />
        </label>
        <!-- there with a ticker or not, so the row does not move: it counts once a ticker is written -->
        <label class="amount">
          <span>{t("assetUnits")}</span>
          <input type="text" inputmode="decimal" bind:value={units} disabled={!priced} onkeydown={enter} />
        </label>
      {/if}
    </div>
  {/if}
  <div class="fields">
    <label class="date">
      <span>{t(account ? "assetValueDate" : debt ? "debtSince" : "assetSince")}</span>
      <input type="date" bind:value={date} max={today} />
    </label>
    <label class="amount value">
      <span>{valueLabel}</span>
      {#if account}
        <input type="text" inputmode="decimal" bind:value use:focus onkeydown={enter} />
      {:else}
        <input type="text" inputmode="decimal" bind:value onkeydown={enter} />
      {/if}
    </label>
  </div>
  </div>
  <p class="muted note">{note}</p>
  <div class="foot">
    <span></span>
    <div class="buttons">
      <wa-button size="small" appearance="filled" onclick={() => done(null)}>{t("cancel")}</wa-button>
      <wa-button size="small" variant="brand" disabled={busy || !ok} onclick={submit}>{t("save")}</wa-button>
    </div>
  </div>
  {#if bad || error}<p class="error">{bad || error}</p>{/if}
</section>
