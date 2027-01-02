<!-- A labelled slider with its value; `onchange` is called when the operator lets go. -->
<script lang="ts">
  let { label, value, min, max, step = 1, text = String(value), disabled = false, onchange, oninput }: {
    label: string; value: number; min: number; max: number; step?: number; text?: string; disabled?: boolean;
    onchange?: (v: number) => void; oninput?: (v: number) => void;
  } = $props();
</script>

<label class="slider" class:disabled>
  <span class="head"><span class="label">{label}</span><span class="mono value">{text}</span></span>
  <input type="range" {min} {max} {step} {value} {disabled} aria-label={label}
    oninput={(e) => oninput?.(Number(e.currentTarget.value))}
    onchange={(e) => onchange?.(Number(e.currentTarget.value))} />
</label>

<style>
  .slider {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .head {
    display: flex;
    justify-content: space-between;
    gap: 8px;
  }
  .value {
    font-size: 0.8rem;
    white-space: nowrap;
  }
  .disabled {
    opacity: 0.5;
  }
</style>
