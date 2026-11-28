<script setup lang="ts">
import { computed, onUnmounted, reactive, ref, watch } from 'vue';
import SettingsCard from '../ui/SettingsCard.vue';
import UiField from '../ui/UiField.vue';
import UiSelect from '../ui/UiSelect.vue';
import UiButton from '../ui/UiButton.vue';
import UiStatus from '../ui/UiStatus.vue';
import { useResource } from '../../composables/useResource';
import { useAction } from '../../composables/useAction';
import { request, stationPath } from '../../lib/api';
import type { AudioDeviceInfo, AudioDevicesState, OutputSettings } from '../../types/settings';
const props = defineProps<{ active: boolean; stationMode?: 'receive' | 'transceive' }>();
const deviceAction = useAction();
const devicesResource = useResource<AudioDevicesState>(
  '/api/audio/devices',
  5000,
  () => props.active && !deviceAction.busy.value,
);
const deviceDirty = ref(false);
const deviceForm = reactive({ rx_device: '', tx_device: '' });
watch(devicesResource.data, (data) => {
  if (data && !deviceDirty.value) {
    deviceForm.rx_device = data.rx_device || '';
    deviceForm.tx_device = data.tx_device || '';
  }
});
function buildOptions(list: AudioDeviceInfo[] | undefined, current: string) {
  const options: { value: string; label: string }[] = [{ value: '', label: '未启用' }];
  const seen = new Set<string>(['']);
  for (const item of list ?? []) {
    if (!seen.has(item.device)) {
      seen.add(item.device);
      options.push({ value: item.device, label: item.label });
    }
  }
  if (current && !seen.has(current))
    options.push({ value: current, label: `${current}（当前配置 · 未检测到）` });
  return options;
}
const rxOptions = computed(() =>
  buildOptions(devicesResource.data.value?.capture, deviceForm.rx_device),
);
const txOptions = computed(() =>
  buildOptions(devicesResource.data.value?.playback, deviceForm.tx_device),
);

const rxPreviewUrl = ref('');
const rxPreviewInfo = ref('');
const rxPreviewPlayer = ref<HTMLAudioElement | null>(null);
function clearPreview() {
  if (rxPreviewUrl.value) {
    URL.revokeObjectURL(rxPreviewUrl.value);
    rxPreviewUrl.value = '';
  }
}
onUnmounted(clearPreview);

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

async function saveDevices() {
  await deviceAction.run(async () => {
    const data = await request<AudioDevicesState>('/api/audio/devices', {
      body: { rx_device: deviceForm.rx_device, tx_device: deviceForm.tx_device },
    });
    deviceDirty.value = false;
    devicesResource.replace(data);
    await resource.refresh();
  }, '收发声卡已保存并立即生效');
}

async function testRxAudio() {
  const target = deviceForm.rx_device;
  await deviceAction.run(async () => {
    const response = await fetch(stationPath('/api/audio/test/rx'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ device: target, duration: 3 }),
    });
    if (!response.ok) {
      let detail = `接收声卡试听失败 (${response.status})`;
      try {
        const body = (await response.json()) as { detail?: string };
        if (body.detail) detail = body.detail;
      } catch {
        // Non-JSON response
      }
      throw new Error(detail);
    }
    const rms = response.headers.get('X-Audio-Rms-Dbfs');
    const peak = response.headers.get('X-Audio-Peak-Dbfs');
    const clipping = response.headers.get('X-Audio-Clipping') === '1';
    const blob = await response.blob();
    clearPreview();
    rxPreviewUrl.value = URL.createObjectURL(blob);
    rxPreviewInfo.value =
      rms && peak
        ? `RMS ${rms} dBFS · 峰值 ${peak} dBFS${clipping ? ' · 削波过载' : ''}`
        : '已录制 3 秒接收声卡样本';
    setTimeout(() => {
      rxPreviewPlayer.value?.play().catch(() => {});
    }, 0);
  }, '接收声卡试听录音完成，可在下方播放');
}

