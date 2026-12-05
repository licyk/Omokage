<script setup lang="ts">
import { computed, ref } from 'vue';
import { useRouter } from 'vue-router';
import { useMeta, useSettings } from '@/api/queries/app';
import { useAssetActions, useAssets, useEngines, useModelActions, useModels, useRuntime } from '@/api/queries/models';
import type { AssetInfo, ModelInfo } from '@/api/types';
import EngineCard from '@/components/EngineCard.vue';
import ErrorNotice from '@/components/ErrorNotice.vue';
import ResourceRow, { type ResourceState } from '@/components/ResourceRow.vue';
import ServerPathDialog from '@/components/ServerPathDialog.vue';
import { useI18n } from '@/i18n';
import { usePreferencesStore } from '@/stores/preferences';
import { AppButton, AxisPanes, Badge, ConfirmDialog, EmptyState, SearchField, SelectField, Surface, Tabs, icons, useSnackbar } from '@/ui';

/** Models (the catalogue with downloads, imports and registrations), Engines (availability, licences, devices) and shared assets. */
const { t } = useI18n();
const router = useRouter();
const prefs = usePreferencesStore();
const snackbar = useSnackbar();
const meta = useMeta();
const settings = useSettings();
const models = useModels();
const runtime = useRuntime();
const engines = useEngines();
const assets = useAssets();
const actions = useModelActions();
const assetActions = useAssetActions();
type Tab = 'models' | 'engines' | 'assets';
const tabOrder = ['models', 'engines', 'assets'] as const;
const tab = ref<Tab>('models');
const tabs = computed(() => (['models', 'engines', 'assets'] as Tab[]).map((v) => ({ value: v, label: t(`models.tabs.${v}`) })));
const error = ref<unknown>(null);
const onError = (e: unknown) => (error.value = e);

// Models
const query = ref('');
const filter = ref<'all' | 'installed' | 'available'>('all');
const filterOptions = computed(() => [
  { value: 'all', label: t('common.all') },
  { value: 'installed', label: t('inspect.installed') },
  { value: 'available', label: t('inspect.available') },
]);
const visible = computed(() =>
  (models.data.value ?? []).filter(
    (m) => (m.title + ' ' + m.id + ' ' + m.engine).toLowerCase().includes(query.value.toLowerCase()) && (filter.value === 'all' || (filter.value === 'installed') === m.installed),
  ),
);
const size = (bytes: number) => (bytes >= 2 ** 30 ? `${(bytes / 2 ** 30).toFixed(2)} GiB` : `${(bytes / 2 ** 20).toFixed(1)} MiB`);
const downloadJob = (m: ModelInfo) => runtime.data.value?.downloads.find((d) => d.model === m.id && d.status !== 'ready')?.job_id ?? null;
const resident = (id: string) => runtime.data.value?.resident.filter((r) => r.model === id) ?? [];
const state = (m: ModelInfo): ResourceState => (downloadJob(m) ? 'downloading' : m.installed ? 'installed' : m.partial ? 'partial' : 'missing');
const details = (m: ModelInfo) =>
  [
    t(m.installed ? 'inspect.installed' : m.partial ? 'models.partial' : 'inspect.available'),
    t('models.files', { present: m.files_present, total: m.file_count }),
    m.size_bytes ? size(m.size_bytes) : '',
    m.engine,
    ...resident(m.id).map((r) => t('models.inMemory', { device: r.slot, dtype: r.dtype, state: t(r.busy ? 'runtime.busy' : 'runtime.idle') })),
  ]
    .filter(Boolean)
    .join(' · ');
function verify(m: ModelInfo) {
  actions.verify.mutate(m.id, {
    onSuccess: (r) => snackbar.show(r.ok ? t('models.verified', { n: r.checked ?? m.file_count }) : t('models.damaged', { files: (r.bad ?? []).join(', ') })),
    onError,
  });
}
const deleting = ref<ModelInfo | null>(null);
const confirmOpen = computed({ get: () => !!deleting.value, set: (v) => (deleting.value = v ? deleting.value : null) });
function remove() {
  if (deleting.value) actions.remove.mutate(deleting.value.id, { onError });
  deleting.value = null;
}
function use(m: ModelInfo) {
  prefs.prefs.inspectModel = m.id;
  router.push('/inspect');
}
/**
 * Import: the operator points at a folder that already holds a model's weights, and what it is is
 * read from the files — the catalogue template they match, or a user model registered under one.
 * There is nothing to fill in first, as Mizuoto's import is a folder picker and no form.
 */
