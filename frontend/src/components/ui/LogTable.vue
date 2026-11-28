<script setup lang="ts">
defineProps<{
  label: string;
  nowrap?: boolean;
  columns: readonly { key: string; label: string }[];
  rows: readonly { key: string | number; cells: readonly string[]; error?: boolean }[];
  empty: string;
}>();
</script>
<template>
  <div class="cat-log-scroll" tabindex="0" :aria-label="label">
    <table class="cat-log-table" :class="{ 'log-table-nowrap': nowrap }">
      <thead>
        <tr>
          <th v-for="column in columns" :key="column.key" scope="col">{{ column.label }}</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="row.key" :class="{ 'cat-log-error': row.error }">
          <td v-for="(cell, index) in row.cells" :key="index">{{ cell }}</td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="columns.length">{{ empty }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
