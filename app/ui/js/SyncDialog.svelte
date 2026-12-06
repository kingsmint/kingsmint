<!-- The dialog "Update from the banks": a row per connected bank with when it was updated, what the last update
     brought, and whether it can be asked now (a pause of some minutes between fetches, and for some providers a few
     fetches a day); each can be updated alone, or all that can at once. The app imports their days at once. -->
<script>
  import { banks, canFetch, consents, pausedFor, syncBanks } from "./banks.svelte.js";
  import { t } from "./i18n.js";

  let now = $state(Date.now());
  $effect(() => {
    if (!banks.syncOpen) return;
    const timer = setInterval(() => (now = Date.now()), 30_000); // "again in N min" counts down
    return () => clearInterval(timer);
  });

  const rows = $derived(
    (now,
    consents().map((c) => {
      const res = banks.results[c.file];
      const busy = banks.syncing.includes(c.file);
      const parts = [];
      let tone = "muted";
      if (busy) parts.push(t("syncBusy"));
      else if (res?.error) {
        parts.push(res.reason === "limit" ? t("bankLimit") : res.reason === "expired" ? t("bankExpired") : res.error);
        tone = res.reason === "limit" ? "warn" : "error";
      } else if (res && !res.wait) {
        parts.push(t("syncDays", { n: res.written }));
        tone = "ok";
      } else parts.push(c.fetched ? t("syncFetched", { date: c.fetched }) : t("bankNotFetched"));
      if (!busy && c.left === 0) {
        parts.push(t("syncNoMore"));
        tone = "warn";
      } else if (!busy && pausedFor(c)) parts.push(t("syncAgainIn", { n: pausedFor(c) }));
      else if (!busy && c.left !== null && c.left !== undefined) parts.push(t("syncLeft", { n: c.left }));
      return { c, text: parts.join(" · "), tone, can: canFetch(c) };
    })),
  );
  const any = $derived(rows.some((r) => r.can));

  function closed(e) {
    if (e.target === e.currentTarget) banks.syncOpen = false;
  }
</script>

{#if banks.syncOpen}
<wa-dialog label={t("syncHead")} open onwa-after-hide={closed} style="--width: 34rem">
  <div class="wa-stack wa-gap-m">
    <div class="list">
      {#each rows as r (r.c.file)}
        <div class="row">
          <div class="wa-stack wa-gap-3xs">
            <strong>{r.c.bank}</strong>
            <span class="small {r.tone}">{r.text}</span>
          </div>
          {#if r.can}
            <wa-button size="small" appearance="outlined" onclick={() => syncBanks([r.c.file])}>{t("bankUpdate")}</wa-button>
          {:else if banks.syncing.includes(r.c.file)}
            <wa-spinner></wa-spinner>
          {/if}
        </div>
      {/each}
    </div>
    <p class="small muted">{t("syncNote")}</p>
  </div>
  <wa-button slot="footer" appearance="plain" onclick={() => (banks.syncOpen = false)}>{t("close")}</wa-button>
  <wa-button slot="footer" variant="brand" disabled={!any} loading={banks.syncing.length > 0} onclick={() => syncBanks()}
    >{any ? t("syncAll") : t("syncAllDone")}</wa-button
  >
</wa-dialog>
{/if}

<style>
  .list {
    display: flex;
    flex-direction: column;
  }
  .row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: var(--wa-space-m);
    padding: var(--wa-space-s) 0;
    border-bottom: 1px solid var(--wa-color-surface-border);
  }
  .small {
    font-size: var(--wa-font-size-s);
  }
  .ok {
    color: var(--wa-color-success-on-quiet);
  }
  .warn {
    color: var(--wa-color-warning-on-quiet);
  }
  .error {
    color: var(--wa-color-danger-on-quiet);
  }
</style>
