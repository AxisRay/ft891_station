<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue';
import SettingsCard from '../ui/SettingsCard.vue';
import UiButton from '../ui/UiButton.vue';
import UiField from '../ui/UiField.vue';
import UiInput from '../ui/UiInput.vue';
import UiSelect from '../ui/UiSelect.vue';
import UiStatus from '../ui/UiStatus.vue';
import { useAction } from '../../composables/useAction';
import { request } from '../../lib/api';
import type { ReceiverSettings, ReceiverState, SdrFieldSchema } from '../../types/settings';

const FALLBACK_AIRSPY_SCHEMA: SdrFieldSchema[] = [
  { key: 'hf_agc', label: 'HF 自动增益', hint: '通常保持开启', type: 'bool', default: true },
  {
    key: 'agc_threshold',
    label: 'AGC 阈值',
    hint: '仅自动增益开启时生效',
    type: 'select',
    options: [
      { value: 0, label: '低' },
      { value: 1, label: '高' },
    ],
    default: 0,
    disabled_when: { field: 'hf_agc', equals: false },
  },
  {
    key: 'hf_att',
    label: '手动衰减',
    hint: '仅自动增益关闭时生效，0–48 dB',
    type: 'select',
    options: Array.from({ length: 9 }, (_, value) => ({ value, label: `${value * 6} dB` })),
    default: 0,
    disabled_when: { field: 'hf_agc', equals: true },
  },
  {
    key: 'hf_lna',
    label: 'HF LNA 前置放大',
    hint: '强信号过载时建议关闭',
    type: 'bool',
    default: false,
  },
  {
    key: 'calibration_ppb',
    label: '频率校准 · ppb',
    hint: '1 ppm = 1000 ppb；初始读取设备校准值',
    type: 'number',
    integer: true,
    nullable: true,
    min: -100000,
    max: 100000,
    step: 1,
    default: null,
  },
];

const props = defineProps<{ state?: ReceiverState; error: string }>();
const emit = defineEmits<{ updated: [state: ReceiverState] }>();
const action = useAction('正在连接设备…');
const dirty = ref(false);
const form = reactive<Record<string, string>>({ sample_rate: '' });

const onOff = [
  { value: '1', label: '开启' },
  { value: '0', label: '关闭' },
];

const sdrName = computed(() => props.state?.sdr.name || props.state?.sdr.driver || 'SDR');

const schema = computed<SdrFieldSchema[]>(() => {
  const fromState = props.state?.schema ?? props.state?.sdr.settings_schema;
  if (fromState && fromState.length > 0) return fromState;
  const driver = props.state?.driver ?? props.state?.sdr.driver;
  if (!driver || driver === 'airspyhf') return FALLBACK_AIRSPY_SCHEMA;
  return [];
});

function toFormValue(value: boolean | number | string | null | undefined, fallback: unknown) {
  const resolved = value === undefined || value === null ? fallback : value;
  if (typeof resolved === 'boolean') return resolved ? '1' : '0';
  if (resolved === null || resolved === undefined) return '0';
  return String(resolved);
}

function fill(settings: ReceiverSettings) {
  form.sample_rate = toFormValue(settings.sample_rate, props.state?.sdr.sample_rate ?? '');
  for (const field of schema.value) {
    form[field.key] = toFormValue(settings[field.key], field.default);
  }
}

watch(
  () => props.state,
  (data) => {
    if (data && !dirty.value && !action.busy.value) fill(data.settings);
  },
  { immediate: true },
);

const rates = computed(() =>
  (props.state?.sdr.supported_rates ?? []).map((value) => ({
    value,
    label: `${value / 1000} kS/s`,
  })),
);

function fieldDisabled(field: SdrFieldSchema) {
  if (action.busy.value) return true;
  if (!field.disabled_when) return false;
  const current = form[field.disabled_when.field];
  const expected =
    typeof field.disabled_when.equals === 'boolean'
      ? field.disabled_when.equals
        ? '1'
        : '0'
      : String(field.disabled_when.equals);
  return current === expected;
}

