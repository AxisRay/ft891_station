import { ref } from 'vue';
import { errorMessage } from '../lib/api';

export function useAction(initialMessage = '') {
  const busy = ref(false);
  const message = ref(initialMessage);
  const failed = ref(false);
  async function run<T>(action: () => Promise<T>, success?: string): Promise<T | undefined> {
    if (busy.value) return;
    busy.value = true;
    failed.value = false;
    message.value = '正在处理…';
    try {
      const result = await action();
      message.value = success ?? '已保存';
      return result;
    } catch (error) {
      failed.value = true;
      message.value = errorMessage(error);
    } finally {
      busy.value = false;
    }
  }
  return { busy, message, failed, run };
}
