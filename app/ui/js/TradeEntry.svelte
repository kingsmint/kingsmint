<!-- What one enters on an investment that no statement shows, in one form whose row of buttons picks it (server/edit.py
     trade, revalue): a buy or a sale of a ticker, as a broker's statement books one (the units, what they cost or sold
     for in all, a fee; a buy paid from the money on the account, the bank payments categorized to it, or from outside
     the tracked accounts); the units held now, the ones more bought for the money on the account; a ticker's new
     price. An investment that holds no ticker yet: a buy, or its new value. Each choice shows only its fields. It takes
     the cash payment's look (.cash-entry). -->
<script>
  import { untrack } from "svelte";
  import { accountLabel } from "./accounts.js";
  import { t } from "./i18n.js";
  import { rpc } from "./util.js";

  // account: the investment; tickers: the ones it holds; done(r): after a save, what rpc gave and the date; after a
  // cancel, null
  let { account, tickers = [], done } = $props();

  const today = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  const held = untrack(() => tickers);
  const modes = held.length ? ["buy", "sell", "now", "price"] : ["buy", "value"];
  let mode = $state("buy");
  let ticker = $state(held[0] ?? ""); // a held one, or "" for another, typed in `other`
  let other = $state("");
  let units = $state("");
  let total = $state("");
  let fee = $state("");
  let outside = $state(false); // a buy paid from outside the tracked accounts
  let date = $state(today);
  let busy = $state(false);
  let error = $state("");
  // a sale and a price are of a ticker it holds; a buy and the units now may be of a new one
  const anyTicker = $derived(mode === "buy" || mode === "now");
  const chosen = $derived(ticker || (anyTicker ? other.trim() : ""));
  const num = (v) => Number(String(v ?? "").trim().replace(",", "."));
  const blank = (v) => String(v ?? "").trim() === "";
  const has = (v) => !blank(v) && num(v) > 0;
  const ok = $derived(
    date &&
      {
        buy: chosen && has(units) && has(total) && (blank(fee) || num(fee) >= 0),
        sell: chosen && has(units) && has(total) && (blank(fee) || num(fee) >= 0),
        now: chosen && has(units),
        price: chosen && has(total),
        value: !blank(total) && num(total) >= 0,
      }[mode],
  );
  const text = (v) => (blank(v) ? null : String(v).trim());

  async function submit() {
    if (!ok || busy) return;
    busy = true;
    const r = await (mode === "price" || mode === "value"
      ? rpc("asset_value", { account, date, value: text(total), ...(mode === "price" && { ticker: chosen }) })
      : rpc("asset_trade", {
          account,
          date,
          ticker: chosen,
          units: mode === "sell" ? `-${text(units)}` : text(units),
          ...(mode !== "now" && { total: text(total), fee: text(fee) }),
          outside: mode === "buy" && outside,
          now: mode === "now",
        })
    ).catch((e) => ({ error: String(e) }));
    busy = false;
    if (r.saved) done({ ...r, date });
    else error = r.error;
  }
  function pickMode(m) {
    mode = m;
    error = "";
    if (!ticker && !anyTicker) ticker = held[0] ?? "";
  }
  const enter = (e) => e.key === "Enter" && submit();
  const label = { buy: "tradePaid", sell: "tradeReceived", price: "assetPrice", value: "assetValue" };
</script>

<section class="cash-entry asset-entry">
  <h2>{accountLabel(account)}</h2>
  <div class="wa-stack wa-gap-s">
  <div class="wa-cluster wa-gap-s">
    <wa-radio-group orientation="horizontal" size="small" value={mode} onchange={(e) => pickMode(e.currentTarget.value)}>
      {#each modes as m}<wa-radio appearance="button" value={m}>{t(`tradeMode_${m}`)}</wa-radio>{/each}
    </wa-radio-group>
  </div>
  {#if mode !== "value"}
    <!-- the ticker: the ones it holds as buttons; another one typed, for a buy or the units now -->
    <div class="wa-cluster wa-gap-s">
      {#if held.length}
        <wa-radio-group orientation="horizontal" size="small" value={ticker || "+"}
          onchange={(e) => (ticker = e.currentTarget.value === "+" ? "" : e.currentTarget.value)}>
          {#each held as k}<wa-radio appearance="button" value={k}>{k}</wa-radio>{/each}
          {#if anyTicker}<wa-radio appearance="button" value="+">{t("tradeOther")}</wa-radio>{/if}
        </wa-radio-group>
      {/if}
      {#if !ticker && anyTicker}
        <input class="ticker" type="text" bind:value={other} placeholder="VWCE.DE" aria-label={t("assetTickerOf")}
          onkeydown={enter} />
      {/if}
    </div>
  {/if}
  <div class="fields">
    {#if mode === "buy" || mode === "sell" || mode === "now"}
      <label class="amount">
        <span>{t(mode === "now" ? "tradeUnitsNow" : "assetUnits")}</span>
        <input type="text" inputmode="decimal" bind:value={units} onkeydown={enter} />
      </label>
    {/if}
    {#if mode !== "now"}
      <label class="amount value">
        <span>{t(label[mode])}</span>
        <input type="text" inputmode="decimal" bind:value={total} onkeydown={enter} />
      </label>
    {/if}
    {#if mode === "buy" || mode === "sell"}
      <label class="amount">
        <span>{t("tradeFee")}</span>
        <input type="text" inputmode="decimal" bind:value={fee} onkeydown={enter} />
      </label>
    {/if}
    <label class="date">
      <span>{t("tradeDate")}</span><input type="date" bind:value={date} max={today} />
    </label>
  </div>
  {#if mode === "buy"}
    <label class="wa-cluster wa-gap-xs"><input type="checkbox" bind:checked={outside} /> {t("tradeFromOutside")}</label>
  {/if}
  </div>
  <p class="muted note">{t(`tradeNote_${mode}`)}</p>
  <div class="foot">
    <span></span>
    <div class="buttons">
      <wa-button size="small" appearance="filled" onclick={() => done(null)}>{t("cancel")}</wa-button>
      <wa-button size="small" variant="brand" disabled={busy || !ok} onclick={submit}>{t("save")}</wa-button>
    </div>
  </div>
  {#if error}<p class="error">{error}</p>{/if}
</section>