function defaults() {
  if (!props.state || action.busy.value) return;
  const supported = props.state.sdr.supported_rates ?? [];
  const rate = supported.includes(768000)
    ? 768000
    : (props.state.sdr.sample_rate ?? Number(props.state.settings.sample_rate));
  const next: ReceiverSettings = { sample_rate: rate };
  for (const field of schema.value) {
    next[field.key] =
      field.nullable && props.state.settings[field.key] !== undefined
        ? props.state.settings[field.key]
        : field.default;
  }
  fill(next);
  dirty.value = true;
  action.message.value = '已填入推荐值，点击应用并保存生效';
}

function parseFieldValue(field: SdrFieldSchema, raw: string) {
  if (field.type === 'bool') return raw === '1';
  if (field.type === 'number') {
    if (field.nullable && raw.trim() === '') return null;
    return Number(raw);
  }
  const match = field.options?.find((option) => String(option.value) === raw);
  if (match) return match.value;
  return Number.isNaN(Number(raw)) ? raw : Number(raw);
}

async function save() {
  if (!props.state?.sdr.online || props.state.demo) return;
  const body: ReceiverSettings = { sample_rate: Number(form.sample_rate) };
  for (const field of schema.value) {
    body[field.key] = parseFieldValue(field, form[field.key] ?? '');
  }
  await action.run(async () => {
    const data = await request<ReceiverState>('/api/sdr/settings', { body, timeout: 30000 });
    dirty.value = false;
    fill(data.settings);
    emit('updated', data);
  }, '已应用并保存');
}
</script>
<template>
  <SettingsCard
    :title="`接收参数 · ${sdrName}`"
    hint="应用参数会短暂停顿接收。设置保存在服务数据卷，重启后恢复。"
  >
    <form id="airspyForm" @submit.prevent="save" @input="dirty = true" @change="dirty = true">
      <div class="settings-grid">
        <UiField label="采样率" hint="决定最大显示跨度与采集负载" id="sample_rate" v-slot="field">
          <UiSelect
            :id="field.id"
            v-model="form.sample_rate"
            :aria-describedby="field.describedby"
            :options="rates"
            required
            :disabled="action.busy.value"
          />
        </UiField>
        <UiField
          v-for="item in schema"
          :key="item.key"
          :label="item.label"
          :hint="item.hint"
          :id="item.key"
          v-slot="field"
        >
          <UiSelect
            v-if="item.type === 'bool'"
            :id="field.id"
            v-model="form[item.key]"
            :aria-describedby="field.describedby"
            :options="onOff"
            :disabled="fieldDisabled(item)"
          />
          <UiSelect
            v-else-if="item.type === 'select'"
            :id="field.id"
            v-model="form[item.key]"
            :aria-describedby="field.describedby"
            :options="item.options ?? []"
            :disabled="fieldDisabled(item)"
          />
          <UiInput
            v-else
            :id="field.id"
            v-model="form[item.key]"
            :aria-describedby="field.describedby"
            type="number"
            :min="item.min"
            :max="item.max"
            :step="item.step ?? 1"
            :required="!item.nullable"
            :disabled="fieldDisabled(item)"
          />
        </UiField>
      </div>
      <div class="settings-actions">
        <UiButton
          id="save"
          variant="primary"
          type="submit"
          :busy="action.busy.value"
          :disabled="!state?.sdr.online || state.demo || Boolean(error)"
        >
          应用并保存
        </UiButton>
        <UiButton id="defaults" :disabled="!state || action.busy.value" @click="defaults">
          填入推荐值
        </UiButton>
        <UiStatus id="message" :error="action.failed.value || Boolean(error)">
          {{
            error ||
            (action.message.value === '正在连接设备…' && state
              ? state.sdr.online
                ? '参数已加载'
                : `${sdrName} 离线，等待连接`
              : action.message.value)
          }}
        </UiStatus>
      </div>
    </form>
  </SettingsCard>
</template>
