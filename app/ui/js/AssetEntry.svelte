<!-- An asset that no statement shows (server/edit.py add_asset, revalue), in property.beancount: a new one (a property,
     a fund, money lent, another thing owned, or a debt) with what it was worth or what was owed on a day, or, given
     `account`, its value on a day (a debt's: what is owed, in positive);
     given also `at` ({date, value}), that value changed. An investment with a ticker: its units and the price per unit;
     its new value is a new price (`ticker`: the one the account holds).
     It takes the cash payment's look (.cash-entry). -->
<script>
  import { untrack } from "svelte";
  import { accountLabel } from "./accounts.js";
  import { t } from "./i18n.js";
  import { rpc } from "./util.js";

  // account: the asset to value, or none for a new one; at: its value to change; ticker: what the account holds;
  // done(r): after a save, what rpc gave and the date; after a cancel, null
  let { account = null, at = null, ticker = null, done } = $props();

  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  let kind = $state("property");
  let owner = $state("Me");
  let name = $state("");
  // the value to change only starts the form: what one types then is the form's
  let date = $state(untrack(() => at?.date) ?? today);
  let value = $state(untrack(() => at?.value) ?? null);
  let tick = $state(""); // a new investment's ticker
  let units = $state(null);
  let busy = $state(false);
  let error = $state("");
  const bad = $derived(/["\\]/.test(name) ? t("assetNameChars") : "");
  const debt = $derived(account ? account.startsWith("Liabilities:") : kind === "liabilities");
  const has = (v) => v !== null && v !== "" && Number(v) >= 0;
  // a price per unit, of the account's ticker or of a new investment's
  const priced = $derived(account ? !!ticker : kind === "investments" && !!tick.trim());
  const ok = $derived(
    date &&
      !bad &&
      (account
        ? has(value)
        : name.trim() && (priced ? Number(units) > 0 && has(value) : value == null || value === "" || has(value))),
  );
  const valueLabel = $derived(
    priced
      ? t("assetPrice")
      : debt
        ? t(account ? "debtValue" : "debtValueOptional")
        : t(account ? "assetValue" : "assetValueOptional"),
  );
  const note = $derived(
    t(account ? (ticker ? "assetPriceNote" : debt ? "debtValueNote" : "assetValueNote")
      : priced ? "assetTickerNote" : debt ? "debtNewNote" : "assetNewNote"),
  );

  async function submit() {
    if (!ok || busy) return;
    busy = true;
    const v = value == null || value === "" ? null : String(value);
    const r = await (account
      ? rpc("asset_value", { account, date, value: v, replace: at?.date })
      : rpc("asset_save", { kind, owner, name, date, value: v, ...(priced && { ticker: tick, units: String(units) }) })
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
  <!-- two rows that keep their fields while one types: what it is, then when and how much -->
  {#if !account}
    <div class="fields">
      <label>
        <span>{t("assetKind")}</span>
        <select bind:value={kind}>
          {#each ["property", "investments", "loans", "other", "liabilities"] as k}<option value={k}>{t(`kind_${k}`)}</option>{/each}
        </select>
      </label>
      {#if !debt}
        <!-- a debt is not split by owner (Liabilities:<Name>) -->
        <label>
          <span>{t("assetOwner")}</span>
          <select bind:value={owner}>
            <option value="Me">{t("assetOwnerMe")}</option>
            <option value="Co">{t("assetOwnerCo")}</option>
          </select>
        </label>
      {/if}
      <label class="payee">
        <span>{t("assetName")}</span>
        <input type="text" bind:value={name} placeholder={t(`assetNameHint_${kind}`)} use:focus onkeydown={enter} />
      </label>
    </div>
  {/if}
  <div class="fields">
    {#if !account && kind === "investments"}
      <label class="ticker">
        <span>{t("assetTicker")}</span>
        <input type="text" bind:value={tick} placeholder="VWCE.DE" onkeydown={enter} />
      </label>
      <!-- there with a ticker or not, so the row does not move: it counts once a ticker is written -->
      <label class="amount">
        <span>{t("assetUnits")}</span>
        <input type="number" min="0" step="any" bind:value={units} disabled={!priced} onkeydown={enter} />
      </label>
    {/if}
    <label class="date">
      <span>{t(account ? "assetValueDate" : "assetSince")}</span><input type="date" bind:value={date} max={today} />
    </label>
    <label class="amount value">
      <span>{valueLabel}</span>
      {#if account}
        <input type="number" min="0" step="0.01" bind:value use:focus onkeydown={enter} />
      {:else}
        <input type="number" min="0" step="0.01" bind:value onkeydown={enter} />
      {/if}
    </label>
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
