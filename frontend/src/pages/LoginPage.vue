<script setup lang="ts">
import { ref } from 'vue';
import UiButton from '../components/ui/UiButton.vue';
import UiField from '../components/ui/UiField.vue';
import UiInput from '../components/ui/UiInput.vue';
import UiStatus from '../components/ui/UiStatus.vue';
import { ApiError, basePath, errorMessage, request } from '../lib/api';

const username = ref('');
const password = ref('');
const busy = ref(false);
const message = ref('');
const label = ref('登录');
async function login() {
  if (busy.value) return;
  busy.value = true;
  message.value = '';
  label.value = '正在登录…';
  try {
    await request('/api/auth/login', {
      body: { username: username.value, password: password.value },
      redirectOnUnauthorized: false,
      timeout: 10000,
    });
    try {
      await request('/api/auth/me', { redirectOnUnauthorized: false, timeout: 10000 });
    } catch (error) {
      if (error instanceof ApiError && error.status === 401)
        throw new Error('浏览器未能保存登录状态，请允许本站使用 Cookie 后重试');
      throw error;
    }
    password.value = '';
    label.value = '登录成功，正在进入…';
    location.replace(basePath() ? `${basePath()}/` : '/radio/');
  } catch (error) {
    message.value = errorMessage(error);
    busy.value = false;
    label.value = '登录';
  }
}
</script>

<template>
  <div class="login-page">
    <main class="login-card">
      <h1>FT891 STATION</h1>
      <p>远程控制台登录</p>
      <form id="loginForm" @submit.prevent="login">
        <UiField label="账号" id="username" v-slot="field">
          <UiInput
            :id="field.id"
            v-model="username"
            name="username"
            type="text"
            autocomplete="username"
            maxlength="64"
            required
          />
        </UiField>
        <UiField label="密码" id="password" v-slot="field">
          <UiInput
            :id="field.id"
            v-model="password"
            name="password"
            type="password"
            autocomplete="current-password"
            required
          />
        </UiField>
        <UiButton id="loginSubmit" type="submit" variant="primary" :busy="busy">
          {{ label }}
        </UiButton>
        <UiStatus id="loginMessage" :error="Boolean(message)">{{ message }}</UiStatus>
      </form>
    </main>
  </div>
</template>
