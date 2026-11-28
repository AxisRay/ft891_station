<script setup lang="ts"></script>
<template>
  <section class="readout">
    <div class="frequency-block">
      <div class="eyebrow">
        <span id="source">FT-891 · VFO A</span>
        <span id="band">40m</span>
      </div>
      <div class="frequency-line">
        <span id="frequency">--.---.---</span>
        <input
          id="frequencyEdit"
          class="frequency-edit"
          type="text"
          inputmode="decimal"
          aria-label="直接输入接收频率，单位 MHz"
          hidden
        />
        <span class="unit">MHz</span>
      </div>
    </div>
    <div class="mode-block">
      <span id="mode" class="mode">—</span>
      <span id="width" class="width">— Hz</span>
      <span id="estimated" class="estimated">估算带宽</span>
    </div>
    <div class="rx-block">
      <span id="rx" class="rx">—</span>
      <span id="operation">电台联动</span>
    </div>
  </section>
</template>