const importOpen = ref(false);
/** Why the folder could not be taken as it is: said inside the dialog, not under the page. */
const importNotice = ref('');
async function onImport(path: string) {
  if (!path) return;
  importNotice.value = '';
  try {
    const found = await actions.identify.mutateAsync(path);
    if (!found.length) {
      // Nothing matched: the folder is registered under its own name, which the dialog offers.
      importNotice.value = t('models.notRecognised');
      chose.value = { path, options: [] };
      return;
    }
    // One match installs as it is; several are the operator's to tell apart.
    if (found.length > 1) {
      chose.value = { path, options: found };
      return;
    }
    importOpen.value = false;
    actions.importFolder.mutate({ model: found[0], path }, { onSuccess: (m) => snackbar.show(t('models.imported', { id: (m as { id?: string }).id ?? found[0] })), onError });
  } catch (e) {
    importOpen.value = false;
    onError(e);
  }
}
/** A folder the catalogue does not know: registered as a user model, under the name of the folder. */
function register(path: string) {
  const name = path.split(/[\\/]/).filter(Boolean).pop() ?? 'model';
  chose.value = null;
  importNotice.value = '';
  actions.register.mutate(
    { name, path, template: null },
    { onSuccess: (m) => snackbar.show(t('models.registered', { id: m.id })), onError },
  );
}
const chose = ref<{ path: string; options: string[] } | null>(null);
const choseOpen = computed({ get: () => !!chose.value, set: (v) => (chose.value = v ? chose.value : null) });
function pickTemplate(model: string) {
  if (!chose.value) return;
  actions.importFolder.mutate({ model, path: chose.value.path }, { onSuccess: () => snackbar.show(t('models.imported', { id: model })), onError });
  chose.value = null;
  importNotice.value = '';
}

// Engines
const orderedEngines = computed(() => [...(engines.data.value ?? [])]);
const hosts = computed(() => Object.keys(settings.data.value?.hosts ?? {}));
const policy = (id: string) => (settings.data.value?.engines?.[id] as Record<string, unknown> | undefined) ?? null;

// Assets
const assetGroups = computed(() =>
  (engines.data.value ?? []).map((e) => ({ engine: e, assets: (assets.data.value ?? []).filter((a) => a.models.some((m) => models.data.value?.find((x) => x.id === m)?.engine === e.id)) })).filter((g) => g.assets.length),
);
const assetState = (a: AssetInfo): ResourceState => (a.cached ? 'installed' : 'missing');
const assetDetails = (a: AssetInfo) => [size(a.size), t(a.cached ? 'models.cached' : 'models.uncached'), t('models.usedBy', { models: a.models.join(', ') })].join(' · ');
</script>

