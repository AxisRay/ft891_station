<script setup lang="ts">
import UiButton from '../ui/UiButton.vue';
</script>
<template>
  <section id="audioProcessingPanel" class="audio-processing-panel" aria-label="音频处理">
    <div class="audio-processing-heading"><strong>音频处理</strong></div>
    <div class="audio-source-control">
      <span>听音来源</span>
      <input id="audioSource" type="hidden" value="sdr" />
      <div class="audio-source-buttons" role="group" aria-label="听音来源">
        <UiButton id="audioSourceSdr" type="button" data-audio-source="sdr" aria-pressed="true">
          SDR 解调
        </UiButton>
        <UiButton
          id="audioSourceRig"
          type="button"
          data-audio-source="rig"
          aria-pressed="false"
          disabled
        >
          电台声音
        </UiButton>
      </div>
    </div>
    <UiButton id="listen" class="audio-listen" type="button" aria-pressed="false">
      开始收听
    </UiButton>
    <label class="volume-label audio-volume">
      音量
      <input id="volume" type="range" min="0" max="1" step="0.01" value="0.55" />
    </label>
    <label class="noise-label audio-noise-label">
      降噪
      <div class="noise-control">
        <UiButton id="noiseReduction" type="button" value="1" aria-pressed="true">
          降噪 · 开
        </UiButton>
        <span class="noise-caret" aria-hidden="true">▾</span>
        <select id="noiseMode" aria-label="选择降噪模式">
          <option value="rnnoise">RNNoise</option>
          <option value="wiener">Wiener</option>
          <option value="emnr">WDSP EMNR</option>
          <option value="nnr">WDSP NNR</option>
        </select>
      </div>
    </label>
    <label id="wienerStrengthLabel" class="wiener-strength audio-wiener" hidden>
      <span class="wiener-label-row">
        <span>Wiener 强度</span>
        <span id="wienerStrengthValue">25%</span>
      </span>
      <input id="wienerStrength" type="range" min="0" max="100" step="1" value="25" />
    </label>
    <div id="rigDnrControl" class="audio-noise-label" hidden>
      <UiButton id="rigDnrToggle" type="button" aria-pressed="false" disabled>DNR · —</UiButton>
      <label class="wiener-strength">
        <span class="wiener-label-row">
          <span>DNR 档位</span>
          <span id="rigDnrValue">—</span>
        </span>
        <input id="rigDnrLevel" type="range" min="1" max="15" step="1" value="1" disabled />
      </label>
    </div>
  </section>
</template>
