<script setup lang="ts">
import { useQueryClient } from '@tanstack/vue-query';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { RouterView, useRoute, type RouteLocationNormalized } from 'vue-router';
import { connectSocket, disconnectSocket } from '@/api/socket';
import { useRuntime } from '@/api/queries/models';
import { useTaskList } from '@/api/queries/tasks';
import AuthDialog from '@/components/AuthDialog.vue';
import JobsSheet from '@/components/JobsSheet.vue';
import LoadedModelsSheet from '@/components/LoadedModelsSheet.vue';
import { useI18n } from '@/i18n';
import { addressOf, router, SCREENS } from '@/router';
import { useAuthStore } from '@/stores/auth';
import { useJobsStore } from '@/stores/jobs';
import { usePanelsStore } from '@/stores/panels';
import { usePreferencesStore } from '@/stores/preferences';
import { applyTheme, watchSystemTheme } from '@/theme/applyTheme';
import { AppShell, IconButton, TRANSITIONS, icons, installViewTransitions, useSnackbar, type NavItem } from '@/ui';

const { t } = useI18n();
const qc = useQueryClient();
const prefs = usePreferencesStore();
const auth = useAuthStore();
const jobs = useJobsStore();
const route = useRoute();
const snackbar = useSnackbar();
const panels = usePanelsStore();
const runtime = useRuntime();
const loaded = computed(() => runtime.data.value?.resident.length ?? 0);
// The socket keeps the store current for every task, so the count follows a run as it starts and ends.
const tasks = useTaskList({ state: 'active' });
const activeCount = computed(() => (tasks.isSuccess.value ? Math.max(tasks.data.value?.items.length ?? 0, jobs.active.length) : jobs.active.length));

// REST is the source of truth for the active tasks; the socket patches them from then on.
watch(
  () => tasks.data.value,
  (page) => page && jobs.loadActive(page.items.map((j) => ({ id: j.id, kind: j.kind, model: j.title, status: j.state, waiting_for: j.waiting_for, priority: 0, error: j.error?.message ?? null, resources: {}, created_at: null, started_at: null, finished_at: null, origin: j.origin, step: null, total: null }))),
);

/** One kept-alive instance per destination, and per experiment or dataset for their detail screens. */
const viewKey = (path: string, name: unknown) => (path.startsWith('/train/') ? path : String(name));

// Pages are kept alive, so each keeps its state while another is shown; the shell's scroller is
// shared, so each page's offset in it is kept here and put back before the page is seen again.
const shell = ref<InstanceType<typeof AppShell> | null>(null);
const offsets = new Map<string, number>();
const firstPaint = ref(false);
/** The fade in is done: the class comes off, so nothing plays it again. */
const endFirstPaint = () => (firstPaint.value = false);
router.beforeEach((to, from) => {
  if (from.name && viewKey(to.fullPath, to.name) !== viewKey(from.fullPath, from.name)) offsets.set(viewKey(from.fullPath, from.name), shell.value?.content?.scrollTop ?? 0);
  return true;
});
function restoreOffset() {
  const content = shell.value?.content;
  if (content) content.scrollTop = offsets.get(viewKey(route.fullPath, route.name)) ?? 0;
}
router.afterEach((to, from) => {
  if (viewTransitions.value && viewKey(to.fullPath, to.name) !== viewKey(from.fullPath, from.name)) nextTick(restoreOffset);
});
// A dataset's or an experiment's card and its page morph into each other, opening and going back alike.
const morphKey = (r: RouteLocationNormalized): string | null => {
  const p = r.params as Record<string, string>;
  if (r.name === 'dataset') return `dataset:${p.id}`;
  if (r.name === 'experiment') return `experiment:${p.id}`;
  return null;
};
const LISTS: Record<string, string> = { dataset: 'train', experiment: 'train' };
const viewTransitions = installViewTransitions(router, {
  morph: (to, from) => (LISTS[String(to.name)] === from.name ? morphKey(to) : LISTS[String(from.name)] === to.name ? morphKey(from) : null),
});
// A refresh is a page load, not a navigation, so no view transition covers it: the page it opens on
// fades in itself instead (``.first-paint`` in motion.css). Without the API that page is entered
// through Vue's own <Transition>, which plays the same fade.
firstPaint.value = viewTransitions.value;

const themeOptions = () => ({ mode: prefs.prefs.theme, sourceColor: prefs.prefs.sourceColor, contrast: prefs.prefs.contrast });
watch(() => [prefs.prefs.theme, prefs.prefs.sourceColor, prefs.prefs.contrast], () => applyTheme(themeOptions()), { immediate: true });
watch(() => prefs.prefs.motion, (m) => (document.documentElement.dataset.motion = m), { immediate: true });
const stopTheme = watchSystemTheme(themeOptions);
const { locale } = useI18n();
watch(locale, (l) => (document.documentElement.lang = l), { immediate: true });
watch(
  () => route.meta.screen,
  (s) => {
    if (s && (SCREENS as readonly string[]).includes(s)) prefs.prefs.lastScreen = s;
  },
);

