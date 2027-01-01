<script>
  // A field of an open form (EditForm.svelte): its label over the control, a line of help under it, and what to put
  // right, which a screen reader hears with the control.
  import EditError from "./EditError.svelte";
  /** `name` is what `edit` knows the field by. `type`: an input's, or "note" for a text of several lines; `short` for a
   *  figure. Anything else goes on the control. */
  let { edit, name, label, value = $bindable(), type = "text", optional = false, short = false, help = null, ...rest } = $props();
  const id = $derived(edit.idOf(name));
  const control = $derived.by(() => {
    const marks = edit.marks(name);
    const said = [help && `${id}-help`, marks["aria-describedby"]].filter(Boolean).join(" ");
    return { ...rest, ...marks, id, "aria-describedby": said || undefined };
  });
</script>

<div class="field">
  <label class="flabel" for={id}>{label}{#if optional}{" "}<small>optional</small>{/if}</label>
  {#if type === "note"}
    <textarea rows="2" {...control} bind:value></textarea>
  {:else}
    <input {type} autocomplete="off" {...control} class:short bind:value />
  {/if}
  {#if help}<span class="help" id="{id}-help">{help}</span>{/if}
  <EditError {edit} at={name} />
</div>

<style>
  .short { max-width: 120px; }
</style>
