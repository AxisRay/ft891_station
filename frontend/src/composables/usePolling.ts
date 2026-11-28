import { onMounted, onUnmounted, watch } from 'vue';

/** A serial poller: hidden pages pause; unmount aborts in-flight requests. */
export function usePolling(
  load: (signal: AbortSignal) => Promise<void>,
  interval: number,
  enabled = () => true,
) {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let running = false;
  let stopped = false;
  const controller = new AbortController();
  async function refresh() {
    if (running || stopped || document.hidden) return;
    running = true;
    try {
      await load(controller.signal);
    } finally {
      running = false;
    }
  }
  async function tick() {
    try {
      if (enabled()) await refresh();
    } finally {
      if (!stopped) timer = setTimeout(tick, interval);
    }
  }
  function visible() {
    if (!document.hidden && enabled()) void refresh();
  }
  onMounted(() => {
    void tick();
    document.addEventListener('visibilitychange', visible);
  });
  onUnmounted(() => {
    stopped = true;
    clearTimeout(timer);
    controller.abort();
    document.removeEventListener('visibilitychange', visible);
  });
  watch(enabled, (value) => {
    if (value) void refresh();
  });
  return { refresh };
}
