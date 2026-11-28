<script setup lang="ts">
import UiButton from '../ui/UiButton.vue';
</script>
<template>
  <section id="txPanel" class="tx-panel" aria-label="发射控制">
    <UiButton
      id="txDrawerToggle"
      class="tx-drawer-toggle"
      type="button"
      aria-expanded="false"
      aria-controls="txDrawerBody"
    >
      <span>收发控制 · PTT</span>
      <span id="txDrawerHint">展开 ▴</span>
    </UiButton>
    <div id="txDrawerBody" class="tx-drawer-body">
      <small id="microphoneStatus" hidden></small>
      <div class="tx-heading">
        <strong>收发控制</strong>
        <label class="desktop-microphone">
          <input id="desktopMicrophone" type="checkbox" aria-label="发射开关" />
          发射开关
        </label>
        <span id="txReady">CAT 待连接</span>
      </div>
      <div class="tx-output-level">
        <div class="tx-output-heading">
          <span>发送音量</span>
          <span id="txOutputValue">— dBFS</span>
        </div>
        <div
          id="txOutputBar"
          class="tx-output-bar"
          role="meter"
          aria-label="树莓派写入声卡的 PCM 音频电平，dBFS"
          aria-valuemin="-60"
          aria-valuemax="0"
          aria-valuenow="-60"
        >
          <i id="txOutputFill"></i>
        </div>
        <div class="tx-output-notes">
          <span id="txOutputStatus">等待发射</span>
          <span id="txMixerStatus"></span>
        </div>
      </div>
      <UiButton id="ptt" class="ptt-button" type="button" disabled>按住发射</UiButton>
      <div class="tx-meta">
        <span>发射计时</span>
        <strong id="txTimer">00:00 / 01:00</strong>
      </div>
      <UiButton
        id="powerDrawerToggle"
        class="power-drawer-toggle"
        type="button"
        aria-expanded="false"
        aria-controls="rfPowerControls"
      >
        <span>功率设置</span>
        <span id="powerDrawerHint">展开 ▴</span>
      </UiButton>
      <div id="rfPowerControls" class="rf-power-control">
        <label for="rfPower">
          发射功率
          <output id="rfPowerValue">— W</output>
        </label>
        <input id="rfPower" type="range" min="5" max="100" step="1" value="5" disabled />
        <div class="power-presets" aria-label="常用发射功率">
          <UiButton type="button" data-watts="5" disabled>5W</UiButton>
          <UiButton type="button" data-watts="15" disabled>15W</UiButton>
          <UiButton type="button" data-watts="30" disabled>30W</UiButton>
          <UiButton type="button" data-watts="50" disabled>50W</UiButton>
          <UiButton type="button" data-watts="100" disabled>100W</UiButton>
        </div>
        <small id="rfPowerStatus" hidden>等待电台功率回读</small>
      </div>
      <small id="txMessage" hidden>发射仅在 FT-891 联机并持有控制权时可用。</small>
    </div>
  </section>
</template>
