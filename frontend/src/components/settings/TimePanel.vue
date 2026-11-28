<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue';
import SettingsCard from '../ui/SettingsCard.vue';
import UiButton from '../ui/UiButton.vue';
import UiInput from '../ui/UiInput.vue';
import UiField from '../ui/UiField.vue';
import UiStatus from '../ui/UiStatus.vue';
import { useResource } from '../../composables/useResource';
import { useAction } from '../../composables/useAction';
import { request } from '../../lib/api';
interface TimeState {
  ntp_server: string;
  timezone: string;
  configurable: boolean;
  synchronized: boolean | null;
  source?: 'system' | 'ntp_auto' | 'ntp_manual';
  applied_offset_ms?: number;
  auto_threshold_ms?: number;
  error?: string;
  message?: string;
  offset_ms?: number;
}
const props = defineProps<{ active: boolean }>();
const action = useAction('');
const resource = useResource<TimeState>(
  '/api/time',
  30000,
  () => props.active && !action.busy.value,
);
const form = reactive({ ntp_server: '', timezone: '' });
const dirty = ref(false);
const measurement = ref('尚未测量');
watch(resource.data, (data) => {
  if (data && !dirty.value) {
    form.ntp_server = data.ntp_server;
    form.timezone = data.timezone;
  }
});
const sourceLabel = computed(() => {
  const data = resource.data.value;
  if (!data) return '正在读取…';
  if (data.source === 'ntp_auto') {
    const off = data.applied_offset_ms ?? 0;
    return `NTP 自动校准（补偿 ${off >= 0 ? '+' : ''}${off.toFixed(1)} ms）`;
  }
  if (data.source === 'ntp_manual') {
    const off = data.applied_offset_ms ?? 0;
    return `NTP 手动校准（补偿 ${off >= 0 ? '+' : ''}${off.toFixed(1)} ms）`;
  }
  if (data.synchronized === true) return '使用系统时间（已校验）';
  if (data.synchronized === false) return '使用系统时间（偏差较大，建议校准）';
  return '使用系统时间';
});
async function save() {
  await action.run(async () => {
    const result = await request<TimeState>('/api/time/settings', { body: form, timeout: 20000 });
    dirty.value = false;
    measurement.value = '尚未测量';
    resource.replace(result);
  }, '已保存时区与 NTP 服务器');
}
async function check() {
  await action.run(async () => {
    const result = await request<TimeState>('/api/time/check', { body: {}, timeout: 20000 });
    measurement.value = `${(result.offset_ms ?? 0) >= 0 ? '+' : ''}${result.offset_ms?.toFixed(1)} ms`;
    resource.replace(result);
  }, '测量完成；正值表示应用时钟落后于 NTP');
}
async function sync() {
  await action.run(async () => {
    const result = await request<TimeState>('/api/time/sync', { body: {}, timeout: 20000 });
    resource.replace(result);
    const residual = result.offset_ms ?? 0;
    measurement.value = `${residual >= 0 ? '+' : ''}${residual.toFixed(1)} ms`;
  }, '已完成应用时钟校准（不修改宿主机系统时间）');
}
</script>
<template>
  <SettingsCard
    title="应用时钟与 NTP 校准"
    hint="默认使用系统时间；检测到偏差超过阈值（默认 250 ms）时自动校准，也可手动立即校准。仅在应用内部跟踪偏移，不修改宿主机时间；显示时区不影响 FT8 的 UTC 时隙。"
  >
    <div class="settings-grid">
      <UiField id="ntpServer" label="NTP 服务器">
        <UiInput
          id="ntpServer"
          v-model="form.ntp_server"
          placeholder="pool.ntp.org"
          maxlength="253"
          :disabled="action.busy.value"
          @input="dirty = true"
        />
      </UiField>
      <UiField id="timeZone" label="显示时区（IANA）">
        <UiInput
          id="timeZone"
          v-model="form.timezone"
          list="timeZones"
          placeholder="Asia/Shanghai"
          maxlength="100"
          :disabled="action.busy.value"
          @input="dirty = true"
        />
        <datalist id="timeZones">
          <option value="Asia/Shanghai" />
          <option value="Asia/Hong_Kong" />
          <option value="Asia/Tokyo" />
          <option value="UTC" />
          <option value="Europe/London" />
          <option value="America/New_York" />
          <option value="America/Los_Angeles" />
        </datalist>
      </UiField>
    </div>
    <p class="settings-hint">{{ sourceLabel }} · 与 NTP 残余偏差：{{ measurement }}</p>
    <div class="settings-actions">
      <UiButton
        variant="primary"
        :disabled="!dirty || !resource.data.value?.configurable"
        :busy="action.busy.value"
        @click="save"
      >
        保存时间配置
      </UiButton>
      <UiButton
        :disabled="dirty || !resource.data.value?.configurable"
        :busy="action.busy.value"
        @click="sync"
      >
        立即校准
      </UiButton>
      <UiButton
        :disabled="dirty || !resource.data.value?.configurable"
        :busy="action.busy.value"
        @click="check"
      >
        测量偏差
      </UiButton>
      <UiStatus
        :error="action.failed.value || Boolean(resource.error.value || resource.data.value?.error)"
      >
        {{ resource.error.value || resource.data.value?.error || action.message.value }}
      </UiStatus>
    </div>
  </SettingsCard>
</template>
