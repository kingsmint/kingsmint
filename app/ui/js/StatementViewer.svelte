<!-- A statement over the whole window, from an account's panel: a bar with the way back to the account, the month,
     and the previous and next statement of the account (also with ← and →); the file comes from Fava's document page
     on the ledger's server (another origin, so the file's own content cannot reach the app). -->
<script>
  import { app } from "./app.svelte.js";
  import { banks, shortName } from "./banks.svelte.js";
  import { t } from "./i18n.js";

  const v = $derived(banks.viewer);
  const s = $derived(v ? v.list[v.index] : null);
  const locale = $derived(app.lang === "sk" ? "sk-SK" : "en-GB");
  const label = $derived.by(() => {
    if (!s) return "";
    const long = Date.parse(s.end) - Date.parse(s.start) > 40 * 86_400_000;
    const fmt = (d) => new Date(`${d}T00:00`).toLocaleDateString(locale, long ? { day: "numeric", month: "numeric", year: "numeric" } : { month: "long", year: "numeric" });
    return long ? `${fmt(s.start)} – ${fmt(s.end)}` : fmt(s.end);
  });
  const src = $derived(s ? new URL(`/ledger/document/?filename=${encodeURIComponent(s.path)}`, app.serverOrigin).href : "");

  const step = (d) => v && v.index + d >= 0 && v.index + d < v.list.length && (banks.viewer = { ...v, index: v.index + d });
  function back() {
    const account = v.account;
    banks.viewer = null;
    banks.panel = account;
  }
  function keys(e) {
    if (!v) return;
    if (e.key === "ArrowLeft") step(-1);
    else if (e.key === "ArrowRight") step(1);
    else if (e.key === "Escape") back();
  }
</script>

<svelte:window onkeydown={keys} />

{#if v && s}
  <div class="viewer">
    <div class="bar">
      <wa-button size="small" appearance="plain" onclick={back}>
        <wa-icon slot="start" name="arrow-left"></wa-icon>{shortName(v.account)}
      </wa-button>
      <span class="title">{label} <span class="muted small">{s.kind.toUpperCase()}</span></span>
      <span class="wa-cluster wa-gap-2xs">
        <wa-button size="small" appearance="plain" disabled={v.index === 0} onclick={() => step(-1)}
          ><wa-icon name="chevron-left" label={t("previous")}></wa-icon></wa-button
        >
        <span class="muted small">{v.index + 1} / {v.list.length}</span>
        <wa-button size="small" appearance="plain" disabled={v.index === v.list.length - 1} onclick={() => step(1)}
          ><wa-icon name="chevron-right" label={t("next")}></wa-icon></wa-button
        >
      </span>
    </div>
    {#key src}<iframe title={label} {src}></iframe>{/key}
  </div>
{/if}

<style>
  .viewer {
    position: fixed;
    inset: 0;
    z-index: 900;
    display: flex;
    flex-direction: column;
    background: var(--wa-color-surface-default);
  }
  .bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--wa-space-m);
    padding: var(--wa-space-xs) var(--wa-space-m);
    border-bottom: 1px solid var(--wa-color-surface-border);
  }
  .title {
    font-weight: var(--wa-font-weight-semibold);
  }
  .small {
    font-size: var(--wa-font-size-s);
  }
  iframe {
    flex: 1;
    border: none;
    width: 100%;
  }
</style>
