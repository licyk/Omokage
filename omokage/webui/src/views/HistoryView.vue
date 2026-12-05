<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { useModels } from '@/api/queries/models';
import { downloadOutputsZip, exportOutputs, useOutput, useOutputActions, useOutputs, useRunHistory } from '@/api/queries/outputs';
import { useDatasetActions, useDatasets, useProjects } from '@/api/queries/datasets';
import { useTaskActions } from '@/api/queries/tasks';
import type { Output, OutputRef } from '@/api/types';
import ErrorNotice from '@/components/ErrorNotice.vue';
import RefilterPanel from '@/components/RefilterPanel.vue';
import TagList from '@/components/TagList.vue';
import { copyText } from '@/components/errors';
import { useI18n } from '@/i18n';
import { usePanelsStore } from '@/stores/panels';
import {
  AppButton,
  AppCard,
  AppDialog,
  AppMenu,
  AxisPanes,
  Badge,
  Checkbox,
  ConfirmDialog,
  DataList,
  EmptyState,
  ExpansionPanel,
  FilterChip,
  IconButton,
  SearchField,
  SelectField,
  Surface,
  Tabs,
  TextField,
  icons,
  staggerStyle,
  TRANSITIONS,
  useSnackbar,
  type MenuItem,
} from '@/ui';

/**
 * Everything produced: the outputs (search the text, filter by model and favourites, select to
 * export, hide or add to a dataset, refilter, rename, run again) and the runs (by status, retry
 * or remove). ``targetDataset`` (from a dataset's page) narrows the outputs to adding them there.
 *
 * An output reads as one card: what it says, the model it came from, and what acts on it along the
 * bottom; the whole card opens its details, so the tags, the timings and the raw result are one
 * click away instead of expanding every row at once.
 */
const props = defineProps<{ targetDataset?: string }>();
const { t, tOr } = useI18n();
const router = useRouter();
const snackbar = useSnackbar();
const models = useModels();
const actions = useOutputActions();
const projects = useProjects();
const project = ref('');
const dataset = ref(props.targetDataset ?? '');
const datasets = useDatasets(project);
const datasetActions = useDatasetActions();
const taskActions = useTaskActions();
watch(dataset, (d) => {
  const parent = datasets.data.value?.find((x) => x.id === d)?.project;
  if (parent) project.value = parent;
});
type Tab = 'outputs' | 'runs';
const tabOrder = ['outputs', 'runs'] as const;
const tab = ref<Tab>('outputs');
const tabs = computed(() => (['outputs', 'runs'] as Tab[]).map((v) => ({ value: v, label: t(`history.tabs.${v}`) })));
const error = ref<unknown>(null);
const onError = (e: unknown) => (error.value = e);

