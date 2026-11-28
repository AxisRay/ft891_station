import { createApp, defineAsyncComponent } from 'vue';

const element = document.getElementById('app');
if (!element) throw new Error('Missing application mount point');
const pages = {
  login: defineAsyncComponent(() => import('./pages/LoginPage.vue')),
  settings: defineAsyncComponent(() => import('./pages/SettingsPage.vue')),
  console: defineAsyncComponent(() => import('./pages/ConsolePage.vue')),
};
// The source-only development shell selects a page without starting a backend.
if (import.meta.env.DEV) {
  element.dataset.page = new URLSearchParams(location.search).get('page') || element.dataset.page;
  element.dataset.consoleClass =
    new URLSearchParams(location.search).get('remote') === '1' ? 'receiver remote' : 'receiver';
}
const page = element.dataset.page as keyof typeof pages;
if (!(page in pages)) throw new Error('Unknown application page');
createApp(pages[page]).mount(element);
