<!-- The note for a user without a subscription who looks at the banks ("Connect a bank", "How it works"): the days
     could come from the bank by themselves; the subscription is being prepared. -->
<script>
  import { banks } from "./banks.svelte.js";
  import { t } from "./i18n.js";

  function closed(e) {
    if (e.target === e.currentTarget) banks.offer = false;
  }
</script>

<wa-dialog label={t("offerDialogHead")} open={banks.offer} onwa-after-hide={closed} style="--width: 30rem">
  <div class="wa-stack wa-gap-s">
    <p>{t("offerDialogText")}</p>
    <p>{t("offerDialogSoon")}</p>
  </div>
  <wa-button slot="footer" variant="brand" onclick={() => (banks.offer = false)}>{t("understood")}</wa-button>
</wa-dialog>
