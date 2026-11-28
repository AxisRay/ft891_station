<script setup lang="ts">
import UiButton from '../ui/UiButton.vue';
</script>
<template>
  <section class="visuals" aria-label="实时频谱和瀑布图">
    <div class="plot-heading">
      <span>
        <i class="live-dot"></i>
        SPECTRUM
        <span class="muted">/ dBFS</span>
      </span>
      <span id="passbandLabel">接收带宽 —</span>
      <UiButton
        id="ft8Scope"
        class="ft8-scope-toggle"
        type="button"
        value="ft8"
        aria-label="切换 FT8 与全局频谱"
        aria-pressed="true"
        title="点击切换到全局频谱"
        hidden
      >
        <span class="ft8-scope-label">FT8</span>
        <i class="ft8-switch-track" aria-hidden="true"></i>
        <span class="ft8-scope-label">全局</span>
      </UiButton>
    </div>
    <div class="spectrum-wrap">
      <canvas id="spectrum" aria-label="实时频谱"></canvas>
      <div class="sdr-peak">
        <span>SDR 带内峰值</span>
        <strong id="sdrStrengthValue">— dBFS</strong>
      </div>
    </div>
    <div id="axis" class="axis">
      <span>—</span>
      <span>—</span>
      <span>—</span>
      <span>—</span>
      <span>—</span>
    </div>
    <div class="waterfall-wrap">
      <canvas id="waterfall" aria-label="按频率对齐的历史瀑布图"></canvas>
      <div class="waterfall-label">
        WATERFALL
        <span id="historyTime">等待数据</span>
      </div>
    </div>
    <div id="plotOverlay" class="plot-overlay">
      <strong id="overlayTitle">正在连接接收机</strong>
      <span id="overlayDetail">等待实时数据</span>
      <UiButton id="overlayAction" class="primary overlay-action" type="button" hidden>
        接管并开始接收
      </UiButton>
    </div>
  </section>
</template>
