<script setup lang="ts"></script>
<template>
  <section class="telemetry-strip" aria-label="电台实时表头与解调音频">
    <div class="telemetry-meter">
      <span>电台信号强度</span>
      <strong id="meterSValue">—</strong>
      <meter id="meterS" min="0" max="255" value="0" aria-label="电台信号强度"></meter>
    </div>
    <div class="telemetry-meter">
      <span>驻波 · SWR · 3s 峰值</span>
      <strong id="meterSwrValue">—</strong>
      <meter id="meterSwr" min="1" max="5" value="1" aria-label="最近三秒驻波比峰值"></meter>
    </div>
    <div class="telemetry-meter">
      <span>实时功率 · PO</span>
      <strong id="meterPowerValue">—</strong>
      <meter id="meterPower" min="0" max="255" value="0" aria-label="实时功率原始表头"></meter>
    </div>
    <div class="demod-spectrum">
      <div>
        <span id="audioSpectrumTitle">SDR 解调音频</span>
        <small id="demodAudioStatus"></small>
      </div>
      <canvas id="demodAudioCanvas" aria-label="所选听音来源的音频频谱，0 至 6 kHz"></canvas>
      <div class="demod-axis">
        <span>0</span>
        <span>3 kHz</span>
        <span>6 kHz</span>
      </div>
    </div>
  </section>
</template>