// A task started on another screen that finishes or fails is announced; a failure links to its log.
const stopJobs = jobs.onFinished((job, origin) => {
  if (origin && origin === route.meta.screen) return;
  if (job.status === 'completed') snackbar.show(t('jobs.finished', { title: job.model || job.id }));
  else if (job.status === 'failed' || job.status === 'interrupted')
    snackbar.show(t('jobs.failed', { title: job.model || job.id }), { error: true, actionLabel: t('jobs.openLog'), action: () => panels.openJobs(job.id), timeout: 8000 });
});

// The socket carries the token when there is one and connects either way: a server without one
// accepts the connection, and waiting for a token that will never come would leave the page
// polling for what the events push.
const connect = () => connectSocket(qc);
onMounted(() => {
  prefs.loadFromServer();
  connect();
});
watch(
  () => auth.token,
  () => {
    // The handshake read the old credential: reconnect with the new one and refetch what is on screen.
    disconnectSocket();
    connect();
    qc.invalidateQueries();
  },
);
onBeforeUnmount(() => {
  stopTheme();
  stopJobs();
  disconnectSocket();
});

const nav = computed<NavItem[]>(() => [
  { to: addressOf('inspect'), label: t('nav.inspect'), icon: icons.Aperture },
  { to: addressOf('models'), label: t('nav.models'), icon: icons.Boxes },
  { to: addressOf('history'), label: t('nav.history'), icon: icons.History },
  { to: addressOf('train'), label: t('nav.train'), icon: icons.GraduationCap },
]);
const footer = computed<NavItem[]>(() => [{ to: '/settings', label: t('nav.settings'), icon: icons.Settings }]);
// The top bar always names the app; the rail shows where you are.
const title = computed(() => t('app.title'));
// The theme, at the far right of the top bar: light → dark → follow the system; the icon shows the
// current choice (the same three as Settings › Appearance).
const NEXT_THEME = { light: 'dark', dark: 'system', system: 'light' } as const;
const cycleTheme = () => (prefs.prefs.theme = NEXT_THEME[prefs.prefs.theme]);
// The documentation site. Its language is the reader's own, chosen there: a page has one address,
// not one per language, so the button names that address and nothing else.
const DOCS_URL = 'https://omokage.netlify.app/docs';
const themeIcon = computed(() => ({ light: icons.Sun, dark: icons.Moon, system: icons.SunMoon })[prefs.prefs.theme]);
</script>

<template>
  <AppShell ref="shell" :items="nav" :footer="footer" :title="title" :more-label="t('nav.more')">
    <template #rail-top>
      <IconButton :icon="icons.Mark" :label="t('app.title')" tonal />
    </template>
    <template #actions>
      <IconButton :icon="activeCount ? icons.Loader2 : icons.ListChecks" :spin="activeCount > 0" :label="activeCount ? t('jobs.chip', { n: activeCount }) : t('jobs.idle')" :badge="activeCount || null" @click="panels.openJobs()" />
      <IconButton :icon="icons.Cpu" :label="loaded ? t('runtime.chip', { n: loaded }) : t('runtime.title')" :badge="loaded || null" @click="panels.models = true" />
      <IconButton :icon="icons.CircleHelp" :label="t('app.help')" :href="DOCS_URL" />
      <IconButton :icon="themeIcon" :label="`${t('settings.theme')}: ${t(`settings.themes.${prefs.prefs.theme}`)}`" @click="cycleTheme" />
    </template>
    <RouterView v-slot="{ Component, route: r }">
      <!-- With view transitions the browser animates the change; the view must render at once. -->
      <KeepAlive v-if="viewTransitions" :max="12">
        <component :is="Component" :key="viewKey(r.fullPath, r.name)" :class="{ 'first-paint': firstPaint }" @animationend="endFirstPaint" />
      </KeepAlive>
      <Transition v-else :name="TRANSITIONS.fadeThrough" mode="out-in" @enter="restoreOffset">
        <KeepAlive :max="12">
          <component :is="Component" :key="viewKey(r.fullPath, r.name)" />
        </KeepAlive>
      </Transition>
    </RouterView>
  </AppShell>
  <JobsSheet v-model:open="panels.jobs" :focus="panels.focus" @update:open="(v) => !v && (panels.focus = null)" />
  <LoadedModelsSheet v-model:open="panels.models" />
  <AuthDialog />
</template>
