<script setup lang="ts">
withDefaults(
  defineProps<{
    type?: 'button' | 'submit' | 'reset';
    variant?: 'primary' | 'danger' | 'secondary' | 'text';
    busy?: boolean;
    disabled?: boolean;
  }>(),
  { type: 'button', busy: false, disabled: false },
);
</script>

<template>
  <button
    class="ui-button"
    :type="type"
    :class="variant"
    :disabled="disabled || busy"
    :aria-busy="busy || undefined"
  >
    <slot />
  </button>
</template>
