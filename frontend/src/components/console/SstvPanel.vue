<script setup lang="ts">
import ConsoleCard from '../ui/ConsoleCard.vue';
import UiButton from '../ui/UiButton.vue';
import UiField from '../ui/UiField.vue';
import UiInput from '../ui/UiInput.vue';
import UiSelect from '../ui/UiSelect.vue';

const receiveModes = [
  { value: 'auto', label: '自动识别同步头' },
  { value: 'R36', label: 'Robot 36 · 手动同步' },
  { value: 'M2', label: 'Martin M2 · 手动同步' },
];
const transmitModes = [
  { value: 'M2', label: 'Martin M2 · 约 59 秒' },
  { value: 'R36', label: 'Robot 36 · 约 37 秒' },
];
</script>

<template>
  <section id="sstvPanel" class="sstv-panel" hidden aria-label="SSTV 图片收发">
    <div class="sstv-images">
      <ConsoleCard class="sstv-image-card" aria-label="接收图片">
        <header class="console-card-heading">
          <strong>接收图片</strong>
          <span class="console-card-caption">RX</span>
        </header>
        <div class="sstv-image-surface">
          <canvas id="sstvRx" width="320" height="256" aria-label="SSTV 接收图片"></canvas>
        </div>
        <div class="sstv-image-actions">
          <UiButton id="sstvSave" disabled>保存图片</UiButton>
          <UiButton id="sstvReset" variant="text">重新接收</UiButton>
        </div>
      </ConsoleCard>
      <ConsoleCard class="sstv-image-card" aria-label="待发图片">
        <header class="console-card-heading">
          <strong>待发图片</strong>
          <span id="sstvSize" class="console-card-caption">320 × 256</span>
        </header>
        <div class="sstv-image-surface">
          <canvas id="sstvTx" width="320" height="256" aria-label="SSTV 待发图片"></canvas>
        </div>
        <div class="sstv-image-actions"><UiButton id="sstvEdit" disabled>缩放和裁剪</UiButton></div>
      </ConsoleCard>
    </div>
    <ConsoleCard class="sstv-operations">
      <header class="console-card-heading">
        <strong>SSTV 操作</strong>
        <span class="console-card-caption">M2 / R36</span>
      </header>
      <div class="sstv-fields">
        <UiField id="sstvRxMode" v-slot="field" label="接收模式">
          <UiSelect :id="field.id" model-value="auto" :options="receiveModes" />
        </UiField>
        <UiField id="sstvMode" v-slot="field" label="发送模式">
          <UiSelect :id="field.id" model-value="M2" :options="transmitModes" />
        </UiField>
        <UiField id="sstvFile" v-slot="field" label="发送图片">
          <UiInput :id="field.id" type="file" accept="image/png,image/jpeg,image/webp" />
        </UiField>
      </div>
      <p class="console-card-caption">
        接收无需开启收听。错过同步头时选择手动同步；USB 建议带宽 3000 Hz。
      </p>
      <div class="sstv-actions">
        <UiButton id="sstvReceive">暂停接收</UiButton>
        <UiButton id="sstvSend" variant="secondary" disabled>发送图片</UiButton>
        <UiButton id="sstvStop" variant="danger" disabled>停止发送</UiButton>
      </div>
      <div class="sstv-state">
        <progress id="sstvProgress" max="256" value="0" aria-label="SSTV 收发进度"></progress>
        <p id="sstvStatus" role="status" aria-live="polite">等待接收</p>
        <p id="sstvAudioStatus" class="console-card-caption" role="status">等待服务端音频</p>
      </div>
    </ConsoleCard>
  </section>
</template>

<style scoped>
.sstv-panel {
  --control-height: 28px;
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(240px, 1fr);
  gap: 9px;
  min-width: 0;
  flex-shrink: 0;
}
.sstv-images {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px;
  min-width: 0;
}
.sstv-image-card {
  height: 100%;
}
.sstv-image-surface {
  display: flex;
  align-items: center;
  aspect-ratio: 5 / 4;
  overflow: hidden;
  border: 1px solid var(--line);
  border-radius: 4px;
  background: var(--control-field-bg);
}
.sstv-image-surface canvas {
  display: block;
  width: 100%;
  height: auto;
}
.sstv-panel p {
  margin: 0;
  overflow-wrap: anywhere;
}
.sstv-image-card > .console-card-caption {
  margin-top: auto;
}
.sstv-image-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: auto;
}
.sstv-fields {
  display: grid;
  gap: 8px;
}
.sstv-fields :deep(label) {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
  font-size: 10px;
  color: var(--muted);
}
.sstv-fields :deep(input),
.sstv-fields :deep(select) {
  width: 100%;
  min-width: 0;
}
.sstv-actions {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
}
.sstv-actions #sstvReceive {
  grid-column: 1 / -1;
}
.sstv-state {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-top: auto;
  padding-top: 8px;
  border-top: 1px solid var(--line);
  font-size: 10px;
  line-height: 1.5;
}
.sstv-state progress {
  appearance: none;
  width: 100%;
  height: 4px;
  overflow: hidden;
  border: 0;
  border-radius: 4px;
  background: var(--line);
  accent-color: var(--cyan);
}
.sstv-state progress::-webkit-progress-bar {
  background: var(--line);
}
.sstv-state progress::-webkit-progress-value {
  background: var(--cyan);
}
.sstv-state progress::-moz-progress-bar {
  background: var(--cyan);
}
@media (max-width: 700px) {
  .sstv-panel {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 400px) {
  .sstv-images {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
