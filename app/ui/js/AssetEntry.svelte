<!-- An asset that no statement shows (server/edit.py add_asset, revalue), in property.beancount: a new one (a property,
     a fund, money lent, another thing owned, or a debt) with what it was worth or what was owed on a day, or, given
     `account`, its value on a day (a debt's: what is owed, in positive);
     given also `at` ({date, value}), that value changed.
     It takes the cash payment's look (.cash-entry). -->
<script>
  import { accountLabel } from "./accounts.js";
  import { t } from "./i18n.js";
  import { rpc } from "./util.js";

  // account: the asset to value, or none for a new one; at: its value to change; done(r): after a save, what rpc
  // gave; after a cancel, null
  let { account = null, at = null, done } = $props();

  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  let kind = $state("property");
  let owner = $state("Me");
  let name = $state("");
  let date = $state(at?.date ?? today);
  let value = $state(at?.value ?? null);
  let busy = $state(false);
  let error = $state("");
  const bad = $derived(/["\\]/.test(name) ? t("assetNameChars") : "");
  const debt = $derived(account ? account.startsWith("Liabilities:") : kind === "liabilities");
  const has = (v) => v !== null && v !== "" && Number(v) >= 0;
  const ok = $derived(date && !bad && (account ? has(value) : name.trim() && (value == null || value === "" || has(value))));

  async function submit() {
    if (!ok || busy) return;
    busy = true;
    const v = value == null || value === "" ? null : String(value);
    const r = await (account
      ? rpc("asset_value", { account, date, value: v, replace: at?.date })
      : rpc("asset_save", { kind, owner, name, date, value: v })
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
  <div class="fields">
    {#if !account}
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
        <input type="text" bind:value={name} placeholder={t("assetNameHint")} use:focus onkeydown={enter} />
      </label>
    {/if}
    <label class="date">
      <span>{t(account ? "assetValueDate" : "assetSince")}</span><input type="date" bind:value={date} max={today} />
    </label>
    <label class="amount">
      <span>{t(debt ? (account ? "debtValue" : "debtValueOptional") : account ? "assetValue" : "assetValueOptional")}</span>
      {#if account}
        <input type="number" min="0" step="0.01" bind:value use:focus onkeydown={enter} />
      {:else}
        <input type="number" min="0" step="0.01" bind:value onkeydown={enter} />
      {/if}
    </label>
  </div>
  <p class="muted note">{t(account ? (debt ? "debtValueNote" : "assetValueNote") : debt ? "debtNewNote" : "assetNewNote")}</p>
  <div class="foot">
    <span></span>
    <div class="buttons">
      <wa-button size="small" appearance="filled" onclick={() => done(null)}>{t("cancel")}</wa-button>
      <wa-button size="small" variant="brand" disabled={busy || !ok} onclick={submit}>{t("save")}</wa-button>
    </div>
  </div>
  {#if bad || error}<p class="error">{bad || error}</p>{/if}
</section>
