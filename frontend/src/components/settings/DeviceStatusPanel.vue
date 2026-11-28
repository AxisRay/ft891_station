<script setup lang="ts">
import { computed } from 'vue';
import SettingsCard from '../ui/SettingsCard.vue';
import type { ReceiverState } from '../../types/settings';
const props = defineProps<{ state?: ReceiverState }>();
function formatHz(value: number) {
  if (value >= 1_000_000) return `${Number((value / 1_000_000).toFixed(3))} MHz`;
  if (value >= 1_000) return `${Number((value / 1_000).toFixed(3))} kHz`;
  return `${value} Hz`;
}
const rows = computed(() => {
  const s = props.state?.sdr;
  const ranges = s?.frequency_ranges?.length
    ? s.frequency_ranges.map(([low, high]) => `${formatHz(low)}–${formatHz(high)}`).join(' / ')
    : '—';
  return [
    ['SDR 驱动', s?.name || s?.driver || '—'],
    ['频率范围', ranges],
    ['连接', s?.online ? '已连接' : '离线'],
    ['当前采样率', s?.sample_rate ? `${s.sample_rate / 1000} kS/s` : '—'],
    ['有效跨度上限', s?.usable_span ? `${s.usable_span / 1000} kHz` : '—'],
    [
      'IQ 输入 / 处理',
      `${s?.iq_received_per_second ?? '—'} / ${s?.iq_processed_per_second ?? '—'} 点/秒`,
    ],
    ['软件队列丢样', String(s?.iq_queue_dropped ?? 0)],
    ['USB 丢样', String(s?.iq_usb_dropped ?? 0)],
    ['设备信息', s?.error || (s ? '正常' : '正在读取…')],
  ];
});
</script>
<template>
  <SettingsCard title="设备状态">
    <dl id="deviceStatus">
      <template v-for="[label, value] in rows" :key="label">
        <dt>{{ label }}</dt>
        <dd>{{ value }}</dd>
      </template>
    </dl>
  </SettingsCard>
</template>
