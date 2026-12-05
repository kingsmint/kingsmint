<!-- Over the panels: the start screen while no ledger is open, and the wait for a ledger's server, with what uv
     downloads (the first start installs Python and the ledger's packages) or why it failed. -->
<script>
  import { app } from "./app.svelte.js";
  import { t } from "./i18n.js";
  import Welcome from "./Welcome.svelte";
</script>

{#if app.cover}
  <section id="cover">
    {#if app.cover === "welcome"}
      <div id="welcome"><Welcome /></div>
    {:else}
      <div id="status" class="wa-stack wa-gap-m" class:failed={app.status.failed}>
        <wa-spinner></wa-spinner>
        <p id="message">{app.status.message}</p>
        {#if app.status.failed}
          <div><wa-button size="small" variant="brand" onclick={app.status.again}>{t("tryAgain")}</wa-button></div>
        {/if}
        {#if app.status.log.length}
          <details open={app.status.failed}>
            <summary>{t("details")}</summary>
            <pre id="setup-log">{app.status.log.join("\n")}</pre>
          </details>
        {/if}
      </div>
    {/if}
  </section>
{/if}