<template>
  <div class="models">
    <header class="bar">
      <Tabs v-model="tab" :tabs="tabs" class="tabs" />
      <AppButton v-if="tab === 'models' && meta.data.value" variant="tonal" :icon="icons.FolderInput" @click="importOpen = true">{{ t('models.import') }}</AppButton>
    </header>
    <ErrorNotice v-if="error" :error="error" dismissible @dismiss="error = null" />
    <AxisPanes :value="tab" :order="tabOrder">
      <div v-if="tab === 'models'" key="models" class="sections">
        <header class="filters">
          <SearchField v-model="query" :label="t('inspect.find')" :placeholder="t('models.nameOrId')" class="search" />
          <SelectField v-model="filter" :label="t('models.installation')" :options="filterOptions" />
        </header>
        <p v-if="!visible.length" class="type-body-medium muted">{{ t('common.noMatches') }}</p>
        <Surface :level="0" shape="large" class="section">
          <ResourceRow
            v-for="m in visible"
            :key="m.id"
            :title="m.title"
            :details="details(m)"
            :state="state(m)"
            :job-id="downloadJob(m)"
            :verifiable="m.installed"
            :deletable="m.installed || m.partial"
            :busy="actions.remove.isPending.value"
            :open-label="t('models.use')"
            @download="actions.download.mutate(m.id, { onError })"
            @verify="verify(m)"
            @open="use(m)"
            @delete="deleting = m"
          >
            <Badge v-if="m.missing.length" :value="t('inspect.missing')" tone="warning" />
          </ResourceRow>
        </Surface>
      </div>
      <div v-else-if="tab === 'assets'" key="assets" class="sections">
        <p class="type-body-medium muted">{{ t('models.assetsHint') }}</p>
        <EmptyState v-if="!assetGroups.length" :icon="icons.Package" :title="t('common.empty')" />
        <Surface v-for="g in assetGroups" :key="g.engine.id" :level="0" shape="large" class="section">
          <h2 class="type-title-medium">{{ g.engine.id }}</h2>
          <ResourceRow
            v-for="a in g.assets"
            :key="a.sha256"
            :title="a.name"
            :details="assetDetails(a)"
            :state="assetState(a)"
            deletable
            @download="assetActions.download.mutate(a.sha256, { onError })"
            @delete="assetActions.remove.mutate(a.sha256, { onError })"
          />
        </Surface>
      </div>
      <div v-else key="engines" class="sections">
        <EngineCard v-for="e in orderedEngines" :key="e.id" :engine="e" :policy="policy(e.id)" :hosts="hosts" />
      </div>
    </AxisPanes>

    <ServerPathDialog v-model:open="importOpen" single :title="t('models.import')" :hint="t('models.importHint')" @select="onImport" />
    <!-- What the folder turned out to be: said here, where the folder was just chosen. -->
    <AppDialog v-model:open="choseOpen" :title="t('models.chooseTemplate')" width="small" :close-label="t('common.close')">
      <!-- The title asks which model this is; the path it came from is the only thing to add. -->
      <p v-if="chose?.path" class="type-body-small muted path" :title="chose.path">{{ chose.path }}</p>
      <div v-if="importNotice" class="notice-box" role="alert">{{ importNotice }}</div>
      <div v-if="chose?.options.length" class="templates">
        <AppButton v-for="option in chose?.options ?? []" :key="option" variant="tonal" @click="pickTemplate(option)">{{ option }}</AppButton>
      </div>
      <template #actions>
        <AppButton variant="text" @click="chose = null">{{ t('common.cancel') }}</AppButton>
        <AppButton variant="text" :icon="icons.FolderInput" @click="chose && register(chose.path)">{{ t('models.register') }}</AppButton>
      </template>
    </AppDialog>
    <ConfirmDialog v-model:open="confirmOpen" :title="t('common.delete')" :message="t('models.deleteConfirm', { name: deleting?.title ?? '' })" :confirm-label="t('common.delete')" :cancel-label="t('common.cancel')" danger @confirm="remove" />
  </div>
</template>

<style scoped>
.models { display: flex; flex-direction: column; gap: var(--app-space-4); padding: var(--app-space-4) var(--app-space-6) var(--app-space-6); min-width: 0; }
.bar {
  position: sticky; top: 0; z-index: var(--app-z-dropdown);
  display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2) var(--app-space-3);
  margin: calc(-1 * var(--app-space-4)) calc(-1 * var(--app-space-6)) 0; padding: var(--app-space-3) var(--app-space-6);
  background: var(--md-sys-color-surface-container-low); border-bottom: 1px solid var(--md-sys-color-outline-variant);
}
.tabs { flex: 1; min-width: 240px; }
.sections { display: flex; flex-direction: column; gap: var(--app-space-4); }
.section { display: flex; flex-direction: column; gap: var(--app-space-2); padding: var(--app-space-3) var(--app-space-2) var(--app-space-3) var(--app-space-4); min-width: 0; }
.section h2 { margin: 0 0 var(--app-space-1) var(--app-space-4); }
.filters { display: flex; flex-wrap: wrap; gap: var(--app-space-3); align-items: flex-start; }
.search { flex: 1; min-width: 220px; }
.row { display: flex; flex-wrap: wrap; gap: var(--app-space-3); align-items: flex-start; }
.row > * { flex: 1 1 220px; min-width: 0; }
.inline { display: flex; align-items: center; gap: var(--app-space-2); min-height: var(--app-field-height); }
.block { display: flex; flex-direction: column; gap: var(--app-space-3); min-width: 0; }
p { margin: 0; }
.muted { color: var(--md-sys-color-on-surface-variant); }
.register { margin: var(--app-space-2) 0 0; }
.notice-box { padding: var(--app-space-2) var(--app-space-3); border-radius: var(--md-sys-shape-corner-medium); background: var(--md-sys-color-error-container); color: var(--md-sys-color-on-error-container); }
/* The folder the weights came from: cut at its start, so the folder itself stays in view. */
.path { margin: 0; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; direction: rtl; text-align: left; }
@container app-content (max-width: 599px) {
  .models { padding: var(--app-space-3); }
  .bar { margin: calc(-1 * var(--app-space-3)) calc(-1 * var(--app-space-3)) 0; padding: var(--app-space-2) var(--app-space-3); }
}
</style>
