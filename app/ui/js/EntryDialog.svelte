<!-- A short form of one task (AssetEntry.svelte, TradeEntry.svelte) in a dialog in the middle of the window, wherever
     its button was: the page under it does not move. The form's own heading names it; Esc, a click beside it or its
     Cancel closes it. -->
<script>
  // done(null): closed without a save; children: the form, which calls done itself; width: as wide as the form needs;
  // dismiss: false keeps it open on a click beside it (a form with much input, such as a receipt)
  let { done, children, width = "44rem", dismiss = true } = $props();
</script>

<!-- light-dismiss as an attribute, which counts by being there: "false" would turn it on -->
<wa-dialog open without-header light-dismiss={dismiss || null} style="--width: min({width}, 95vw)"
  onwa-after-hide={(e) => e.target === e.currentTarget && done(null)}>
  {@render children()}
</wa-dialog>