// Outputs
const q = ref('');
const settledQ = ref('');
let timer: ReturnType<typeof setTimeout> | undefined;
watch(q, (v) => {
  clearTimeout(timer);
  timer = setTimeout(() => (settledQ.value = v), 300);
});
const model = ref('');
const favourite = ref(false);
const limit = 50;
const cursor = ref<number | undefined>(undefined);
const back = ref<number[]>([]);
const page = useOutputs(() => ({ q: settledQ.value || undefined, model: model.value || undefined, favourite: favourite.value || undefined, before: cursor.value, limit }));
watch([settledQ, model, favourite, tab], () => {
  cursor.value = undefined;
  back.value = [];
});
const outputs = computed(() => page.data.value ?? []);
const modelOptions = computed(() => [{ value: '', label: t('common.all') }, ...(models.data.value ?? []).map((m) => ({ value: m.id, label: m.title }))]);
const profile = (id: string) => models.data.value?.find((m) => m.id === id);
const key = (row: Output) => `${row.run_id}/${row.item_id}`;
const selected = ref<Record<string, OutputRef>>({});
const retained = ref<Record<string, boolean>>({});
const chosen = computed(() => Object.entries(selected.value).filter(([k]) => retained.value[k]).map(([, ref]) => ref));
const selectedCount = computed(() => Object.keys(selected.value).length);
const allSelected = computed(() => outputs.value.length > 0 && outputs.value.every((row) => !!selected.value[key(row)]));
function toggle(row: Output) {
  const k = key(row);
  retained.value[k] = row.has_input;
  if (selected.value[k]) delete selected.value[k];
  else selected.value[k] = [row.run_id, row.item_id];
}
function toggleAll(value: boolean) {
  if (!value) return (selected.value = {});
  selected.value = Object.fromEntries(outputs.value.map((row) => (retained.value[key(row)] = row.has_input, [key(row), [row.run_id, row.item_id] as OutputRef])));
}
const destination = computed(() => dataset.value);
const added = ref('');
const addedCount = ref(0);
async function add(row: Output) {
  await datasetActions.addOutput.mutateAsync({ dataset: destination.value, ref: [row.run_id, row.item_id] });
  added.value = key(row);
}
async function addChosen() {
  const result = await datasetActions.addOutputs.mutateAsync({ dataset: destination.value, refs: chosen.value });
  for (const [run, item] of result.added) delete selected.value[`${run}/${item}`];
  addedCount.value = result.added.length;
  if (result.errors.length) throw new Error(result.errors.join('\n'));
}
async function favouriteRow(row: Output) {
  await actions.favourite.mutateAsync({ run: row.run_id, item: row.item_id, value: !row.favourite });
}
const renaming = ref<Output | null>(null);
const newName = ref('');
const renameOpen = computed({ get: () => !!renaming.value, set: (v) => (renaming.value = v ? renaming.value : null) });
function rename() {
  if (!renaming.value || !newName.value.trim()) return;
  actions.rename.mutate({ run: renaming.value.run_id, item: renaming.value.item_id, name: newName.value.trim() }, { onError });
  renaming.value = null;
}
const detail = ref<Output | null>(null);
const detailRef = computed<OutputRef | null>(() => (detail.value ? [detail.value.run_id, detail.value.item_id] : null));
const detailData = useOutput(detailRef);
const detailOpen = computed({ get: () => !!detail.value, set: (v) => (detail.value = v ? detail.value : null) });
const detailTags = computed(() => (detailData.data.value?.tags as { text: string; score: number; category?: string }[] | undefined) ?? []);
const detailFacts = computed(() => {
  const d = detailData.data.value;
  const row = detail.value;
  if (!d || !row) return [];
  const timings = row.timings;
  return [
    { label: t('inspect.model'), value: profile(row.model)?.title ?? row.model },
    { label: t('history.status'), value: tOr(`jobs.states.${String(d.status ?? 'completed')}`, String(d.status ?? '')) },
    { label: t('inspect.backend'), value: row.backend },
    { label: t('inspect.device'), value: row.compute_device },
    { label: t('inspect.runTimes', { load: (timings?.load ?? 0).toFixed(3), first: (timings?.first_output ?? 0).toFixed(3), total: (timings?.total ?? 0).toFixed(3) }), value: timings ? '' : null },
  ];
});
const refiltering = ref<OutputRef | null>(null);
const refilterOpen = (row: Output) => refiltering.value?.[0] === row.run_id && refiltering.value[1] === row.item_id;
function toggleRefilter(row: Output) {
  refiltering.value = refilterOpen(row) ? null : [row.run_id, row.item_id];
}
async function runAgain(row: Output) {
  router.push({ path: '/inspect', query: { edit: row.run_id, item: row.item_id } });
}
async function copy(row: Output) {
  if (await copyText(row.text)) snackbar.show(t('inspect.copied'));
}
async function exportJson() {
  try {
    const rows = await exportOutputs(Object.values(selected.value));
    const { saveBlob } = await import('@/api/client');
    saveBlob(new Blob([JSON.stringify(rows, null, 2)], { type: 'application/json' }), 'omokage-results.json');
  } catch (e) {
    onError(e);
  }
}
async function zip() {
  try {
    await downloadOutputsZip(Object.values(selected.value));
  } catch (e) {
    onError(e);
  }
}
const hiding = ref(false);
async function hide() {
  try {
    await actions.hide.mutateAsync(Object.values(selected.value));
    selected.value = {};
    hiding.value = false;
  } catch (e) {
    onError(e);
  }
}
const timings = (row: Output) => (row.timings ? t('inspect.runTimes', { load: row.timings.load.toFixed(3), first: row.timings.first_output.toFixed(3), total: row.timings.total.toFixed(3) }) : '');
const deviceOf = (row: Output) => [row.backend, row.compute_device].filter(Boolean).join(' · ');
function menu(row: Output): MenuItem[] {
  return [
    { id: 'details', label: t('common.details'), icon: icons.Eye },
    { id: 'rename', label: t('history.rename'), icon: icons.Pencil },
    { id: 'refilter', label: t('history.refilter'), icon: icons.ListFilter, disabled: profile(row.model)?.mode !== 'tags' },
    { id: 'favourite', label: t(row.favourite ? 'history.unstar' : 'history.star'), icon: icons.Star },
    { id: 'add', label: t('history.addDataset'), icon: icons.FolderInput, disabled: !destination.value || !row.has_input },
    { id: 'rerun', label: t('history.editRerun'), icon: icons.RotateCcw },
    { id: 'hide', label: t('common.hide'), icon: icons.EyeOff, danger: true },
  ];
}
function onMenu(row: Output, id: string) {
  if (id === 'details') detail.value = row;
  else if (id === 'rename') {
    newName.value = row.name;
    renaming.value = row;
  } else if (id === 'refilter') toggleRefilter(row);
  else if (id === 'favourite') favouriteRow(row).catch(onError);
  else if (id === 'add') add(row).catch(onError);
  else if (id === 'rerun') runAgain(row);
  else if (id === 'hide') actions.hide.mutate([[row.run_id, row.item_id]], { onError });
}

