<script setup lang="ts">
import { reactive, ref, watch } from 'vue';
import SettingsCard from '../ui/SettingsCard.vue';
import UiField from '../ui/UiField.vue';
import UiButton from '../ui/UiButton.vue';
import UiStatus from '../ui/UiStatus.vue';
import { useResource } from '../../composables/useResource';
import { useAction } from '../../composables/useAction';
import { request } from '../../lib/api';
import type { OutputSettings } from '../../types/settings';
const props = defineProps<{ active: boolean }>();
const action = useAction('读取 USB 输出音量…');
const resource = useResource<OutputSettings>(
  '/api/audio/output/settings',
  3000,
  () => props.active && !action.busy.value,
);
const dirty = ref(false);
const form = reactive({ percent: 0 });
watch(resource.data, (data) => {
  if (data?.mixer && !dirty.value) form.percent = data.mixer.muted ? 0 : data.mixer.percent;
});
async function save() {
  if (!resource.data.value?.configurable) return;
  await action.run(async () => {
    const data = await request<OutputSettings>('/api/audio/output/settings', {
      body: { percent: Number(form.percent) },
    });
    dirty.value = false;
    resource.replace(data);
  }, '已应用并保存');
}
</script>
<template>
  <SettingsCard
    id="usbOutputCard"
    title="USB 发射输出音量"
    hint="调整外置 USB 声卡送往电台的音量，与接收听音音量分开。0% 为静音，保存后重启恢复。"
  >
    <div class="settings-grid">
      <UiField label="声卡输出" id="usbOutputVolume">
        <output id="usbOutputValue">
          {{
            resource.data.value?.mixer
              ? `${form.percent}%${dirty ? ' · 待应用' : ` · ${resource.data.value.mixer.db} dB${resource.data.value.mixer.muted ? ' · 静音' : ''}`}`
              : '—'
          }}
        </output>
        <input
          id="usbOutputVolume"
          v-model="form.percent"
          type="range"
          min="0"
          max="100"
          step="1"
          :disabled="!resource.data.value?.configurable || action.busy.value"
          @input="dirty = true"
        />
        <small id="usbOutputDevice">
          {{ resource.data.value?.device || '未配置外置 USB 输出' }}
        </small>
      </UiField>
    </div>
    <div class="settings-actions">
      <UiButton
        id="usbOutputSave"
        :busy="action.busy.value"
        :disabled="!resource.data.value?.configurable || !dirty"
        @click="save"
      >
        应用并保存输出音量
      </UiButton>
      <UiStatus id="usbOutputMessage" :error="action.failed.value || Boolean(resource.error.value)">
        {{ resource.error.value || action.message.value }}
      </UiStatus>
    </div>
  </SettingsCard>
</template>
