<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { startConsole } from '../legacy/startConsole';
import UiStatus from '../components/ui/UiStatus.vue';
import ConsoleHeader from '../components/console/ConsoleHeader.vue';
import FrequencyReadout from '../components/console/FrequencyReadout.vue';
import CatReadback from '../components/console/CatReadback.vue';
import TransmitPanel from '../components/console/TransmitPanel.vue';
import AudioProcessingPanel from '../components/console/AudioProcessingPanel.vue';
import TuningPanel from '../components/console/TuningPanel.vue';
import TelemetryStrip from '../components/console/TelemetryStrip.vue';
import SpectrumPanel from '../components/console/SpectrumPanel.vue';
import SstvPanel from '../components/console/SstvPanel.vue';
import RttyPanel from '../components/console/RttyPanel.vue';
import Ft8ConsolePanel from '../components/console/Ft8ConsolePanel.vue';
import ConsoleFooter from '../components/console/ConsoleFooter.vue';
import SstvCropDialog from '../components/console/SstvCropDialog.vue';
import RttyConfigDialog from '../components/console/RttyConfigDialog.vue';
const consoleClass = document.getElementById('app')?.dataset.consoleClass || 'receiver';
const startupError = ref('');
onMounted(async () => {
  try {
    await startConsole();
  } catch (error) {
    startupError.value = error instanceof Error ? error.message : '控制台加载失败，请刷新页面';
  }
});
</script>
<template>
  <!-- The compatibility runtime owns this static DOM subtree exclusively.
       Do not introduce reactive bindings here until that behavior is migrated. -->
  <main v-once :class="consoleClass">
    <ConsoleHeader />
    <FrequencyReadout />
    <aside class="remote-sidebar">
      <CatReadback />
      <TransmitPanel />
      <AudioProcessingPanel />
    </aside>
    <TuningPanel />
    <div class="center-column">
      <TelemetryStrip />
      <SpectrumPanel />
      <SstvPanel />
      <RttyPanel />
      <Ft8ConsolePanel />
    </div>
    <ConsoleFooter />
    <div id="notice" role="status" hidden></div>
  </main>
  <RttyConfigDialog />
  <SstvCropDialog />
  <UiStatus v-if="startupError" class="console-startup-error" :error="true">
    {{ startupError }}
  </UiStatus>
</template>
