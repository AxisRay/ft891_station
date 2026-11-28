<script setup lang="ts">
import UiButton from '../ui/UiButton.vue';
</script>
<template>
  <dialog id="rttyConfigDialog" class="rtty-config-dialog" aria-labelledby="rttyConfigTitle">
    <form id="rttyConfigForm">
      <h2 id="rttyConfigTitle">RTTY 配置</h2>
      <div class="rtty-options">
        <label>
          速率
          <select id="rttyBaud">
            <option value="45.45">45.45 baud</option>
            <option value="50">50 baud</option>
            <option value="75">75 baud</option>
            <option value="100">100 baud</option>
          </select>
        </label>
        <label>
          频移
          <select id="rttyShift">
            <option value="170">170 Hz</option>
            <option value="200">200 Hz</option>
            <option value="425">425 Hz</option>
            <option value="450">450 Hz</option>
            <option value="850">850 Hz</option>
          </select>
        </label>
        <label>
          Mark · Hz
          <input id="rttyMark" type="number" min="300" max="3000" step="5" value="2125" />
        </label>
        <label>
          极性
          <select id="rttyReverse">
            <option value="0">Normal</option>
            <option value="1">Reverse</option>
          </select>
        </label>
      </div>
      <div class="dialog-actions">
        <UiButton id="rttyConfigCancel" type="button">取消</UiButton>
        <UiButton type="submit" class="primary">应用</UiButton>
      </div>
    </form>
  </dialog>
</template>
