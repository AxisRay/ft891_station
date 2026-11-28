<script setup lang="ts">
import { ref, watch } from 'vue';
import SettingsCard from '../ui/SettingsCard.vue';
import UiButton from '../ui/UiButton.vue';
import UiSelect from '../ui/UiSelect.vue';
import UiStatus from '../ui/UiStatus.vue';
import { useAction } from '../../composables/useAction';
import { request } from '../../lib/api';
import type { ReceiverState } from '../../types/settings';
const props = defineProps<{ state?: ReceiverState }>();
const emit = defineEmits<{ updated: [patch: Partial<ReceiverState>] }>();
const station = useAction('读取模式…');
const transmit = useAction('读取发射配置…');
const mode = ref('receive');
const enabled = ref(false);
const stationDirty = ref(false);
const transmitDirty = ref(false);
watch(
  () => props.state,
  (data) => {
    if (!data) return;
    if (!stationDirty.value) mode.value = data.station_mode;
    if (!transmitDirty.value) enabled.value = data.transmit_enabled;
  },
  { immediate: true },
);
const modes = [
  { value: 'receive', label: '仅接收模式' },
  { value: 'transceive', label: '收发模式' },
];
async function saveMode() {
  if (!props.state?.station_configurable) return;
  await station.run(async () => {
    await request('/api/station/settings', { body: { mode: mode.value } });
    stationDirty.value = false;
    emit('updated', { station_mode: mode.value as ReceiverState['station_mode'] });
  }, '工作模式已保存');
}
async function saveTransmit() {
  if (!props.state?.transmit_configurable) return;
  await transmit.run(
    async () => {
      const result = await request<{ enabled: boolean }>('/api/transmit/settings', {
        body: { enabled: enabled.value, trip_id: props.state?.transmit_trip?.id ?? null },
      });
      transmitDirty.value = false;
      emit('updated', {
        transmit_enabled: result.enabled,
        transmit_trip: result.enabled ? null : (props.state?.transmit_trip ?? null),
      });
    },
    enabled.value ? '发射许可已开启' : '发射许可已关闭',
  );
}
</script>
<template>
  <SettingsCard
    title="控制台模式"
    hint="仅接收模式可独立使用 SDR，禁止发射。收发模式需等待 FT-891 开机并连接后才显示频谱和瀑布；发射仍需单独开启下方许可。"
  >
    <div class="transmit-setting">
      <label for="stationMode">工作模式</label>
      <UiSelect
        id="stationMode"
        v-model="mode"
        :options="modes"
        :disabled="!state?.station_configurable || station.busy.value"
        @update:model-value="stationDirty = true"
      />
      <UiButton
        id="stationSave"
        :busy="station.busy.value"
        :disabled="!state?.station_configurable || !stationDirty"
        @click="saveMode"
      >
        保存工作模式
      </UiButton>
      <UiStatus id="stationMessage" :error="station.failed.value">
        {{
          state
            ? !state.station_configurable
              ? '当前无法持久化模式配置'
              : station.message.value === '读取模式…'
                ? state.station_mode === 'transceive'
                  ? '收发模式 · 等待电台在线后显示频谱'
                  : '仅接收模式 · SDR 可独立使用'
                : station.message.value
            : station.message.value
        }}
      </UiStatus>
    </div>
  </SettingsCard>
  <SettingsCard
    v-show="state?.station_mode === 'transceive'"
    title="发射许可"
    hint="默认关闭。关闭时服务端拒绝所有发射指令；开启后，远程页才会允许 PTT。请确认天线、驻波和发射条件后再开启。"
  >
    <div class="transmit-setting">
      <label class="transmit-toggle">
        <input
          id="transmitEnabled"
          v-model="enabled"
          type="checkbox"
          :disabled="!state?.transmit_configurable || transmit.busy.value"
          @change="transmitDirty = true"
        />
        <span>允许远程发射</span>
      </label>
      <UiButton
        id="transmitSave"
        variant="danger"
        :busy="transmit.busy.value"
        :disabled="!state?.transmit_configurable || !transmitDirty"
        @click="saveTransmit"
      >
        保存发射许可
      </UiButton>
      <UiStatus
        id="transmitMessage"
        :error="transmit.failed.value || Boolean(state?.transmit_trip && !state.transmit_enabled)"
      >
        {{
          state?.transmit_trip && !state.transmit_enabled
            ? state.transmit_trip.reason + '；需手动开启并保存'
            : transmit.message.value === '读取发射配置…' && state
              ? state.transmit_enabled
                ? '远程发射许可：已开启'
                : '远程发射许可：关闭（默认）'
              : transmit.message.value
        }}
      </UiStatus>
    </div>
  </SettingsCard>
</template>
