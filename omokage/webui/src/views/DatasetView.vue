<script setup lang="ts">
import MediaImage from '@/components/MediaImage.vue';
import { computed, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { api, checked, fetchApi, unwrap, urls } from '@/api/client';
import { exportDataset, useAllDatasets, useDatasetActions, useDatasetRows, useProjects, type RowFilter } from '@/api/queries/datasets';
import type { Candidate, Options, Sample } from '@/api/types';
import ErrorNotice from '@/components/ErrorNotice.vue';
import NewExperimentDialog from '@/components/NewExperimentDialog.vue';
import RefilterPanel from '@/components/RefilterPanel.vue';
import ServerPathDialog from '@/components/ServerPathDialog.vue';
import TagList from '@/components/TagList.vue';
import { useI18n } from '@/i18n';
import { usePanelsStore } from '@/stores/panels';
import {
  AppButton,
  AppDialog,
  Badge,
  Checkbox,
  ConfirmDialog,
  DropZone,
  EmptyState,
  FieldRow,
  IconButton,
  PageFooter,
  SearchField,
  SelectField,
  Surface,
  Switch,
  TextArea,
  TextField,
  icons,
  morphStyle,
} from '@/ui';

/**
 * One dataset: its images (upload, import a folder, search and filter, select to exclude or to
 * generate candidates for), the review of a sample (its image, the candidates compared with the
 * annotation, the caption), duplicates, the image check and the export. The actions that end the
 * visit — removing it, training on it — sit in the footer.
 */
const props = defineProps<{ id: string }>();
const router = useRouter();
const panels = usePanelsStore();
const { t, tOr } = useI18n();
const actions = useDatasetActions();
const datasets = useAllDatasets();
const projects = useProjects();
const error = ref<unknown>(null);
const onError = (e: unknown) => (error.value = e);
const dataset = computed(() => (datasets.data.value ?? []).find((d) => d.id === props.id));
const projectName = computed(() => dataset.value?.project_name ?? projects.data.value?.find((p) => p.id === dataset.value?.project)?.name ?? '');

// Images: search, the issue filter and a page of rows.
const q = ref('');
const settled = ref('');
let timer: ReturnType<typeof setTimeout> | undefined;
watch(q, (v) => {
  clearTimeout(timer);
  timer = setTimeout(() => (settled.value = v), 300);
});
const issue = ref('');
const offset = ref(0);
const SIZE = 24;
watch([issue, settled], () => (offset.value = 0));
const filter = computed<RowFilter>(() => ({ q: settled.value || undefined, issue: issue.value || undefined, offset: offset.value, limit: SIZE }));
const rows = useDatasetRows(props.id, filter);
const page = computed(() => rows.data.value ?? { rows: [], total: 0 });
const issueOptions = computed(() => [{ value: '', label: t('common.all') }, ...['unreviewed', 'empty_caption', 'missing_image', 'excluded'].map((k) => ({ value: k, label: tOr(`values.${k}`, k) }))]);
const selected = ref<string[]>([]);
const chosen = (row: Sample) => selected.value.includes(row.id);
function pick(row: Sample, value: boolean) {
  selected.value = value ? [...new Set([...selected.value, row.id])] : selected.value.filter((x) => x !== row.id);
}
const allPicked = computed(() => page.value.rows.length > 0 && page.value.rows.every(chosen));
const pickAll = (value: boolean) => (selected.value = value ? page.value.rows.map((r) => r.id) : []);

// Adding images.
const uploading = ref(false);
async function upload(files: File[]) {
  uploading.value = true;
  try {
    for (const file of files) await actions.upload.mutateAsync({ dataset: props.id, file });
    await rows.refetch();
  } catch (e) {
    onError(e);
  } finally {
    uploading.value = false;
  }
}
const folder = ref('');
const browseOpen = ref(false);
const report = ref('');
async function importFolder() {
  try {
    const result = await actions.importFolder.mutateAsync({ dataset: props.id, path: folder.value });
    report.value = t('projects.found', { count: result.added.length });
    await rows.refetch();
  } catch (e) {
    onError(e);
  }
}
const checkedFiles = ref<{ checked: number; missing: number } | null>(null);
async function checkImages() {
  checkedFiles.value = await actions.checkImages.mutateAsync(props.id).catch((e) => (onError(e), null));
}
const reviewedOnly = ref(true);
const exportZip = () => exportDataset(props.id, dataset.value?.name ?? 'dataset', reviewedOnly.value).catch(onError);

// Candidates: run the catalogue over the selected images, compare, adopt.
const models = ref<{ id: string; title: string }[]>([]);
const candidateModel = ref('wd-vit-v3');
const preset = ref('');
const presets = ref<Record<string, { model?: string }>>({});
const counts = ref<{ missing: number; stale: number; current: number } | null>(null);
const submitting = ref(false);
const candidateJob = ref('');
const candidateBody = computed(() => ({ samples: selected.value, options: { model: candidateModel.value, ...(preset.value ? { preset: preset.value } : {}) } as Options }));
watch(candidateBody, () => (counts.value = null), { deep: true });
watch(preset, (value) => {
  const m = presets.value[value]?.model;
  if (m) candidateModel.value = m;
});
async function loadModels() {
  models.value = await unwrap<{ id: string; title: string }[]>(api.GET('/api/v1/models')).catch(() => []);
  presets.value = (await unwrap<Record<string, { model?: string }>>(api.GET('/api/v1/presets')).catch(() => ({}))) ?? {};
}
async function planCandidates() {
  counts.value = await actions.planCandidates.mutateAsync({ dataset: props.id, body: candidateBody.value }).catch((e) => (onError(e), null));
}
async function generate(incremental: boolean) {
  submitting.value = true;
  try {
    const result = await actions.generateCandidates.mutateAsync({ dataset: props.id, body: { ...candidateBody.value, incremental } });
    candidateJob.value = result.run_id || '';
    counts.value = null;
    if (editing.value) await loadCandidates(editing.value.id);
  } catch (e) {
    onError(e);
  } finally {
    submitting.value = false;
  }
}
const setExcluded = (excluded: boolean) => actions.setExcluded.mutate({ dataset: props.id, ids: selected.value, excluded }, { onError });

// Duplicates.
const dup = ref<{ sha256: string; samples: { id: string; name: string }[] }[] | null>(null);
async function findDuplicates() {
  dup.value = await unwrap<{ sha256: string; samples: { id: string; name: string }[] }[]>(api.GET('/api/v1/datasets/{dataset_id}/duplicates', { params: { path: { dataset_id: props.id } } })).catch((e) => (onError(e), null));
}

// The review of one image: its candidates against the annotation.
const editing = ref<Sample | null>(null);
const preview = ref('');
const candidates = ref<Candidate[]>([]);
const leftIndex = ref('-1');
const rightIndex = ref('0');
const refiltering = ref(false);
const baseline = computed(() => candidates.value[Number(leftIndex.value)]);
const choice = computed(() => candidates.value[Number(rightIndex.value)]);
const tagDiff = computed(() => {
  if (!choice.value?.tags?.length || !baseline.value?.tags?.length) return null;
  const before = new Set(baseline.value.tags.map((tag) => tag.text));
  const after = new Set(choice.value.tags.map((tag) => tag.text));
  return { added: [...after].filter((tag) => !before.has(tag)), removed: [...before].filter((tag) => !after.has(tag)) };
});
watch(choice, () => (refiltering.value = false));
async function loadCandidates(id: string) {
  candidates.value = await unwrap<Candidate[]>(api.GET('/api/v1/samples/{sample_id}/candidates', { params: { path: { sample_id: id } } })).catch(() => []);
  leftIndex.value = candidates.value.length > 1 ? '1' : '-1';
  rightIndex.value = '0';
}
async function edit(row: Sample) {
  closeSample();
  editing.value = { ...row };
  await loadCandidates(row.id);
  if (row.issues?.includes('missing_image')) return;
  const blob = await (await checked(await fetchApi(`samples/${encodeURIComponent(row.id)}/image`))).blob();
  if (editing.value?.id === row.id) preview.value = URL.createObjectURL(blob);
}
function closeSample() {
  candidates.value = [];
  editing.value = null;
  if (preview.value) URL.revokeObjectURL(preview.value);
  preview.value = '';
}
const editorOpen = computed({ get: () => !!editing.value, set: (v) => (v ? undefined : closeSample()) });
async function save() {
  if (!editing.value) return;
  try {
    await actions.saveSample.mutateAsync({ id: editing.value.id, body: { caption: editing.value.caption, reviewed: editing.value.reviewed } });
    await rows.refetch();
    closeSample();
  } catch (e) {
    onError(e);
  }
}
async function adopt() {
  if (!choice.value || !editing.value) return;
  try {
    await actions.adopt.mutateAsync({ sample: editing.value.id, ref: [choice.value.run_id, choice.value.item_id] });
    closeSample();
  } catch (e) {
    onError(e);
  }
}
const deleting = ref<Sample | null>(null);
const deleteOpen = computed({ get: () => !!deleting.value, set: (v) => (deleting.value = v ? deleting.value : null) });
async function removeSample() {
  if (!deleting.value) return;
  await actions.deleteSample.mutateAsync(deleting.value.id).catch(onError);
  closeSample();
  deleting.value = null;
}
const imageUrl = (row: Sample) => (row.issues?.includes('missing_image') ? '' : urls.sampleImage(row.id));
const inspectSample = (row: Sample) => router.push({ path: '/inspect', query: { sample: row.id, name: row.name } });

// Removing the dataset and training on it.
const removing = ref(false);
async function removeDataset() {
  await actions.deleteDataset.mutateAsync(props.id).catch(onError);
  router.push('/train');
}
const trainOpen = ref(false);
loadModels();
</script>

<template>
  <div class="dataset" :style="morphStyle(`dataset:${props.id}`)">
    <div class="sections">
      <header class="head">
        <IconButton :icon="icons.ArrowLeft" :label="t('common.back')" @click="router.push('/train')" />
        <h1 class="type-headline-small title">{{ dataset?.name ?? t('history.dataset') }}</h1>
        <Badge v-if="projectName" :value="projectName" tone="neutral" />
        <Badge :value="t('train.images', { n: dataset?.samples ?? 0 })" tone="neutral" />
      </header>
      <ErrorNotice v-if="error" :error="error" dismissible @dismiss="error = null" />

      <Surface :level="0" shape="large" class="section">
        <h2 class="type-title-medium">{{ t('train.addImages') }}</h2>
        <DropZone :label="t('train.upload')" :hint="t('train.uploadHint')" accept="image/*" :disabled="uploading" @files="upload" />
        <FieldRow>
          <TextField v-model="folder" :label="t('projects.directory')" />
          <template #end>
            <IconButton :icon="icons.FolderOpen" :label="t('common.browse')" @click="browseOpen = true" />
            <AppButton variant="tonal" :icon="icons.FolderInput" :disabled="!folder" @click="importFolder">{{ t('projects.importFolder') }}</AppButton>
          </template>
        </FieldRow>
        <p v-if="report" class="type-body-small muted">{{ report }}</p>
      </Surface>

      <Surface :level="0" shape="large" class="section">
        <div class="section-head">
          <h2 class="type-title-medium">{{ t('train.imagesTitle') }}</h2>
          <SearchField v-model="q" :label="t('history.search')" :placeholder="t('history.search')" class="search" />
          <SelectField v-model="issue" :label="t('projects.issue')" :options="issueOptions" class="issue" />
        </div>
        <div class="toolbar">
          <Checkbox :model-value="allPicked" :label="t('history.selectAll')" :disabled="!page.rows.length" @update:model-value="pickAll" />
          <span class="type-body-small muted">{{ t('history.selected', { n: selected.length }) }}</span>
          <div class="actions">
            <AppButton variant="text" :icon="icons.EyeOff" :disabled="!selected.length" @click="setExcluded(true)">{{ t('projects.excludeTraining') }}</AppButton>
            <AppButton variant="text" :icon="icons.Eye" :disabled="!selected.length" @click="setExcluded(false)">{{ t('projects.includeTraining') }}</AppButton>
            <AppButton variant="text" :icon="icons.Copy" @click="findDuplicates">{{ t('projects.findDuplicates') }}</AppButton>
            <AppButton variant="text" :icon="icons.Check" :disabled="actions.checkImages.isPending.value" @click="checkImages">{{ t('projects.checkImages') }}</AppButton>
          </div>
        </div>
        <p v-if="checkedFiles" class="type-body-small muted">{{ t('projects.checkedImages', checkedFiles) }}</p>
        <div v-if="dup" class="duplicates">
          <p v-if="!dup.length" class="type-body-small muted">{{ t('projects.noDuplicates') }}</p>
          <div v-for="group in dup" :key="group.sha256" class="dup-row">
            <code class="type-body-small">{{ group.sha256.slice(0, 12) }}</code>
            <Checkbox v-for="s in group.samples" :key="s.id" dense :label="s.name" :model-value="selected.includes(s.id)" @update:model-value="(v) => (v ? selected.push(s.id) : (selected = selected.filter((x) => x !== s.id)))" />
          </div>
        </div>

        <EmptyState v-if="rows.isSuccess.value && !page.rows.length" :icon="icons.Image" :title="t('common.empty')" />
        <div v-else class="grid">
          <article v-for="row in page.rows" :key="row.id" class="sample" :class="{ excluded: row.excluded }">
            <div class="thumb" @click="imageUrl(row) && edit(row)">
              <MediaImage v-if="imageUrl(row)" :src="imageUrl(row)" :alt="row.name" loading="lazy" />
              <span v-else class="type-body-small muted">{{ t('values.missing_image') }}</span>
            </div>
            <div class="sample-head">
              <Checkbox :model-value="chosen(row)" :label="row.name" @update:model-value="(v) => pick(row, v)" />
              <span class="type-body-small name" :title="row.name">{{ row.name }}</span>
              <Badge v-if="row.reviewed" :value="t('projects.reviewed')" tone="primary" />
              <Badge v-if="row.excluded" :value="t('projects.excluded')" tone="warning" />
            </div>
            <p class="type-body-small caption">{{ row.caption }}</p>
            <div class="actions">
              <IconButton :icon="icons.Aperture" :label="t('nav.inspect')" @click="inspectSample(row)" />
              <IconButton :icon="icons.Pencil" :label="t('common.edit')" @click="edit(row)" />
            </div>
          </article>
        </div>
        <div class="pager">
          <AppButton variant="text" :disabled="!offset" @click="offset -= SIZE">{{ t('common.previous') }}</AppButton>
          <span class="type-body-small muted">{{ t('projects.found', { count: page.total }) }}</span>
          <AppButton variant="text" :disabled="offset + SIZE >= page.total" @click="offset += SIZE">{{ t('common.next') }}</AppButton>
        </div>
      </Surface>

      <Surface :level="0" shape="large" class="section">
        <h2 class="type-title-medium">{{ t('train.candidates') }}</h2>
        <div class="row">
          <SelectField v-model="candidateModel" :label="t('inspect.model')" :options="models.map((m) => ({ value: m.id, label: m.title }))" />
          <SelectField v-model="preset" :label="t('projects.presetChoice')" :options="[{ value: '', label: t('common.none') }, ...Object.keys(presets).map((k) => ({ value: k, label: k }))]" />
          <Switch v-model="reviewedOnly" :label="t('projects.onlyReviewed')" inline />
        </div>
        <div class="actions">
          <AppButton variant="text" :icon="icons.Eye" :disabled="!selected.length" @click="planCandidates">{{ t('projects.candidatePlan') }}</AppButton>
          <span v-if="counts" class="type-body-small muted">{{ t('projects.candidateCounts', counts) }}</span>
          <AppButton v-if="counts" variant="text" :disabled="submitting || !(counts.missing + counts.stale)" @click="generate(true)">{{ t('projects.onlyChanged') }}</AppButton>
          <AppButton variant="tonal" :icon="icons.WandSparkles" :disabled="submitting || !selected.length" @click="generate(false)">{{ t('projects.generateCandidates') }} ({{ selected.length }})</AppButton>
          <AppButton v-if="candidateJob" variant="text" :icon="icons.ListChecks" @click="panels.openJobs(candidateJob)">{{ t('jobs.openRun') }}</AppButton>
          <AppButton variant="text" :icon="icons.Package" @click="exportZip">{{ t('projects.zip') }}</AppButton>
        </div>
      </Surface>
    </div>

    <PageFooter>
      <div class="actions">
        <AppButton variant="text" :icon="icons.Trash2" :disabled="!dataset" @click="removing = true">{{ t('common.delete') }}</AppButton>
        <AppButton :icon="icons.GraduationCap" :disabled="!dataset?.samples" @click="trainOpen = true">{{ t('train.trainOnIt') }}</AppButton>
      </div>
    </PageFooter>

    <AppDialog v-model:open="editorOpen" :title="editing?.name ?? ''" width="large" :close-label="t('common.close')">
      <div v-if="editing" class="editor">
        <MediaImage v-if="preview" class="preview" :src="preview" :alt="editing.name" />
        <section v-if="choice" class="block">
          <h3 class="type-title-small">{{ t('projects.compareCandidates') }}</h3>
          <div class="row">
            <SelectField v-model="leftIndex" :label="t('projects.baseline')" :options="[{ value: '-1', label: t('projects.annotation') }, ...candidates.map((c, i) => ({ value: String(i), label: `${c.model} · ${c.run_id.slice(0, 8)}` }))]" />
            <SelectField v-model="rightIndex" :label="t('projects.candidate')" :options="candidates.map((c, i) => ({ value: String(i), label: `${c.model} · ${c.run_id.slice(0, 8)}` }))" />
          </div>
          <p class="type-body-medium text">{{ baseline?.text ?? editing.caption }}</p>
          <p class="type-body-medium text">{{ choice.text }}</p>
          <TagList v-if="choice.tags?.length" :tags="choice.tags as { text: string; score: number }[]" :text="choice.text" />
          <p v-if="tagDiff" class="type-body-small diff">+ {{ tagDiff.added.join(', ') }}<br />− {{ tagDiff.removed.join(', ') }}</p>
          <div class="actions">
            <AppButton variant="text" :icon="icons.ListFilter" @click="refiltering = !refiltering">{{ t('history.refilter') }}</AppButton>
            <AppButton variant="tonal" :icon="icons.Check" @click="adopt">{{ t('projects.adoptCandidate') }}</AppButton>
          </div>
          <RefilterPanel v-if="refiltering" :key="`${choice.run_id}/${choice.item_id}`" :run="choice.run_id" :item="choice.item_id" :model="undefined" @saved="editing && loadCandidates(editing.id)" />
        </section>
        <TextArea v-model="editing.caption" :rows="4" :label="t('projects.annotation')" />
        <Switch v-model="editing.reviewed" :label="t('projects.reviewed')" />
      </div>
      <template #actions>
        <AppButton variant="text" @click="closeSample">{{ t('common.cancel') }}</AppButton>
        <IconButton :icon="icons.Trash2" :label="t('common.remove')" @click="deleting = editing" />
        <AppButton :icon="icons.Save" @click="save">{{ t('common.save') }}</AppButton>
      </template>
    </AppDialog>
    <ServerPathDialog v-model:open="browseOpen" :title="t('projects.directory')" @select="(p) => (folder = p)" />
    <NewExperimentDialog v-model:open="trainOpen" :dataset="props.id" @created="(e) => router.push(`/train/experiments/${e.id}`)" />
    <ConfirmDialog v-model:open="deleteOpen" :title="t('common.remove')" :message="t('projects.removeSample', { name: deleting?.name ?? '' })" :confirm-label="t('common.remove')" :cancel-label="t('common.cancel')" danger @confirm="removeSample" />
    <ConfirmDialog v-model:open="removing" :title="t('common.remove')" :message="t('projects.removeCollection', { name: dataset?.name ?? '' })" :confirm-label="t('common.remove')" :cancel-label="t('common.cancel')" danger @confirm="removeDataset" />
  </div>
</template>

<style scoped>
/* The page itself carries the side padding, so the footer's negative margin cancels it and not more. */
.dataset { display: flex; flex-direction: column; min-height: 100%; padding-inline: var(--app-space-6); min-width: 0; }
.sections { display: flex; flex-direction: column; gap: var(--app-space-4); flex: 1; padding-top: var(--app-space-4); min-width: 0; }
.section { display: flex; flex-direction: column; gap: var(--app-space-3); padding: var(--app-space-4) var(--app-space-5); min-width: 0; }
.section h2 { margin: 0; }
.head { display: flex; align-items: center; gap: var(--app-space-2); min-width: 0; }
.title { margin: 0; flex: 1; min-width: 0; overflow-wrap: anywhere; }
.section-head { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2) var(--app-space-3); }
.section-head h2 { flex: 1; min-width: 160px; }
.search { flex: 1 1 220px; min-width: 180px; }
.issue { flex: 0 1 200px; }
.toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2) var(--app-space-3); }
.toolbar .actions { margin-left: auto; }
.row { display: flex; flex-wrap: wrap; gap: var(--app-space-3); align-items: flex-start; }
.row > * { flex: 1 1 200px; min-width: 0; }
.actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-1) var(--app-space-2); }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(180px, 100%), 1fr)); gap: var(--app-space-3); }
.sample { display: flex; flex-direction: column; gap: var(--app-space-2); padding: var(--app-space-2); border-radius: var(--md-sys-shape-corner-medium); background: var(--md-sys-color-surface-container); min-width: 0; }
.sample.excluded { opacity: 0.6; }
.thumb { display: grid; place-items: center; aspect-ratio: 1; overflow: hidden; border-radius: var(--md-sys-shape-corner-small); background: var(--md-sys-color-surface-container-highest); cursor: zoom-in; }
.thumb img { width: 100%; height: 100%; object-fit: cover; }
.sample-head { display: flex; align-items: center; gap: var(--app-space-1); min-width: 0; }
.name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.caption { margin: 0; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow-wrap: anywhere; }
.duplicates { display: flex; flex-direction: column; gap: var(--app-space-2); }
.dup-row { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2); }
.pager { display: flex; align-items: center; justify-content: center; gap: var(--app-space-3); }
.editor { display: flex; flex-direction: column; gap: var(--app-space-3); min-width: 0; }
.block { display: flex; flex-direction: column; gap: var(--app-space-2); padding: var(--app-space-3); border-radius: var(--md-sys-shape-corner-medium); background: var(--md-sys-color-surface-container); }
.block h3 { margin: 0; }
.text { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.diff { margin: 0; color: var(--md-sys-color-tertiary); }
.preview { max-width: 100%; max-height: 40vh; object-fit: contain; align-self: center; border-radius: var(--md-sys-shape-corner-medium); }
.muted { margin: 0; color: var(--md-sys-color-on-surface-variant); }
@container app-content (max-width: 599px) {
  .dataset { padding-inline: var(--app-space-3); }
  .sections { padding-top: var(--app-space-3); }
  .section { padding: var(--app-space-3); }
}
</style>
