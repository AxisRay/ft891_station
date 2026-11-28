<script setup lang="ts">
import { provide, useId } from 'vue';
import { fieldContext } from '../../lib/fieldContext';
const props = defineProps<{ label: string; hint?: string; id?: string }>();
const generatedId = useId();
const inputId = props.id || `field-${generatedId}`;
provide(fieldContext, { labelledby: `${inputId}-label` });
</script>

<template>
  <label :for="inputId">
    <span :id="`${inputId}-label`">{{ label }}</span>
    <slot
      :id="inputId"
      :labelledby="`${inputId}-label`"
      :describedby="hint ? `${inputId}-hint` : undefined"
    />
    <small v-if="hint" :id="`${inputId}-hint`">{{ hint }}</small>
  </label>
</template>
