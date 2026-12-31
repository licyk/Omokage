import { reactive } from 'vue';
import { createRouter, createWebHashHistory, type RouteRecordRaw } from 'vue-router';
import { bootstrapAccessToken, hasEmbeddedAccessToken } from '@/stores/auth';
import { trackedScope, type TrackedScope } from '@/components/trackedFolders';

declare module 'vue-router' {
  interface RouteMeta {
    /** The destination it belongs to, for the navigation and "started on another screen". */
    screen?: string;
  }
}

export const SCREENS = ['inspect', 'models', 'history', 'train'] as const;

/** The destination the app was last on (Preferences.lastScreen), opened when the address names none. */
function lastScreen(): string {
  try {
    const value = JSON.parse(localStorage.getItem('omokage:preferences') ?? '{}').lastScreen;
    return SCREENS.includes(value) ? value : 'inspect';
  } catch {
    return 'inspect';
  }
}

const routes: RouteRecordRaw[] = [
  { path: '/', redirect: () => `/${lastScreen()}` },
  { path: '/inspect', name: 'inspect', component: () => import('@/views/InspectView.vue'), meta: { screen: 'inspect' } },
  { path: '/models', name: 'models', component: () => import('@/views/ModelsView.vue'), meta: { screen: 'models' } },
  { path: '/history', name: 'history', component: () => import('@/views/HistoryView.vue'), meta: { screen: 'history' } },
  { path: '/train', name: 'train', component: () => import('@/views/TrainView.vue'), meta: { screen: 'train' } },
  { path: '/train/experiments/:id', name: 'experiment', component: () => import('@/views/ExperimentView.vue'), props: true, meta: { screen: 'train' } },
  { path: '/train/datasets/:id', name: 'dataset', component: () => import('@/views/DatasetView.vue'), props: true, meta: { screen: 'train' } },
  { path: '/settings', name: 'settings', component: () => import('@/views/SettingsView.vue'), meta: { screen: 'settings' } },
  { path: '/dev', name: 'dev', component: () => import('@/views/DevComponentsView.vue'), meta: { screen: 'dev' } },
  { path: '/:pathMatch(.*)*', redirect: '/inspect' },
];

// Hash history: the UI works at any deployment sub-path with no server-side rewrites.
const newEmbeddedEntry = bootstrapAccessToken();
export const router = createRouter({ history: createWebHashHistory(), routes });

// A child document keeps its explicit image context even if another screen is reloaded.
// Do not carry the scope across new embedded entries or persist it in global preferences.
const scopeKey = 'omokage:embedded-scope';
let scope: TrackedScope;
try {
  if (newEmbeddedEntry) sessionStorage.removeItem(scopeKey);
  const stored = sessionStorage.getItem(scopeKey);
  if (hasEmbeddedAccessToken() && stored !== null) {
    const parsed: unknown = JSON.parse(stored);
    if (parsed === null || typeof parsed === 'string') scope = parsed;
  }
} catch {
  // Private mode still keeps the scope in memory.
}
router.beforeEach((to) => {
  if (to.name !== 'inspect' || !hasEmbeddedAccessToken()) return true;
  const selected = trackedScope(to.query);
  if (selected !== undefined) {
    scope = selected;
    try { sessionStorage.setItem(scopeKey, JSON.stringify(scope)); } catch { /* memory only */ }
  } else if (scope !== undefined) {
    return { path: to.path, query: { ...to.query, ...(scope === null ? { tracked: '1' } : { group: scope }) }, hash: to.hash, replace: true };
  }
  return true;
});

// The address each destination was last at, so the navigation goes back to the dataset or experiment
// it left rather than to its list. Memory only.
const lastAddress = reactive<Record<string, string>>({});
router.afterEach((to) => {
  if (to.meta.screen) lastAddress[to.meta.screen] = to.fullPath;
});

export const addressOf = (screen: string): string => lastAddress[screen] ?? `/${screen}`;
