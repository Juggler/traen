<script>
  // What to put right, said where it is: at a field, or where a write that did not land was pressed (editInPlace.svelte.js).
  let { edit, at } = $props();
</script>

{#if edit.view.error?.at === at}<p class="err" role="alert" id={edit.idOf(`err-${at}`)}>{edit.view.error.text}</p>{/if}

<style>
  .err { margin: 0; font: 500 var(--fs-meta)/1.4 var(--font-ui); color: var(--missed); }
</style>
