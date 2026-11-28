import { ref, shallowRef } from 'vue';
import { errorMessage, request } from '../lib/api';
import { usePolling } from './usePolling';

/** Versioned reads cannot overwrite a newer successful mutation. */
export function useResource<T>(path: string, interval: number, enabled = () => true) {
  const data = shallowRef<T>();
  const error = ref('');
  let revision = 0;
  function replace(value: T) {
    revision++;
    data.value = value;
    error.value = '';
  }
  const { refresh } = usePolling(
    async (signal) => {
      const started = revision;
      try {
        const value = await request<T>(path, { signal });
        if (started === revision) {
          data.value = value;
          error.value = '';
        }
      } catch (failure) {
        if (!signal.aborted && started === revision) error.value = errorMessage(failure);
      }
    },
    interval,
    enabled,
  );
  return { data, error, refresh, replace };
}
