<template>
  <section class="console-card"><slot /></section>
</template>

<style>
.console-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  padding: 10px;
  background: var(--panel);
  border: 1px solid var(--line);
  border-radius: 6px;
}
.console-card-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
  font-size: 11px;
}
.console-card-caption {
  color: var(--muted);
  font-size: 10px;
  line-height: 1.5;
}
</style>
