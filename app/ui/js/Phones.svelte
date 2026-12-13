<!-- The ledger's phones (`kingsmint sync`), in the ledger's settings: the devices the kingsmint server knows for this
     ledger, "Add a phone" (a one-time QR code with the ledger's key, which never reaches the server), and removing a
     phone. Their changes come in by phones.svelte.js. -->
<script>
  import { t } from "./i18n.js";
  import { app } from "./app.svelte.js";
  import { banks, has } from "./banks.svelte.js";
  import { phones as sync } from "./phones.svelte.js";
  import { rpc } from "./util.js";

  let status = $state(null); // sync_status: { available, devices, error }
  let pairing = $state(null); // { link, until }
  let left = $state(0); // seconds the code still works
  let error = $state("");

  async function load() {
    status = await rpc("sync_status").catch((e) => ({ available: false, error: String(e) }));
  }

  async function add() {
    error = "";
    try {
      const r = await rpc("sync_pair");
      pairing = { link: r.link, until: Date.now() + r.expires_in * 1000 };
    } catch (e) {
      error = String(e);
    }
  }

  async function close() {
    pairing = null;
    await load();
  }

  async function remove(d) {
    // async in the app: Tauri's dialog plugin
    if (!(await window.confirm(t("phoneRemoveConfirm", { name: d.name })))) return;
    status = await rpc("sync_remove", { fingerprint: d.fingerprint }).catch((e) => ((error = String(e)), status));
  }

  $effect(() => {
    if (!pairing) return;
    const tick = () => {
      left = Math.max(0, Math.round((pairing.until - Date.now()) / 1000));
      if (left === 0) pairing = null;
    };
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  });

  $effect(() => {
    document.addEventListener("km-settings", load);
    return () => document.removeEventListener("km-settings", load);
  });
  // again when the plan gets sync: the status from before the subscription says the device has no key yet
  $effect(() => {
    has("sync");
    load();
  });

  const phones = () => (status?.devices ?? []).filter((d) => !d.this);
  const day = (ms) => (ms ? new Date(ms).toLocaleDateString(app.lang) : "");
</script>

{#if status?.available && has("sync")}
  <div class="inbox-page wa-stack wa-gap-s">
    <h2>{t("phones")}</h2>
    <p class="muted">{t("phonesNote")}</p>
    {#if phones().length}
      <table class="rows">
        <tbody>
          {#each phones() as d (d.fingerprint)}
            <tr>
              <td><wa-icon name="smartphone"></wa-icon> {d.name ?? d.fingerprint.slice(0, 8)}</td>
              <td class="muted">{d.source === "paired" ? t("phoneAdded", { date: day(d.added_at) }) : t("phoneAllowlist")}</td>
              <td>
                {#if d.source === "paired"}
                  <wa-button size="small" appearance="plain" onclick={() => remove(d)}>{t("phoneRemove")}</wa-button>
                {/if}
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    {:else}
      <p class="muted">{t("noPhones")}</p>
    {/if}
    {#if sync.last}
      <p class="muted">
        {t("phoneChanges", { n: sync.last.applied })}{#each sync.last.errors as e, i (e.id ?? i)}<br /><span class="error">{e.error}</span>{/each}
      </p>
    {/if}
    <div class="wa-cluster wa-gap-s">
      <wa-button variant="brand" onclick={add}><wa-icon slot="start" name="qr-code"></wa-icon>{t("phoneAdd")}</wa-button>
    </div>
    {#if error || status.error}<p class="error">{error || status.error}</p>{/if}
  </div>

  <!-- rendered only while pairing: open={false} on a wa-dialog that is not defined yet sets the attribute
       open="false", which opens it, empty, once Web Awesome defines it -->
  {#if pairing}
  <wa-dialog label={t("phoneAdd")} open onwa-after-hide={close}>
      <div class="wa-stack wa-gap-m pairing">
        <p>{t("phoneAddSteps")}</p>
        <wa-qr-code value={pairing.link} size="240" error-correction="M"></wa-qr-code>
        <p class="muted">{t("phoneAddExpires", { m: Math.floor(left / 60), s: String(left % 60).padStart(2, "0") })}</p>
        <wa-details summary={t("phoneAddLink")}>
          <wa-input value={pairing.link} readonly></wa-input>
          <wa-copy-button value={pairing.link}></wa-copy-button>
        </wa-details>
        <p class="muted">{t("phoneAddSecret")}</p>
      </div>
    <wa-button slot="footer" variant="brand" data-dialog="close">{t("close")}</wa-button>
  </wa-dialog>
  {/if}
{:else if banks.account?.available && !has("sync")}
  <div class="inbox-page wa-stack wa-gap-s">
    <h2>{t("phones")}</h2>
    <p class="muted">{t("phonesNeedPlan")}</p>
  </div>
{/if}

<style>
  .pairing {
    align-items: center;
    text-align: center;
  }
</style>
