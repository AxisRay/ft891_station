<script setup lang="ts">
import { computed, ref } from 'vue';
import SettingsCard from '../ui/SettingsCard.vue';
import UiButton from '../ui/UiButton.vue';
import UiStatus from '../ui/UiStatus.vue';
import LogTable from '../ui/LogTable.vue';
import { useResource } from '../../composables/useResource';
import type { CatEntry } from '../../types/settings';
const props = defineProps<{ active: boolean }>();
const automatic = ref(true);
const resource = useResource<{ entries: CatEntry[]; storage_error?: string }>(
  '/api/rig/operations',
  2000,
  () => props.active && automatic.value,
);
const columns = [
  { key: 'time', label: '时间' },
  { key: 'command', label: '指令' },
  { key: 'phase', label: '阶段' },
  { key: 'result', label: '结果' },
];
const rows = computed(() =>
  (resource.data.value?.entries ?? []).map((entry, index) => {
    const date = new Date(entry.time * 1000);
    return {
      key: `${entry.time}-${index}`,
      error: entry.status !== 'written',
      cells: [
        date.toLocaleString('zh-CN', { hour12: false }) +
          '.' +
          String(date.getMilliseconds()).padStart(3, '0'),
        entry.command,
        entry.phase,
        entry.status === 'written' ? '已写入' : '写入失败 · ' + (entry.error || '未知错误'),
      ],
    };
  }),
);
</script>
<template>
  <SettingsCard
    id="catOperationsCard"
    title="CAT 操作日志"
    hint="仅记录改变电台状态的 CAT 指令，不记录查询和 DTR 点划。已写入表示串口发送完成，不代表电台回读确认。日志保存到服务数据卷。"
  >
    <div class="settings-actions">
      <UiButton id="catOperationsRefresh" @click="resource.refresh">刷新日志</UiButton>
      <label class="cat-log-auto">
        <input id="catOperationsAuto" v-model="automatic" type="checkbox" />
        自动刷新
      </label>
      <UiStatus
        id="catOperationsStatus"
        :error="Boolean(resource.error.value || resource.data.value?.storage_error)"
      >
        {{
          resource.error.value ||
          (resource.data.value?.storage_error
            ? '保存异常：' + resource.data.value.storage_error
            : resource.data.value
              ? `最近 ${resource.data.value.entries.length} 条 · 最新在前`
              : '读取日志…')
        }}
      </UiStatus>
    </div>
    <LogTable label="CAT 操作日志" :columns="columns" :rows="rows" empty="暂无 CAT 写操作" />
  </SettingsCard>
</template>
