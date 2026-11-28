<script setup lang="ts">
import UiButton from '../ui/UiButton.vue';
</script>
<template>
  <section id="catReadback" class="cat-readback" aria-label="电台 CAT 回显" hidden>
    <div class="cat-readback-heading eyebrow">
      <span>FT-891 · CAT 回显</span>
      <span id="catReadbackStatus">待连接</span>
    </div>
    <div class="cat-frequency-line">
      <span id="catReadbackFrequency">--.---.---</span>
      <span class="unit">MHz</span>
    </div>
    <div class="cat-mode-line">
      <span id="catReadbackMode" class="mode">—</span>
      <span id="catReadbackWidth" class="width">— Hz</span>
    </div>
    <div class="cat-frontend-controls">
      <div>
        <UiButton
          id="rigIpoToggle"
          type="button"
          aria-pressed="false"
          disabled
          title="开启 IPO 时旁路前置放大器"
        >
          IPO · —
        </UiButton>
        <span id="rigIpoToggleFeedback" class="cat-switch-feedback" role="status">CAT —</span>
      </div>
      <div>
        <UiButton id="rigAttToggle" type="button" aria-pressed="false" disabled>ATT · —</UiButton>
        <span id="rigAttToggleFeedback" class="cat-switch-feedback" role="status">CAT —</span>
      </div>
    </div>
  </section>
</template>
