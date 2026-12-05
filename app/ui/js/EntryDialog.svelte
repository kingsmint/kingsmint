<!-- A short form of one task (AssetEntry.svelte, TradeEntry.svelte) in a dialog in the middle of the window, wherever
     its button was: the page under it does not move. The form's own heading names it; Esc, a click beside it or its
     Cancel closes it. -->
<script>
  // done(null): closed without a save; children: the form, which calls done itself
  let { done, children } = $props();
</script>

<wa-dialog open without-header light-dismiss style="--width: min(44rem, 95vw)"
  onwa-after-hide={(e) => e.target === e.currentTarget && done(null)}>
  {@render children()}
</wa-dialog>
