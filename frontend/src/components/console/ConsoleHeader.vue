<script setup lang="ts">
import UiButton from '../ui/UiButton.vue';
import { stationPath } from '../../lib/api';
</script>
<template>
  <header class="topline">
    <div class="brand">
      <span class="brand-icon">▥</span>
      <span class="brand-name" title="FT891 STATION">FT891 STATION</span>
    </div>
    <div class="top-status">
      <div class="header-actions">
        <UiButton id="rigPower" class="rig-power" type="button" disabled hidden>891 电源</UiButton>
        <a class="settings-link" :href="stationPath('/settings')" target="_blank" rel="noopener">
          配置
        </a>
        <UiButton id="logout" class="auth-logout" type="button">退出</UiButton>
      </div>
      <div class="header-metrics">
        <span id="demo" class="demo" hidden>模拟信号</span>
        <span id="connection" class="connection">连接中</span>
        <span id="latency" class="latency" title="浏览器与服务端的 WebSocket 往返延迟">— ms</span>
        <span class="traffic-rates" title="当前页面音频与频谱数据速率">
          <span id="trafficDown">↓ 0 B/s</span>
          <span id="trafficUp">↑ 0 B/s</span>
        </span>
        <UiButton
          id="clock"
          class="server-clock"
          popovertarget="serverTimePanel"
          aria-label="服务器时间与 NTP 同步"
        >
          --:--:--
        </UiButton>
        <div id="serverTimePanel" class="server-time-panel" popover="auto" aria-label="服务器时间">
          <h2>服务器时间</h2>
          <dl>
            <dt>时区</dt>
            <dd id="serverTimeZone">—</dd>
            <dt>NTP 服务器</dt>
            <dd id="serverNtpHost">—</dd>
            <dt>与 NTP 偏差</dt>
            <dd id="serverTimeOffset">—</dd>
            <dt>同步状态</dt>
            <dd id="serverTimeState">—</dd>
          </dl>
          <p id="serverTimeMessage" role="status"></p>
          <div class="server-time-actions">
            <UiButton id="serverTimeCheck" variant="secondary">重新测量</UiButton>
            <UiButton id="serverTimeSync" variant="primary" disabled>立即校准</UiButton>
            <a :href="stationPath('/settings#time')" target="_blank" rel="noopener">时间配置</a>
          </div>
        </div>
      </div>
    </div>
  </header>
</template>