async function testTxAudio() {
  const target = deviceForm.tx_device;
  await deviceAction.run(async () => {
    await request('/api/audio/test/tx', {
      body: { device: target, frequency: 1000, duration: 1.5 },
    });
  }, '已向发射声卡播放 1 kHz 测试音（未触发 PTT）');
}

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
    id="rigAudioDevicesCard"
    title="电台收发声卡"
    hint="选择连接电台 DATA OUT 的接收声卡，以及送往电台 DATA IN 的发射声卡；支持不保存直接试听验证，保存后立即生效。"
  >
    <div class="settings-grid settings-grid--two">
      <UiField
        id="rigRxDevice"
        label="接收声卡（电台 → 主机）"
        hint="用于电台音频频谱、远程听电台音频及 FT8 解码"
        v-slot="control"
      >
        <UiSelect
          :id="control.id"
          v-model="deviceForm.rx_device"
          :options="rxOptions"
          :disabled="deviceAction.busy.value || !devicesResource.data.value"
          @change="
            deviceDirty = true;
            deviceAction.message.value = '';
          "
        />
      </UiField>
      <UiField
        id="rigTxDevice"
        label="发射声卡（主机 → 电台）"
        hint="用于远程语音、FT8 及 SSTV 音频送入电台后级接口"
        v-slot="control"
      >
        <UiSelect
          :id="control.id"
          v-model="deviceForm.tx_device"
          :options="txOptions"
          :disabled="deviceAction.busy.value || !devicesResource.data.value"
          @change="
            deviceDirty = true;
            deviceAction.message.value = '';
          "
        />
      </UiField>
    </div>
    <div class="settings-actions">
      <UiButton
        id="rigAudioDevicesSave"
        variant="primary"
        :busy="deviceAction.busy.value"
        :disabled="!deviceDirty || !devicesResource.data.value"
        @click="saveDevices"
      >
        保存并应用声卡
      </UiButton>
      <UiButton
        id="rigAudioDevicesRefresh"
        :disabled="deviceAction.busy.value"
        @click="devicesResource.refresh"
      >
        刷新声卡列表
      </UiButton>
      <UiButton
        id="rigRxAudioTest"
        :busy="deviceAction.busy.value"
        :disabled="
          !devicesResource.data.value || (!deviceForm.rx_device && !devicesResource.data.value.demo)
        "
        @click="testRxAudio"
      >
        试听接收声卡 (3 秒)
      </UiButton>
      <UiButton
        id="rigTxAudioTest"
        :busy="deviceAction.busy.value"
        :disabled="
          !devicesResource.data.value || (!deviceForm.tx_device && !devicesResource.data.value.demo)
        "
        @click="testTxAudio"
      >
        播放发射测试音 (1 kHz)
      </UiButton>
      <UiStatus
        id="rigAudioDevicesMessage"
        :error="deviceAction.failed.value || Boolean(devicesResource.error.value)"
      >
        {{ devicesResource.error.value || deviceAction.message.value }}
      </UiStatus>
    </div>
    <div v-if="rxPreviewUrl" id="rigRxPreviewBox" class="audio-preview-box">
      <audio ref="rxPreviewPlayer" id="rigRxPreviewPlayer" controls :src="rxPreviewUrl" />
      <span id="rigRxPreviewLevel" class="audio-preview-level">{{ rxPreviewInfo }}</span>
    </div>
    <p class="hint profile-note">
      发射测试音仅向所选播放声卡输出 1 kHz / 1.5 秒低电平信号，不会触发电台 CAT PTT（如电台开启了
      VOX 请先关闭）。
    </p>
  </SettingsCard>
  <SettingsCard
    id="usbOutputCard"
    title="USB 发射输出音量"
    :hint="
      stationMode === 'receive'
        ? '当前为仅接收模式；可提前校准外置 USB 发射声卡音量，0% 为静音，保存后重启恢复。'
        : '调整外置 USB 声卡送往电台的音量，与接收听音音量分开。0% 为静音，保存后重启恢复。'
    "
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
