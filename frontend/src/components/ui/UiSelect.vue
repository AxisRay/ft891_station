<script setup lang="ts">
import { inject } from 'vue';
import { fieldContext } from '../../lib/fieldContext';
const field = inject(fieldContext, undefined);
defineOptions({ inheritAttrs: false });
defineProps<{
  modelValue: string | number;
  options: readonly { value: string | number; label: string }[];
}>();
const emit = defineEmits<{ 'update:modelValue': [value: string] }>();
</script>

<template>
  <select
    :aria-labelledby="field?.labelledby"
    v-bind="$attrs"
    :value="modelValue"
    @change="emit('update:modelValue', ($event.target as HTMLSelectElement).value)"
  >
    <option v-for="option in options" :key="option.value" :value="option.value">
      {{ option.label }}
    </option>
  </select>
</template>
