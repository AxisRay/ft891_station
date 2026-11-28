import type { InjectionKey } from 'vue';
export const fieldContext: InjectionKey<{ labelledby: string }> = Symbol('field');
