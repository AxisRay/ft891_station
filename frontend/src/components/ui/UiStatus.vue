<script setup lang="ts">
defineProps<{ error?: boolean }>();
</script>
<template>
  <span role="status" aria-live="polite" :class="{ error }"><slot /></span>
</template>