// Runs
const TERMINAL = ['completed', 'failed', 'cancelled', 'partial', 'interrupted'];
const status = ref('');
const offset = ref(0);
const runs = useRunHistory({ status: status.value, limit, offset: offset.value });
watch(status, () => (offset.value = 0));
const statusOptions = computed(() => [{ value: '', label: t('common.all') }, ...['queued', 'running', ...TERMINAL].map((s) => ({ value: s, label: tOr(`jobs.states.${s}`, s) }))]);
const statusTone = (s: string) => (s === 'completed' ? 'primary' : s === 'failed' ? 'error' : s === 'running' ? 'primary' : 'warning') as 'primary' | 'error' | 'warning';
async function retryRun(id: string, failedOnly = false) {
  const result = await taskActions.retry.mutateAsync({ id, failedOnly });
  const run = result.run_id ?? result.id;
  if (run) usePanelsStore().openJobs(run);
}
async function removeRun(id: string) {
  await taskActions.remove.mutateAsync(id).catch(onError);
}
</script>

<template>
  <div class="history">
    <header class="bar">
      <Tabs v-model="tab" :tabs="tabs" class="tabs" />
      <template v-if="tab === 'outputs'">
        <SearchField v-model="q" :label="t('history.search')" :placeholder="t('history.search')" class="search" />
        <SelectField v-model="model" :label="t('inspect.model')" :options="modelOptions" class="model" />
        <FilterChip v-model="favourite" :label="t('history.favourites')" />
      </template>
      <SelectField v-else v-model="status" :label="t('history.status')" :options="statusOptions" class="model" />
    </header>
    <ErrorNotice v-if="error || page.error.value" :error="error || page.error.value" dismissible @dismiss="error = null" />
    <AxisPanes :value="tab" :order="tabOrder">
      <div v-if="tab === 'outputs'" key="outputs" class="sections">
        <Surface :level="0" shape="large" class="toolbar">
          <div class="toolbar-row">
            <Checkbox :model-value="allSelected" :label="t('history.selectAll')" :disabled="!outputs.length" @update:model-value="toggleAll" />
            <span class="type-body-small muted">{{ t('history.selected', { n: selectedCount }) }}</span>
            <div class="actions">
              <AppButton variant="text" :icon="icons.Download" :disabled="!selectedCount" @click="exportJson">{{ t('history.exportSelected') }}</AppButton>
              <AppButton variant="text" :icon="icons.Package" :disabled="!selectedCount" @click="zip">{{ t('history.resultZip') }}</AppButton>
              <AppButton v-if="!props.targetDataset" variant="text" :icon="icons.EyeOff" :disabled="!selectedCount" @click="hiding = true">{{ t('history.hideResults') }}</AppButton>
            </div>
          </div>
          <div v-if="!props.targetDataset" class="toolbar-row">
            <SelectField v-model="project" :label="t('history.project')" :options="[{ value: '', label: t('common.choose') }, ...(projects.data.value ?? []).map((p) => ({ value: p.id, label: p.name }))]" />
            <SelectField v-model="dataset" :label="t('history.dataset')" :disabled="!project" :options="[{ value: '', label: t('common.choose') }, ...(datasets.data.value ?? []).map((d) => ({ value: d.id, label: d.name }))]" />
            <div class="actions">
              <AppButton variant="tonal" :icon="icons.FolderInput" :disabled="!destination || !chosen.length" @click="addChosen().catch(onError)">{{ t('history.bulkAdd', { count: chosen.length }) }}</AppButton>
              <span v-if="addedCount" class="type-body-small muted">{{ t('history.addedCount', { count: addedCount }) }}</span>
            </div>
          </div>
        </Surface>

        <EmptyState v-if="page.isSuccess.value && !outputs.length" :icon="icons.History" :title="t('history.empty')" />
        <TransitionGroup v-else :name="TRANSITIONS.list" tag="div" class="list">
          <AppCard v-for="(row, i) in outputs" :key="key(row)" variant="outlined" class="output" :class="{ picked: !!selected[key(row)] }" :style="staggerStyle(i)">
            <div class="head" @click="detail = row">
              <Checkbox :model-value="!!selected[key(row)]" :label="t('history.selectOutput', { name: row.name })" @click.stop @update:model-value="toggle(row)" />
              <div class="titles">
                <span class="type-body-large name">{{ row.name }}</span>
                <div class="facts">
                  <Badge :value="profile(row.model)?.title ?? row.model" tone="neutral" />
                  <Badge v-if="row.favourite" :value="t('history.favourite')" tone="primary" />
                  <span v-if="deviceOf(row)" class="type-body-small muted">{{ deviceOf(row) }}</span>
                </div>
              </div>
              <IconButton :icon="icons.Star" :label="t(row.favourite ? 'history.unstar' : 'history.star')" @click.stop="favouriteRow(row).catch(onError)" />
              <IconButton :icon="icons.Eye" :label="t('common.details')" @click.stop="detail = row" />
            </div>
            <p class="type-body-medium text">{{ row.text }}</p>
            <div class="foot">
              <span v-if="timings(row)" class="type-body-small muted">{{ timings(row) }}</span>
              <span v-if="added === key(row)" class="type-body-small muted">{{ t('history.saved') }}</span>
              <div class="actions">
                <AppButton variant="text" :icon="icons.Copy" @click="copy(row)">{{ t('inspect.copy') }}</AppButton>
                <AppButton variant="text" :icon="icons.RotateCcw" @click="runAgain(row)">{{ t('history.editRerun') }}</AppButton>
                <AppButton v-if="row.has_input" variant="text" :icon="icons.FolderInput" :disabled="!destination" @click="add(row).catch(onError)">{{ t('history.addDataset') }}</AppButton>
                <span v-else class="type-body-small muted">{{ t('history.noSource') }}</span>
                <AppMenu :items="menu(row)" @select="onMenu(row, $event)">
                  <template #default="{ toggle: open }"><IconButton :icon="icons.MoreVertical" :label="t('common.actions')" @click="open" /></template>
                </AppMenu>
              </div>
            </div>
            <RefilterPanel v-if="refilterOpen(row)" :run="row.run_id" :item="row.item_id" :model="profile(row.model)" @saved="page.refetch()" />
          </AppCard>
        </TransitionGroup>
        <div class="pager">
          <AppButton variant="text" :disabled="!back.length" @click="cursor = back.pop()">{{ t('common.previous') }}</AppButton>
          <AppButton variant="text" :disabled="outputs.length < limit" @click="back.push(cursor ?? 0); cursor = outputs.at(-1)?.cursor">{{ t('common.next') }}</AppButton>
        </div>
      </div>

      <div v-else key="runs" class="sections">
        <Surface :level="0" shape="large" class="runs">
          <div v-for="run in runs.data.value ?? []" :key="run.run_id" class="run">
            <div class="titles">
              <span class="type-body-large name">{{ profile(run.model)?.title ?? run.model }}</span>
              <span class="type-body-small muted">{{ t('history.total', { n: run.total }) }} · {{ run.run_id.slice(0, 8) }}</span>
            </div>
            <Badge :value="tOr(`jobs.states.${run.status}`, run.status)" :tone="statusTone(run.status)" />
            <div class="actions">
              <AppButton v-if="run.has_input && TERMINAL.includes(run.status)" variant="text" :icon="icons.RotateCcw" @click="retryRun(run.run_id)">{{ t('history.retryJob') }}</AppButton>
              <AppButton v-if="run.has_input && TERMINAL.includes(run.status) && run.status !== 'completed'" variant="text" @click="retryRun(run.run_id, true)">{{ t('history.retryFailed') }}</AppButton>
              <AppButton variant="text" :icon="icons.Aperture" @click="router.push({ path: '/inspect', query: { run: run.run_id } })">{{ t('jobs.openRun') }}</AppButton>
              <IconButton :icon="icons.Trash2" :label="t('common.remove')" :disabled="!TERMINAL.includes(run.status)" @click="removeRun(run.run_id)" />
            </div>
          </div>
          <EmptyState v-if="runs.isSuccess.value && !runs.data.value?.length" :icon="icons.History" :title="t('history.empty')" />
        </Surface>
        <div class="pager">
          <AppButton variant="text" :disabled="!offset" @click="offset -= limit">{{ t('common.previous') }}</AppButton>
          <AppButton variant="text" :disabled="(runs.data.value?.length ?? 0) < limit" @click="offset += limit">{{ t('common.next') }}</AppButton>
        </div>
      </div>
    </AxisPanes>

    <AppDialog v-model:open="detailOpen" :title="detail?.name ?? t('common.details')" width="medium" :close-label="t('common.close')">
      <div v-if="detail" class="detail">
        <p class="type-body-medium text">{{ detail.text }}</p>
        <TagList v-if="detailTags.length" :tags="detailTags" :text="detail.text" />
        <DataList :rows="detailFacts" />
        <ExpansionPanel :label="t('history.rawResult')">
          <pre class="type-body-small raw">{{ JSON.stringify(detailData.data.value ?? {}, null, 2) }}</pre>
        </ExpansionPanel>
      </div>
      <template #actions>
        <AppButton variant="text" :icon="icons.Copy" @click="detail && copy(detail)">{{ t('inspect.copy') }}</AppButton>
        <AppButton variant="text" :icon="icons.RotateCcw" @click="detail && runAgain(detail)">{{ t('history.editRerun') }}</AppButton>
        <AppButton @click="detailOpen = false">{{ t('common.close') }}</AppButton>
      </template>
    </AppDialog>
    <AppDialog v-model:open="renameOpen" :title="t('history.rename')" width="small" :close-label="t('common.close')">
      <TextField v-model="newName" :label="t('common.name')" @enter="rename" />
      <template #actions>
        <AppButton variant="text" @click="renaming = null">{{ t('common.cancel') }}</AppButton>
        <AppButton :disabled="!newName.trim()" @click="rename">{{ t('common.save') }}</AppButton>
      </template>
    </AppDialog>
    <ConfirmDialog v-model:open="hiding" :title="t('history.hideResults')" :message="t('history.selected', { n: selectedCount })" :confirm-label="t('common.hide')" :cancel-label="t('common.cancel')" danger @confirm="hide" />
  </div>
