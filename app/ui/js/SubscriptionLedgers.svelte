<!-- The ledgers of the subscription, in the ledger's settings: the list with Remove, and "Add a ledger", a one-time code
     to enter in the other ledger (OfferDialog). The server gives ids and days only; the names are this computer's. -->
<script>
  import { app } from "./app.svelte.js";
  import { banks, ledgerName, loadBanks, refusal } from "./banks.svelte.js";
  import { t } from "./i18n.js";
  import { rpc } from "./util.js";

  let offered = $state(null); // { code, until }
  let left = $state(0); // seconds the code still works
  let error = $state("");
  let busy = $state(false);

  const shared = $derived(banks.account?.shared);
  const live = $derived(banks.account?.plan !== "none");
  const day = (at) => new Date(at).toLocaleDateString(app.lang);
  const name = (l) => ledgerName(l.id) ?? t("billingLedgerUnnamed");

  async function run(f) {
    error = "";
    busy = true;
    try {
      await f();
    } catch (e) {
      error = refusal(e);
    } finally {
      busy = false;
    }
  }

  const add = () =>
    run(async () => {
      const r = await rpc("billing_code");
      offered = { code: r.code, until: Date.now() + r.expires_in * 1000 };
    });

  async function remove(l) {
    // async in the app: Tauri's dialog plugin
    if (!(await window.confirm(t("billingRemoveConfirm", { name: name(l) })))) return;
    await run(() => rpc("billing_remove", { ledger_id: l.id }).finally(loadBanks));
  }

  function close() {
    offered = null;
    loadBanks(); // the other ledger may have joined meanwhile
  }

  $effect(() => {
    if (!offered) return;
    const tick = () => {
      left = Math.max(0, Math.round((offered.until - Date.now()) / 1000));
      if (left === 0) close();
    };
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  });
</script>

{#if shared?.ledgers.length}
  <p class="muted">{t("billingLedgers", { n: shared.ledgers.length, max: shared.limit })}</p>
  {#if shared.ledgers.length > 1}
    <table class="rows">
      <tbody>
        {#each shared.ledgers as l (l.id)}
          <tr>
            <td>
              {name(l)}
              <div class="muted">{l.this ? t("billingThisLedger") : t("billingLedgerSince", { date: day(l.added_at) })}</div>
            </td>
            <td>
              <wa-button size="small" appearance="plain" disabled={busy} onclick={() => remove(l)}>{t("billingRemove")}</wa-button>
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
  {/if}
  {#if live && shared.ledgers.length < shared.limit}
    <div class="wa-cluster wa-gap-s">
      <wa-button disabled={busy} onclick={add}><wa-icon slot="start" name="plus"></wa-icon>{t("billingAddLedger")}</wa-button>
    </div>
  {/if}
  {#if error}<p class="error">{error}</p>{/if}
{/if}

<!-- rendered only with a code, as the phone's dialog (Phones.svelte) -->
{#if offered}
  <wa-dialog label={t("billingAddLedger")} open onwa-after-hide={(e) => e.target === e.currentTarget && close()}>
    <div class="wa-stack wa-gap-m">
      <p>{t("billingAddSteps")}</p>
      <div class="wa-flank:end wa-gap-s">
        <wa-input label={t("billingCodeFor")} value={offered.code} readonly></wa-input>
        <wa-copy-button value={offered.code}></wa-copy-button>
      </div>
      <p class="muted">
        {t("phoneAddExpires", { m: Math.floor(left / 60), s: String(left % 60).padStart(2, "0") })}
      </p>
      <p class="muted">{t("billingAddNote")}</p>
    </div>
    <wa-button slot="footer" variant="brand" data-dialog="close">{t("close")}</wa-button>
  </wa-dialog>
{/if}
