<!-- An asset that no statement shows (server/edit.py add_asset, revalue), in property.beancount: a new one of `kind`
     (a property, an investment platform, money lent, another thing owned, or a debt; the net worth's card it is added
     from gives it), with what it was worth or what was owed on a day; or, given `account`, its value on a day (a
     debt's: what is owed, in positive); given also `at` ({date, value}), that value changed. An investment's buys,
     sales and prices: TradeEntry.svelte. A new investment may start with units of a ticker and what they were worth
     in all. It takes the cash payment's look (.cash-entry), in a dialog (EntryDialog.svelte). -->
<script>
  import { untrack } from "svelte";
  import { accountLabel } from "./accounts.js";
  import { t } from "./i18n.js";
  import { rpc } from "./util.js";

  // account: the asset to value, or none for a new one of `kind` (edit.ASSET_KINDS); at: its value to change; owners:
  // the ledger's, picked when there are several, and a new one can be typed; done(r): after a save, what rpc gave and
  // the date; after a cancel, null
  let { account = null, at = null, owners = [], kind = "property", done } = $props();

  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  // a new ledger's first owner is Me, as accounts.beancount names it
  let owner = $state(untrack(() => (owners.includes("Me") || !owners.length ? "Me" : owners[0])));
  let other = $state(false); // a new owner, typed
  const NEW = "+new"; // the radio of another owner: not an owner's name, which an account part makes of letters
  let typed = $state("");
  let name = $state("");
  // the value to change only starts the form: what one types then is the form's
  let date = $state(untrack(() => at?.date) ?? today);
  let value = $state(untrack(() => (at?.value == null ? "" : String(at.value))));
  let tick = $state(""); // a new investment's ticker
  let units = $state("");
  let busy = $state(false);
  let error = $state("");
  const bad = $derived(/["\\]/.test(name + (other ? typed : "")) ? t("assetNameChars") : ""); // a hidden typed owner is not sent
  const debt = $derived(account ? account.startsWith("Liabilities:") : kind === "liabilities");
  // what one types, with a comma or a dot: the server takes both
  const num = (v) => Number(String(v ?? "").trim().replace(",", "."));
  const blank = (v) => String(v ?? "").trim() === "";
  const has = (v) => !blank(v) && num(v) >= 0;
  const priced = $derived(!account && !debt && kind === "investments" && !!tick.trim());
  const ok = $derived(
    date &&
      !bad &&
      (!other || typed.trim()) &&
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
          owner: other ? typed : owner,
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
  <h2>
    {at ? t("assetValueChange") : account ? t("assetValueOf", { name: accountLabel(account) }) : t(`assetAdd_${kind}`)}
  </h2>
  <div class="wa-stack wa-gap-s">
  {#if !account}
    <div class="fields">
      <label class="payee">
        <span>{t("assetName")}</span>
        <input type="text" bind:value={name} placeholder={t(`assetNameHint_${kind}`)} use:focus onkeydown={enter} />
      </label>
      {#if !debt}
        <!-- whose: picked where the ledger has several owners; a new one typed -->
        {#if owners.length > 1}
          <div class="owner">
            <span>{t("assetOwner")}</span>
            <!-- NEW: the choice of another owner, whose name is typed beside it -->
            <wa-radio-group orientation="horizontal" size="small" value={other ? NEW : owner}
              onchange={(e) => ((other = e.currentTarget.value === NEW), other || (owner = e.currentTarget.value))}>
              {#each owners as o (o)}<wa-radio appearance="button" value={o}>{o}</wa-radio>{/each}
              <wa-radio appearance="button" value={NEW}>{t("assetOwnerOther")}</wa-radio>
            </wa-radio-group>
          </div>
        {/if}
        {#if other}
          <label class="owner">
            <span>{t(owners.length > 1 ? "assetOwnerName" : "assetOwner")}</span>
            <input type="text" bind:value={typed} placeholder={t("assetOwnerHint")} use:focus onkeydown={enter} />
          </label>
        {/if}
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
    {#if !account && !debt && !other && owners.length <= 1}
      <wa-button size="small" appearance="plain" onclick={() => (other = true)}>{t("assetOwnerNew")}</wa-button>
    {:else}
      <span></span>
    {/if}
    <div class="buttons">
      <wa-button size="small" appearance="filled" onclick={() => done(null)}>{t("cancel")}</wa-button>
      <wa-button size="small" variant="brand" disabled={busy || !ok} onclick={submit}>{t("save")}</wa-button>
    </div>
  </div>
  {#if bad || error}<p class="error">{bad || error}</p>{/if}
</section>
