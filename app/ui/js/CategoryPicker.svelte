<!-- Picks an account by typing: the words in any order, without accents ("potr jedl" finds Expenses:Food:Groceries
     when it is named so). Empty, it offers the payee's categories, the ones picked last (kept in the app's settings, so
     also after a restart), then the most used lately (`used`, the server's). ↑ ↓ move, Enter picks, Esc or a click
     elsewhere closes. -->
<script>
  import { accountName, fullLabel } from "./accounts.js";
  import { app } from "./app.svelte.js";
  import { t } from "./i18n.js";
  import { invoke } from "./util.js";

  let { accounts, suggested = [], used = [], value = "", pick, cancel } = $props();
  const recent = $derived(app.appSettings.pickedCategories ?? []); // the accounts picked last, the last first
  let query = $state("");
  let at = $state(0);
  let input;

  const norm = (s) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
  const categories = $derived(accounts.filter((a) => /^(Expenses|Income):/.test(a)));
  const list = $derived.by(() => {
    const words = norm(query).split(/\s+/).filter(Boolean);
    if (!words.length)
      return [...new Set([...suggested, ...recent, ...used, ...categories])]
        .filter((a) => a !== value && categories.includes(a))
        .slice(0, 8);
    const last = (a) => norm(a.split(":").at(-1));
    return accounts
      .filter((a) => words.every((w) => norm(a).includes(w)))
      .sort((x, y) => last(y).startsWith(words[0]) - last(x).startsWith(words[0]) || x.localeCompare(y))
      .slice(0, 8);
  });
  $effect(() => {
    list;
    at = 0;
  });
  $effect(() => input.focus());

  function choose(a) {
    app.appSettings = { ...app.appSettings, pickedCategories: [a, ...recent.filter((x) => x !== a)].slice(0, 20) };
    invoke("save_app_settings", { settings: app.appSettings });
    pick(a);
  }
  function key(e) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      at = (at + (e.key === "ArrowDown" ? 1 : list.length - 1)) % Math.max(list.length, 1);
    } else if (e.key === "Enter" && list[at]) {
      e.preventDefault();
      choose(list[at]);
    } else if (e.key === "Escape") {
      e.preventDefault(); // nor the dialog's: a modal <dialog> takes an Esc nobody prevented as its cancel
      e.stopPropagation(); // not the overview's Esc, which goes one level up
      cancel();
    }
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="picker" onclick={(e) => e.stopPropagation()}>
  <!-- the list in the top layer (wa-popup): not cut off by a dialog or a table cell around the field -->
  <wa-popup active placement="bottom-start" distance="2" flip shift auto-size="vertical">
  <input
    slot="anchor"
    bind:this={input}
    bind:value={query}
    type="text"
    placeholder={value || t("pickCategory")}
    aria-label={t("pickCategory")}
    onkeydown={key}
    onblur={cancel}
  />
  <ul role="listbox">
    {#each list as a, i (a)}
      <li title={a} role="option" aria-selected={i === at} class:on={i === at} onmousedown={(e) => (e.preventDefault(), choose(a))}>
        <b>{accountName(a)}</b> <span class="muted">{fullLabel(a)}</span>
      </li>
    {:else}
      <li class="muted">{t("noAccount")}</li>
    {/each}
  </ul>
  </wa-popup>
</div>
