<script setup lang="ts">
import { inject } from 'vue';
import { fieldContext } from '../../lib/fieldContext';
const field = inject(fieldContext, undefined);
defineOptions({ inheritAttrs: false });
defineProps<{ modelValue?: string | number | null }>();
const emit = defineEmits<{ 'update:modelValue': [value: string] }>();
</script>

<template>
  <input
    class="ui-input"
    :aria-labelledby="field?.labelledby"
    v-bind="$attrs"
    :value="modelValue ?? ''"
    @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)"
  />
</template>