</template>

<style scoped>
.history { display: flex; flex-direction: column; gap: var(--app-space-4); padding: var(--app-space-4) var(--app-space-6) var(--app-space-6); min-width: 0; }
.bar { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2) var(--app-space-3); }
.tabs { flex: 1; min-width: 200px; }
.search { flex: 1; min-width: 220px; }
.model { min-width: 200px; }
.sections { display: flex; flex-direction: column; gap: var(--app-space-3); min-width: 0; }
.toolbar { display: flex; flex-direction: column; gap: var(--app-space-3); padding: var(--app-space-3) var(--app-space-4); min-width: 0; }
.toolbar-row { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2) var(--app-space-3); }
.toolbar-row > * { min-width: 0; }
.toolbar-row .actions { margin-left: auto; }
.toolbar-row > :deep(md-outlined-select) { flex: 1 1 200px; }
.list { position: relative; display: flex; flex-direction: column; gap: var(--app-space-2); min-width: 0; }
.output { gap: var(--app-space-2); padding: var(--app-space-3) var(--app-space-4); min-width: 0; }
.output.picked { border-color: var(--md-sys-color-primary); }
.head { display: flex; align-items: center; gap: var(--app-space-2); min-width: 0; cursor: pointer; }
.titles { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0; }
.name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.facts { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2); }
.text { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.foot { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2); }
.foot .actions { margin-left: auto; display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-1) var(--app-space-2); }
.actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-1) var(--app-space-2); }
.runs { display: flex; flex-direction: column; padding: var(--app-space-1) var(--app-space-4); min-width: 0; }
.run { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2) var(--app-space-3); padding: var(--app-space-3) 0; border-bottom: 1px solid var(--md-sys-color-outline-variant); }
.run:last-of-type { border-bottom: 0; }
.run .titles { flex: 1 1 220px; }
.detail { display: flex; flex-direction: column; gap: var(--app-space-3); min-width: 0; }
.raw { margin: 0; padding: var(--app-space-2); border-radius: var(--md-sys-shape-corner-small); background: var(--md-sys-color-surface-container-high); max-height: 320px; overflow: auto; }
.pager { display: flex; align-items: center; justify-content: center; gap: var(--app-space-3); }
.muted { margin: 0; color: var(--md-sys-color-on-surface-variant); }
@container app-content (max-width: 599px) {
  .history { padding: var(--app-space-3); }
  .output { padding: var(--app-space-3); }
  .foot .actions { margin-left: 0; }
}
</style>
