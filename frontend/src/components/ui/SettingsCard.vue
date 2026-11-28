<script setup lang="ts">
defineProps<{ title: string; hint?: string }>();
</script>
<template>
  <section class="settings-card">
    <h2>{{ title }}</h2>
    <p v-if="hint" class="hint">{{ hint }}</p>
    <slot />
  </section>
</template>
