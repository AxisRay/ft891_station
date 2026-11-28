<script setup lang="ts">
import UiButton from '../ui/UiButton.vue';
</script>
<template>
  <section id="rttyPanel" class="rtty-panel" aria-label="RTTY 收发" hidden>
    <div class="rtty-heading">
      <strong>RTTY · ITA2</strong>
      <div class="rtty-heading-actions">
        <span id="rttyStatus">开始收听后解码</span>
        <UiButton
          id="rttyConfigOpen"
          type="button"
          aria-haspopup="dialog"
          aria-controls="rttyConfigDialog"
        >
          配置
        </UiButton>
      </div>
    </div>

    <div class="rtty-columns">
      <div class="rtty-receive">
        <div class="rtty-text-tools">
          <span>接收解码</span>
          <div>
            <UiButton id="rttyCopy" type="button">复制</UiButton>
            <UiButton id="rttyClear" type="button">清除</UiButton>
          </div>
        </div>
        <pre id="rttyReceived" class="rtty-received" aria-live="polite"></pre>
      </div>
      <div class="rtty-transmit">
        <div class="rtty-text-tools"><span>发射历史 · 本次会话</span></div>
        <div id="rttyHistory" class="rtty-history" role="log" aria-label="带时间的 RTTY 发射历史">
          <span id="rttyHistoryEmpty" class="muted">暂无发射记录</span>
        </div>
        <label class="rtty-compose" for="rttyMessage">
          发射文本
          <textarea
            id="rttyMessage"
            rows="2"
            maxlength="1200"
            placeholder="输入 RTTY 文本"
          ></textarea>
        </label>
        <div class="rtty-send-actions">
          <UiButton id="rttySend" class="rtty-send" type="button" disabled>发送 RTTY</UiButton>
          <UiButton id="rttyStop" type="button" hidden>停止发送</UiButton>
        </div>
      </div>
    </div>
  </section>
</template>
