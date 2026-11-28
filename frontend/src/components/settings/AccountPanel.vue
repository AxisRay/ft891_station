<script setup lang="ts">
import { reactive, ref, watch } from 'vue';
import SettingsCard from '../ui/SettingsCard.vue';
import UiButton from '../ui/UiButton.vue';
import UiField from '../ui/UiField.vue';
import UiInput from '../ui/UiInput.vue';
import UiSelect from '../ui/UiSelect.vue';
import UiStatus from '../ui/UiStatus.vue';
import { useResource } from '../../composables/useResource';
import { useAction } from '../../composables/useAction';
import { request } from '../../lib/api';
const props = defineProps<{ active: boolean }>();
const loaded = ref(false);
const action = useAction();
const resource = useResource<{ username: string; config_file: string }>(
  '/api/auth/settings',
  10000,
  () => props.active && !loaded.value,
);
const form = reactive({ username: '', current_password: '', password: '', confirm: '' });
watch(resource.data, (data) => {
  if (data && !loaded.value) {
    form.username = data.username;
    loaded.value = true;
  }
});
const guest = reactive({
  enabled: false,
  username: 'guest',
  password: '',
  can_transmit: false,
  max_power: 5,
});
const guestLoaded = ref(false);
const guestAction = useAction();
const guestResource = useResource<Partial<typeof guest>>(
  '/api/auth/guest',
  10000,
  () => props.active && !guestLoaded.value,
);
watch(guestResource.data, (data) => {
  if (data && !guestLoaded.value) {
    Object.assign(guest, data);
    guestLoaded.value = true;
  }
});
async function saveGuest() {
  await guestAction.run(async () => {
    await request('/api/auth/guest', { body: { ...guest, max_power: Number(guest.max_power) } });
    guest.password = '';
  }, '访客配置已保存，原访客会话已退出');
}
const fields = [
  {
    key: 'username',
    id: 'authUsername',
    label: '账号',
    type: 'text',
    autocomplete: 'username',
    maxlength: 64,
    pattern: '\\S+',
  },
  {
    key: 'current_password',
    id: 'authCurrentPassword',
    label: '当前密码',
    type: 'password',
    autocomplete: 'current-password',
  },
  {
    key: 'password',
    id: 'authPassword',
    label: '新密码',
    type: 'password',
    autocomplete: 'new-password',
  },
  {
    key: 'confirm',
    id: 'authPasswordConfirm',
    label: '确认新密码',
    type: 'password',
    autocomplete: 'new-password',
  },
] as const;
async function save() {
  if (form.password !== form.confirm) {
    action.failed.value = true;
    action.message.value = '两次新密码不一致';
    return;
  }
  await action.run(async () => {
    await request('/api/auth/settings', {
      body: {
        username: form.username,
        current_password: form.current_password,
        password: form.password,
      },
      timeout: 10000,
    });
    form.current_password = '';
    form.password = '';
    form.confirm = '';
  }, '已保存，旧登录已失效');
}
</script>
<template>
  <SettingsCard title="远程登录账号">
    <form id="authForm" @submit.prevent="save">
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
            :type="field.type"
            :autocomplete="field.autocomplete"
            :maxlength="'maxlength' in field ? field.maxlength : undefined"
            :pattern="'pattern' in field ? field.pattern : undefined"
            required
            :disabled="action.busy.value || !loaded"
          />
        </UiField>
      </div>
      <div class="settings-actions">
        <UiButton
          id="authSave"
          type="submit"
          variant="primary"
          :busy="action.busy.value"
          :disabled="!loaded"
        >
          保存登录账号
        </UiButton>
        <UiStatus id="authMessage" :error="action.failed.value || Boolean(resource.error.value)">
          {{ resource.error.value || action.message.value }}
        </UiStatus>
      </div>
      <p id="authConfigFile" class="hint">
        {{ resource.data.value ? '配置文件：' + resource.data.value.config_file : '' }}
      </p>
    </form>
  </SettingsCard>
  <SettingsCard title="访客账号">
    <form @submit.prevent="saveGuest">
      <div class="settings-grid settings-grid--two">
        <UiField id="guestEnabled" label="访客登录" v-slot="control">
          <UiSelect
            :id="control.id"
            :model-value="String(guest.enabled)"
            @update:model-value="guest.enabled = $event === 'true'"
            :options="[
              { value: 'false', label: '禁用' },
              { value: 'true', label: '启用' },
            ]"
          />
        </UiField>
        <UiField id="guestUsername" label="访客账号" v-slot="control">
          <UiInput
            :id="control.id"
            v-model="guest.username"
            required
            maxlength="64"
            pattern="\S+"
            autocomplete="off"
          />
        </UiField>
        <UiField id="guestPassword" label="访客密码（留空保持原密码）" v-slot="control">
          <UiInput
            :id="control.id"
            v-model="guest.password"
            type="password"
            autocomplete="new-password"
          />
        </UiField>
        <UiField id="guestTransmit" label="发射权限" v-slot="control">
          <UiSelect
            :id="control.id"
            :model-value="String(guest.can_transmit)"
            @update:model-value="guest.can_transmit = $event === 'true'"
            :options="[
              { value: 'false', label: '禁止发射及开机' },
              { value: 'true', label: '允许发射' },
            ]"
          />
        </UiField>
        <UiField id="guestMaxPower" label="最大发射功率（W）" v-slot="control">
          <UiInput
            :id="control.id"
            v-model="guest.max_power"
            type="number"
            min="5"
            max="100"
            step="1"
            required
          />
        </UiField>
      </div>
      <p class="hint">
        访客可以操作控制台，不能访问设置。无发射权限时不能打开 FT-891；AM 模式仍限制为 25 W。
      </p>
      <div class="settings-actions">
        <UiButton
          type="submit"
          variant="primary"
          :busy="guestAction.busy.value"
          :disabled="!guestLoaded"
        >
          保存访客账号
        </UiButton>
        <UiStatus :error="guestAction.failed.value || Boolean(guestResource.error.value)">
          {{ guestResource.error.value || guestAction.message.value }}
        </UiStatus>
      </div>
    </form>
  </SettingsCard>
</template>
