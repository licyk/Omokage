import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query';
import { createPinia } from 'pinia';
import { createApp } from 'vue';
import { ApiError } from '@/api/client';
import '@/theme/tokens.css';
import { consumeCollectionEntry } from '@/collection/session';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      // Client errors (bad input, not found, needs a token) are not worth retrying.
      retry: (count, error) => !(error instanceof ApiError && error.status >= 400 && error.status < 500) && count < 2,
    },
  },
});

async function boot() {
  const entry = consumeCollectionEntry();
  if (entry) {
    const { default: CollectionView } = await import('@/collection/CollectionView.vue');
    createApp(CollectionView, { entry }).use(createPinia()).mount('#app');
  } else {
    const [{ default: App }, { router }] = await Promise.all([import('@/App.vue'), import('@/router')]);
    createApp(App).use(createPinia()).use(router).use(VueQueryPlugin, { queryClient }).mount('#app');
  }
}
void boot();
