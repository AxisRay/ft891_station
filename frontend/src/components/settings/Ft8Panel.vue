<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue';
import SettingsCard from '../ui/SettingsCard.vue';
import UiButton from '../ui/UiButton.vue';
import UiField from '../ui/UiField.vue';
import UiInput from '../ui/UiInput.vue';
import UiStatus from '../ui/UiStatus.vue';
import LogTable from '../ui/LogTable.vue';
import { useResource } from '../../composables/useResource';
import { useAction } from '../../composables/useAction';
import { request, stationPath } from '../../lib/api';
import type { Ft8Profile, Ft8Record } from '../../types/settings';
const props = defineProps<{ active: boolean }>();
const loaded = ref(false);
const action = useAction('读取 FT8 配置…');
const resource = useResource<Ft8Profile>(
  '/api/ft8/settings',
  10000,
  () => props.active && !loaded.value && !action.busy.value,
);
const log = useResource<{ records: Ft8Record[] }>('/api/ft8/log', 10000, () => props.active);
const form = reactive<Ft8Profile>({
  callsign: '',
  grid: '',
  location: '',
  antenna: '',
  operator: '',
  equipment: '',
});
watch(resource.data, (data) => {
  if (data && !loaded.value) {
    Object.assign(form, data);
    loaded.value = true;
    action.message.value = 'FT8 资料已读取';
  }
});
const fields: {
  key: keyof Ft8Profile;
  id: string;
  label: string;
  max: number;
  placeholder?: string;
}[] = [
  { key: 'callsign', id: 'ft8Callsign', label: '本机呼号', max: 16 },
  { key: 'grid', id: 'ft8OwnGrid', label: '网格定位', max: 8 },
  {
    key: 'location',
    id: 'ft8Location',
    label: '位置',
    max: 120,
    placeholder: '城市、区域或定位说明',
  },
  { key: 'antenna', id: 'ft8Antenna', label: '天线', max: 120, placeholder: '天线类型与架设信息' },
  { key: 'operator', id: 'ft8Operator', label: '操作员', max: 80 },
  {
    key: 'equipment',
    id: 'ft8Equipment',
    label: '设备',
    max: 120,
    placeholder: '收发机及功放信息',
  },
];
const columns = [
  'UTC',
  '呼号',
  '国家',
  '本机网格',
  '对端网格',
  '位置',
  '天线',
  '设备',
  '频率',
  '设定功率',
  '本机解码 SNR · dB',
  '对端反馈 SNR · dB',
  '已发',
  '已收',
].map((label, index) => ({ key: String(index), label }));
const rows = computed(() =>
  (log.data.value?.records ?? []).map((row, index) => ({
    key: row.id ?? `${row.utc}-${row.callsign}-${index}`,
    cells: [
      row.utc,
      row.callsign,
      row.country,
      row.grid,
      row.peer_grid,
      row.location,
      row.antenna,
      row.equipment,
      row.frequency ? `${(row.frequency / 1e6).toFixed(3)} MHz` : '—',
      row.power_w == null ? '—' : `${row.power_w} W`,
      formatSnr(row.signal_snr, -60, 50),
      formatSnr(row.peer_snr, -50, 49),
      row.sent,
      row.received,
    ].map((value) => value || '—'),
  })),
);
function formatSnr(value: number | null | undefined, min: number, max: number) {
  return value != null && Number.isFinite(value) && value >= min && value <= max
    ? `${value >= 0 ? '+' : ''}${value} dB`
    : '—';
}
async function save() {
  await action.run(async () => {
    const body = Object.fromEntries(
      Object.entries(form).map(([key, value]) => [
        key,
        ['callsign', 'grid'].includes(key) ? value.trim().toUpperCase() : value.trim(),
      ]),
    );
    const data = await request<Ft8Profile>('/api/ft8/settings', { body });
    Object.assign(form, data);
  }, '固定 FT8 通联资料已保存');
}
async function exportAdif() {
  await action.run(async () => {
    const response = await fetch(stationPath('/api/ft8/log.adi'), { cache: 'no-store' });
    if (!response.ok) {
      let detail = `导出失败 (${response.status})`;
      try {
        const body = (await response.json()) as { detail?: string };
        if (body.detail) detail = body.detail;
      } catch {
        // Non-JSON response
      }
      throw new Error(detail);
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = 'ft8-qso-log.adi';
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }, '已导出 ADIF（GridTracker 可直接导入）');
}
</script>
<template>
  <SettingsCard
    title="FT8 本机资料"
    hint="完成通联后自动记录双方信息。本机解码 SNR 表示本机接收对端的信号质量；对端反馈 SNR 来自对端发送的信号报告，表示对端接收本机的信号质量。缺少的历史信息显示“—”。"
  >
    <form id="ft8SettingsForm" @submit.prevent="save">
      <div class="settings-grid settings-grid--two">
        <UiField
          v-for="field in fields"
          :key="field.key"
          :id="field.id"
          :label="field.label"
          v-slot="control"
        >
          <UiInput
            :id="control.id"
            v-model="form[field.key]"
            type="text"
            :maxlength="field.max"
            :placeholder="field.placeholder"
            autocomplete="off"
            :disabled="action.busy.value || !loaded"
          />
        </UiField>
      </div>
      <div class="settings-actions">
        <UiButton
          id="ft8SettingsSave"
          type="submit"
          variant="primary"
          :busy="action.busy.value"
          :disabled="!loaded"
        >
          保存 FT8 资料
        </UiButton>
        <UiButton id="ft8LogRefresh" @click="log.refresh">刷新通联记录</UiButton>
        <UiButton id="ft8LogExport" :busy="action.busy.value" @click="exportAdif">
          导出 ADIF (GridTracker)
        </UiButton>
        <UiStatus
          id="ft8SettingsMessage"
          :error="action.failed.value || Boolean(resource.error.value || log.error.value)"
        >
          {{ resource.error.value || log.error.value || action.message.value }}
        </UiStatus>
      </div>
    </form>
    <LogTable
      label="成功 FT8 通联记录"
      nowrap
      :columns="columns"
      :rows="rows"
      empty="暂无自动记录的成功通联"
    />
  </SettingsCard>
</template>
