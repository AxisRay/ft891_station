<script setup lang="ts">
import ConsoleCard from '../ui/ConsoleCard.vue';
import UiInput from '../ui/UiInput.vue';
</script>
<template>
  <div id="ft8Panel" class="ft8-panel" hidden>
    <ConsoleCard class="ft8-card">
      <header class="console-card-heading">
        <strong>FT8 接收 · 全部</strong>
        <span id="ft8RxStatus">等待启动</span>
      </header>
      <div id="ft8All" class="ft8-list" role="log" aria-live="polite"></div>
    </ConsoleCard>
    <ConsoleCard class="ft8-card">
      <header class="console-card-heading">
        <strong>通联面板</strong>
        <span>成功通联自动写入 SQLite</span>
      </header>
      <div id="ft8QsoTraffic" class="ft8-list" role="log"></div>
    </ConsoleCard>
    <ConsoleCard class="ft8-card ft8-ops">
      <header class="console-card-heading ft8-operation-heading">
        <strong>FT8 操作</strong>
        <label class="ft8-auto-switch desktop-microphone">
          <span>自动通联</span>
          <input
            id="ft8AutoToggle"
            type="checkbox"
            role="switch"
            aria-label="自动通联"
            aria-controls="ft8Sequence"
            disabled
          />
        </label>
      </header>
      <div class="ft8-slot-status">
        <span id="ft8SlotLabel">等待音频 · 时隙 — / 15 s</span>
        <span id="ft8Cycle">发射周期：—</span>
      </div>
      <div
        id="ft8SlotProgress"
        class="ft8-slot-progress"
        role="progressbar"
        aria-label="FT8 UTC 时隙位置"
        aria-valuemin="0"
        aria-valuemax="15"
        aria-valuenow="0"
      >
        <i></i>
      </div>
      <div class="ft8-frequency-row">
        <label>
          波段
          <select id="ft8Preset" aria-label="常用 FT8 频率">
            <option value="">FT8</option>
            <option value="3573000" title="80 m · 3.573 MHz">80 m · 3.573 MHz</option>
            <option value="7074000" title="40 m · 7.074 MHz">40 m · 7.074 MHz</option>
            <option value="10136000" title="30 m · 10.136 MHz">30 m · 10.136 MHz</option>
            <option value="14074000" title="20 m · 14.074 MHz">20 m · 14.074 MHz</option>
            <option value="18100000" title="17 m · 18.100 MHz">17 m · 18.100 MHz</option>
            <option value="21074000" title="15 m · 21.074 MHz">15 m · 21.074 MHz</option>
            <option value="24915000" title="12 m · 24.915 MHz">12 m · 24.915 MHz</option>
            <option value="28074000" title="10 m · 28.074 MHz">10 m · 28.074 MHz</option>
            <option value="50313000" title="6 m · 50.313 MHz">6 m · 50.313 MHz</option>
            <option value="144174000" title="2 m · 144.174 MHz">2 m · 144.174 MHz</option>
          </select>
        </label>
        <div class="ft8-band-info">
          <output id="ft8PresetFrequency">— MHz</output>
          <p id="ft8TargetInfo"></p>
        </div>
      </div>
      <div class="ft8-target-row">
        <label>
          目标
          <input id="ft8Target" class="ui-input" readonly placeholder="未选择" />
        </label>
        <label>
          报告
          <input
            id="ft8Report"
            aria-label="信号报告 · dB"
            class="ui-input"
            type="number"
            min="-50"
            max="49"
            placeholder="—"
          />
        </label>
        <label>
          Hz
          <UiInput
            id="ft8AudioFrequency"
            aria-label="音频频率 · Hz"
            type="number"
            min="200"
            max="2950"
            :model-value="1500"
          />
        </label>
      </div>
      <div class="ft8-next-message">
        <span>下一条</span>
        <strong id="ft8NextMessage">—</strong>
        <button
          id="ft8Generate"
          type="button"
          class="ui-button text"
          aria-label="生成标准报文"
          title="生成标准报文"
        >
          ↻
        </button>
        <button
          id="ft8SequenceToggle"
          type="button"
          class="ui-button text"
          aria-expanded="true"
          aria-controls="ft8Sequence"
        >
          收起
        </button>
      </div>
      <div id="ft8Sequence" class="ft8-sequence" aria-label="FT8 通联序列"></div>
      <div class="ft8-auto-controls">
        <p id="ft8AutoStatus" role="status" aria-live="polite"></p>
        <p id="ft8TxStatus">等待选择目标</p>
      </div>
    </ConsoleCard>
  </div>
</template>
