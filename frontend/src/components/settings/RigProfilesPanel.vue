<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue';
import SettingsCard from '../ui/SettingsCard.vue';
import UiButton from '../ui/UiButton.vue';
import UiInput from '../ui/UiInput.vue';
import UiSelect from '../ui/UiSelect.vue';
import UiStatus from '../ui/UiStatus.vue';
import { useResource } from '../../composables/useResource';
import { useAction } from '../../composables/useAction';
import { request } from '../../lib/api';
import type { BacklightField, MicSelectField, MicSource, RigProfiles } from '../../types/settings';
const props = defineProps<{ active: boolean }>();
const action = useAction();
const resource = useResource<RigProfiles>(
  '/api/rig/profiles',
  2000,
  () => props.active && !action.busy.value,
);
const dirty = ref(false);
const names = ['local', 'remote'] as const;
const backlightFields: { key: BacklightField; label: string }[] = [
  { key: 'key_backlight', label: '按键背光' },
  { key: 'lcd_backlight', label: '屏幕背光' },
  { key: 'tx_backlight', label: 'TX / BUSY 指示灯' },
];
const micFields: { key: MicSelectField; label: string; menu: string }[] = [
  { key: 'ssb_mic_select', label: 'SSB 语音输入', menu: '11-05 · MIC / REAR' },
  { key: 'am_mic_select', label: 'AM 语音输入', menu: '06-05 · MIC / REAR' },
  { key: 'fm_mic_select', label: 'FM 语音输入', menu: '09-01 · MIC / REAR' },
];
const micSourceOptions = [
  { value: 'mic', label: '手咪 (MIC)' },
  { value: 'rear', label: '后面板 (REAR)' },
] as const;
const localMicOptions = [{ value: '', label: '首次记忆' }, ...micSourceOptions] as const;
const form = reactive({
  local: {
    key_backlight: '',
    lcd_backlight: '',
    tx_backlight: '',
    ssb_mic_select: '',
    am_mic_select: '',
    fm_mic_select: '',
  },
  remote: {
    key_backlight: '',
    lcd_backlight: '',
    tx_backlight: '',
    ssb_mic_select: 'rear',
    am_mic_select: 'rear',
    fm_mic_select: 'rear',
  },
});
watch(resource.data, (data) => {
  if (data && !dirty.value)
    for (const name of names) {
      for (const { key } of backlightFields)
        form[name][key] = String(data.profiles[name][key] ?? '');
      for (const { key } of micFields) form[name][key] = String(data.profiles[name][key] ?? '');
    }
});
function markDirty() {
  dirty.value = true;
  action.message.value = '';
}
function formatMicSource(value?: MicSource | null) {
  if (value === 'mic') return '手咪 (MIC)';
  if (value === 'rear') return '后面板 (REAR)';
  return '—';
}
const canApply = computed(() => {
  const data = resource.data.value;
  return !!data && !dirty.value && data.online && data.tx === false && !data.demo;
});
const status = computed(() => {
  const data = resource.data.value;
  if (resource.error.value || action.message.value)
    return resource.error.value || action.message.value;
  if (!data) return '读取操作配置…';
  if (data.error) return '应用未确认：' + data.error;
  if (!data.online) return '电台离线，配置将在开机后应用';
  const applied = data.applied?.[0] === data.active && data.applied?.[1] === data.revision;
  return (
    (data.active === 'remote' ? '远程操作' : '本地操作') +
    (applied ? ' · 已回读确认' : ' · 等待应用')
  );
});
async function save() {
  const body = Object.fromEntries(
    names.map((name) => [
      name,
      {
        ...Object.fromEntries(
          backlightFields.map(({ key }) => [
            key,
            form[name][key] === '' ? null : Number(form[name][key]),
          ]),
        ),
        ...Object.fromEntries(
          micFields.map(({ key }) => [key, form[name][key] === '' ? null : form[name][key]]),
        ),
      },
    ]),
  );
  await action.run(async () => {
    const data = await request<RigProfiles>('/api/rig/profiles', { body });
    dirty.value = false;
    resource.replace(data);
  }, '两套配置已保存');
}
async function apply(profile: 'local' | 'remote') {
  if (!canApply.value) return;
  await action.run(
    async () =>
      resource.replace(
        await request<RigProfiles>('/api/rig/profiles/apply', { body: { profile } }),
      ),
    '操作配置已提交，等待电台回读',
  );
}
</script>
<template>
  <SettingsCard
    title="电台操作配置"
    hint="远程开机应用远程配置；本地开机或触摸本地屏幕时恢复本地配置，涵盖背光亮度与 SSB/AM/FM 发射语音输入源（手咪 / 后面板）。电台音量由物理旋钮控制。首次切换远程前自动记忆未填写的本地值；已有本地设置不会被覆盖。"
  >
    <form id="rigProfilesForm" @submit.prevent="save" @input="markDirty" @change="markDirty">
      <div class="profile-table-scroll">
        <table class="profile-table">
          <thead>
            <tr>
              <th>配置项</th>
              <th>本地操作</th>
              <th>远程操作</th>
              <th>当前电台</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(field, index) in backlightFields" :key="field.key">
              <th scope="row">
                {{ field.label }}
                <small>1–15</small>
              </th>
              <td v-for="name in names" :key="name">
                <UiInput
                  :id="`${name}Profile_${field.key}`"
                  v-model="form[name][field.key]"
                  :aria-label="`${name === 'local' ? '本地' : '远程'}${field.label}`"
                  type="number"
                  min="1"
                  max="15"
                  step="1"
                  placeholder="首次记忆"
                  :required="name === 'remote'"
                  :disabled="action.busy.value || !resource.data.value"
                />
              </td>
              <td :id="`actualProfile_${field.key}`">
                {{
                  resource.data.value?.online
                    ? (resource.data.value.actual.dimmer?.[index + 1] ?? '—')
                    : '离线'
                }}
              </td>
            </tr>
            <tr v-for="field in micFields" :key="field.key">
              <th scope="row">
                {{ field.label }}
                <small>{{ field.menu }}</small>
              </th>
              <td v-for="name in names" :key="name">
                <UiSelect
                  :id="`${name}Profile_${field.key}`"
                  v-model="form[name][field.key]"
                  :aria-label="`${name === 'local' ? '本地' : '远程'}${field.label}`"
                  :options="name === 'local' ? localMicOptions : micSourceOptions"
                  :required="name === 'remote'"
                  :disabled="action.busy.value || !resource.data.value"
                />
              </td>
              <td :id="`actualProfile_${field.key}`">
                {{
                  resource.data.value?.online
                    ? formatMicSource(resource.data.value.actual.mic_select?.[field.key])
                    : '离线'
                }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="settings-actions">
        <UiButton
          id="rigProfilesSave"
          type="submit"
          variant="primary"
          :busy="action.busy.value"
          :disabled="!dirty || !resource.data.value"
        >
          保存两套配置
        </UiButton>
        <UiButton
          v-for="name in names"
          :key="name"
          :id="`apply${name}Profile`"
          :busy="action.busy.value"
          :disabled="!canApply"
          @click="apply(name)"
        >
          应用{{ name === 'local' ? '本地' : '远程' }}配置
        </UiButton>
      </div>
      <p class="hint profile-note">
        保存后会应用当前选中的方案。手动切换前请先保存修改；亮度仅包含背光和指示灯，不包含 LCD
        对比度；远程语音发射前仍会再次确认对应模式输入为 REAR。
      </p>
      <UiStatus id="rigProfileStatus" :error="action.failed.value || Boolean(resource.error.value)">
        {{ status }}
      </UiStatus>
    </form>
  </SettingsCard>
</template>
