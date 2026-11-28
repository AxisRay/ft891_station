<script setup lang="ts">
import UiButton from '../ui/UiButton.vue';
</script>
<template>
  <footer class="toolbar">
    <div class="device-status">
      <span id="catStatus" class="device">● CAT</span>
      <span id="sdrStatus" class="device">● SDR</span>
    </div>
    <label class="span-label">
      显示跨度
      <select id="span">
        <option value="12000">12 kHz</option>
        <option value="24000">24 kHz</option>
        <option value="48000">48 kHz</option>
        <option value="96000">96 kHz</option>
        <option value="192000" selected>192 kHz</option>
      </select>
    </label>
    <div class="color-range" aria-label="频谱和瀑布图颜色映射范围">
      <output id="colorLowValue">−120 dB</output>
      <div id="colorRange" class="dual-range">
        <div class="range-track"><i id="rangeFill"></i></div>
        <UiButton
          id="colorLowThumb"
          class="range-thumb"
          type="button"
          role="slider"
          aria-label="颜色映射下限 dBFS"
          data-bound="low"
        ></UiButton>
        <UiButton
          id="colorHighThumb"
          class="range-thumb"
          type="button"
          role="slider"
          aria-label="颜色映射上限 dBFS"
          data-bound="high"
        ></UiButton>
      </div>
      <output id="colorHighValue">−60 dB</output>
      <UiButton
        id="colorAuto"
        class="color-auto"
        type="button"
        title="根据当前显示的信号重新计算频谱和瀑布图范围"
      >
        自适应
      </UiButton>
    </div>
    <UiButton id="fullscreen" class="icon-button" title="全屏显示" aria-label="全屏显示">
      ⛶
    </UiButton>
  </footer>
</template>
