<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue';
import UiButton from '../components/ui/UiButton.vue';
import UiStatus from '../components/ui/UiStatus.vue';
import RigProfilesPanel from '../components/settings/RigProfilesPanel.vue';
import StationPanel from '../components/settings/StationPanel.vue';
import ReceiverPanel from '../components/settings/ReceiverPanel.vue';
import OutputPanel from '../components/settings/OutputPanel.vue';
import TimePanel from '../components/settings/TimePanel.vue';
import Ft8Panel from '../components/settings/Ft8Panel.vue';
import AccountPanel from '../components/settings/AccountPanel.vue';
import CatLogPanel from '../components/settings/CatLogPanel.vue';
import DeviceStatusPanel from '../components/settings/DeviceStatusPanel.vue';
import { useResource } from '../composables/useResource';
import { stationPath } from '../lib/api';
import type { ReceiverState } from '../types/settings';
const groups = [
  ['compare', '电台操作配置'],
  ['station', '收发与许可'],
  ['receiver', '接收参数'],
  ['audio', '发射音频'],
  ['ft8', 'FT8 通联'],
  ['time', '时间与同步'],
  ['account', '账号与安全'],
  ['logs', 'CAT 操作日志'],
  ['status', '设备状态'],
] as const;
function validGroup() {
  const key = location.hash.slice(1);
  return groups.some((group) => group[0] === key) ? key : 'compare';
}
const active = ref(validGroup());
const receiver = useResource<ReceiverState>('/api/sdr/settings', 2000);
function select(key: string) {
  active.value = key;
  history.replaceState(null, '', '#' + key);
}
function hashChanged() {
  active.value = validGroup();
}
function update(patch: Partial<ReceiverState>) {
  if (receiver.data.value) receiver.replace({ ...receiver.data.value, ...patch });
}
onMounted(() => window.addEventListener('hashchange', hashChanged));
onUnmounted(() => window.removeEventListener('hashchange', hashChanged));
</script>
<template>
  <main class="settings-page" :class="{ 'settings-page--wide': active === 'ft8' }">
    <header>
      <div>
        <h1>电台配置</h1>
        <p>电台、远程接收与系统设置</p>
      </div>
      <a :href="stationPath('/') || '/'">接收面板</a>
    </header>
    <UiStatus v-if="receiver.error.value" :error="true" class="settings-load-error">
      {{ receiver.error.value }}
    </UiStatus>
    <div class="settings-shell">
      <nav class="settings-nav" aria-label="配置分组">
        <UiButton
          v-for="[key, label] in groups"
          :key="key"
          :data-settings-group="key"
          :aria-controls="`settings-${key}`"
          :aria-current="active === key ? 'page' : undefined"
          :data-active="active === key ? '' : undefined"
          @click="select(key)"
        >
          {{ label }}
        </UiButton>
      </nav>
      <div class="settings-content">
        <div
          v-show="active === 'compare'"
          id="settings-compare"
          class="settings-group"
          aria-label="电台操作配置"
        >
          <RigProfilesPanel :active="active === 'compare'" />
        </div>
        <div
          v-show="active === 'station'"
          id="settings-station"
          class="settings-group"
          aria-label="收发与许可"
        >
          <StationPanel :state="receiver.data.value" @updated="update" />
        </div>
        <div
          v-show="active === 'receiver'"
          id="settings-receiver"
          class="settings-group"
          aria-label="接收参数"
        >
          <ReceiverPanel
            :state="receiver.data.value"
            :error="receiver.error.value"
            @updated="receiver.replace"
          />
        </div>
        <div
          v-show="active === 'audio'"
          id="settings-audio"
          class="settings-group"
          aria-label="发射音频"
        >
          <OutputPanel
            v-show="receiver.data.value?.station_mode === 'transceive'"
            :active="active === 'audio' && receiver.data.value?.station_mode === 'transceive'"
          />
        </div>
        <div
          v-show="active === 'ft8'"
          id="settings-ft8"
          class="settings-group"
          aria-label="FT8 通联记录"
        >
          <Ft8Panel :active="active === 'ft8'" />
        </div>
        <div
          v-show="active === 'time'"
          id="settings-time"
          class="settings-group"
          aria-label="时间与同步"
        >
          <TimePanel :active="active === 'time'" />
        </div>
        <div
          v-show="active === 'account'"
          id="settings-account"
          class="settings-group"
          aria-label="账号与安全"
        >
          <AccountPanel :active="active === 'account'" />
        </div>
        <div
          v-show="active === 'logs'"
          id="settings-logs"
          class="settings-group"
          aria-label="CAT 操作日志"
        >
          <CatLogPanel :active="active === 'logs'" />
        </div>
        <div
          v-show="active === 'status'"
          id="settings-status"
          class="settings-group"
          aria-label="设备状态"
        >
          <DeviceStatusPanel :state="receiver.data.value" />
        </div>
      </div>
    </div>
  </main>
</template>
