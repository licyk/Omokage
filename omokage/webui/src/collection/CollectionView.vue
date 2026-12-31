<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue';
import { type CollectionEntry, CollectionError, collectionFetch, storeSession } from '@/collection/session';
import { applyTheme } from '@/theme/applyTheme';
import { AppButton, Checkbox, Tabs } from '@/ui';
import { resolveLocale, translate } from '@/i18n';

const props = defineProps<{ entry: CollectionEntry }>();
const t = (key: string, params?: Record<string, string | number>) => translate(resolveLocale('auto'), key, params);
interface Photo { imageId: string; name: string; rootId: string; rootLabel: string; relativeDisplayPath: string }
interface Page { snapshotId: string; items: Photo[]; total: number; collectionTotal: number; nextCursor: string | null; complete: boolean; issues: { rootLabel: string; code: string }[]; roots: { rootId: string; label: string }[]; label: string }
interface Model { id: string; title: string; installed: boolean; mode: string; languages: string[]; prompt: unknown; params: { name: string; label: string; type: string; default?: string | number | boolean; choices?: string[]; min?: number; max?: number; step?: number }[] }
interface Run { runId: string; status: string; plannedCount: number; completed: number; succeeded: number; failed: number; skipped: number; items: { imageId: string; name: string; state: string; text: string; message: string; writeStatus: string }[] }
const tab = ref<'collection'>('collection');
const token = ref(props.entry.token ?? '');
const busy = ref(false), error = ref(''), expired = ref(false);
const page = ref<Page>(), query = ref(''), root = ref(''), history = ref<string[]>([]), cursor = ref('');
const all = ref(false), selected = ref(new Set<string>()), excluded = ref(new Set<string>());
const selectedCount = computed(() => all.value ? (page.value?.collectionTotal ?? 0) - excluded.value.size : selected.value.size);
const isSelected = (id: string) => all.value ? !excluded.value.has(id) : selected.value.has(id);
const hiddenCount = computed(() => Math.max(0, selectedCount.value - (page.value?.items.filter(i => isSelected(i.imageId)).length ?? 0)));
const previews = ref<Record<string, string>>({}), preview = ref<Photo>();
let serial = 0, closed = false, timer: ReturnType<typeof setInterval> | undefined;
const models = ref<Model[]>([]), devices = ref<{ id: string; name: string }[]>([]);
const model = ref('wd-vit-v3'), device = ref('auto'), language = ref('en'), prompt = ref('Describe this image accurately for image-generation training.');
const batch = ref(1), save = ref('none'), params = ref<Record<string, string | number | boolean>>({});
const currentModel = computed(() => models.value.find(m => m.id === model.value));
const runs = ref<Run[]>([]), active = ref<string>(''), sending = ref(false);
const currentRun = computed(() => runs.value.find(r => r.runId === active.value));
const running = (status: string) => !['completed', 'failed', 'cancelled', 'interrupted', 'succeeded'].includes(status);
function fail(e: unknown) {
  error.value = e instanceof Error ? e.message : String(e);
  if (e instanceof CollectionError && (e.status === 401 || e.status === 403 || e.status === 410)) {
    expired.value = true; storeSession(null); token.value = ''; clearPreviews(); page.value = undefined; runs.value = [];
  } else if (e instanceof CollectionError && e.status === 503) {
    clearPreviews(); page.value = undefined; clear();
  }
}
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (!token.value) throw new Error(t('collection.reopenThisViewFromTheInstanceManager'));
  return (await collectionFetch(path, token.value, init)).json() as Promise<T>;
}
function clearPreviews() {
  Object.values(previews.value).forEach(URL.revokeObjectURL);
  previews.value = {}; preview.value = undefined;
}
async function load(reset = false) {
  if (!token.value || busy.value) return;
  busy.value = true; error.value = '';
  const mine = ++serial;
  clearPreviews();
  if (reset) { page.value = undefined; cursor.value = ''; history.value = []; root.value = ''; all.value = false; selected.value = new Set(); excluded.value = new Set(); }
  try {
    const params = new URLSearchParams({ limit: '30', q: query.value, root: root.value });
    if (page.value?.snapshotId) params.set('snapshotId', page.value.snapshotId);
    if (cursor.value) params.set('cursor', cursor.value);
    const result = await request<Page>('images?' + params);
    if (closed || mine !== serial) return;
    page.value = result;
    for (const item of result.items) {
      void collectionFetch('images/' + encodeURIComponent(item.imageId) + '/preview?snapshotId=' + encodeURIComponent(result.snapshotId), token.value)
        .then(r => r.blob()).then(blob => { if (!closed && serial === mine) previews.value[item.imageId] = URL.createObjectURL(blob); })
        .catch(e => { if (!closed && serial === mine && e instanceof CollectionError && (e.status === 401 || e.status === 410)) fail(e); });
    }
  } catch(e) { fail(e); } finally { busy.value = false; }
}
function filter() { cursor.value = ''; history.value = []; void load(); }
function next() { if (page.value?.nextCursor) { history.value.push(cursor.value); cursor.value = page.value.nextCursor; void load(); } }
function previous() { cursor.value = history.value.pop() ?? ''; void load(); }
function toggle(id: string) {
  const values = all.value ? excluded.value : selected.value;
  if (values.has(id)) values.delete(id); else values.add(id);
}
function selectPage() { page.value?.items.forEach(p => { if (!isSelected(p.imageId)) toggle(p.imageId); }); }
function selectAll() {
  if (!page.value?.complete || !window.confirm(t('collection.confirmAll', {count:page.value.collectionTotal}))) return false;
  all.value = true; excluded.value = new Set(); selected.value = new Set();
  return true;
}
function copy(text: string) { void navigator.clipboard.writeText(text); }
function clear() { all.value = false; selected.value = new Set(); excluded.value = new Set(); }
function resetModel() { params.value = Object.fromEntries((currentModel.value?.params ?? []).filter(p => p.default !== undefined).map(p => [p.name, p.default!])); language.value = currentModel.value?.languages[0] ?? 'en'; }
async function refreshRuns() {
  if (!token.value || closed) return;
  try {
    const result = await request<Run[]>('runs');
    if (!closed) { runs.value = result; if (!active.value && result.length) active.value = result[0]!.runId; }
  } catch(e) { if (!closed) fail(e); }
}
async function submit() {
  if (!page.value || !selectedCount.value || sending.value) return;
  sending.value = true; error.value = '';
  try {
    const selection = all.value ? {kind: 'all', except: [...excluded.value]} : {kind: 'ids', ids: [...selected.value]};
    const result = await request<{runId: string}>('runs', { method: 'POST', body: JSON.stringify({
      requestId: crypto.randomUUID(), snapshotId: page.value.snapshotId, selection, save: save.value,
      options: { model: model.value, device: device.value, language: language.value, prompt: prompt.value, batch_size: batch.value, params: params.value },
    }) });
    active.value = result.runId;
    await refreshRuns();
  } catch(e) { fail(e); } finally { sending.value = false; }
}
async function startAll() { if (selectAll()) await submit(); }
async function cancel() {
  if (!currentRun.value) return;
  try { await request('runs/' + encodeURIComponent(currentRun.value.runId) + '/cancel', {method:'POST'}); await refreshRuns(); } catch(e) { fail(e); }
}
onMounted(async () => {
  applyTheme({mode:'system', sourceColor:'#7750a6', contrast:0});
  try {
    if (props.entry.ticket) {
      const session = await collectionFetch('session', props.entry.ticket, {method:'POST'}).then(r => r.json());
      token.value = session.token;
      storeSession(token.value);
    }
    if (!token.value) { expired.value = true; throw new Error(t('collection.reopenThisViewFromTheInstanceManager')); }
    await load();
    const options = await request<{models: Model[]; devices: {id:string; name:string}[]}>('options');
    models.value = options.models; devices.value = options.devices;
    if (!models.value.some(m => m.id === model.value)) model.value = models.value[0]?.id ?? '';
    resetModel();
    await refreshRuns();
    if (!closed) timer = setInterval(() => {
      if (document.visibilityState === 'visible' && (runs.value.some(r => running(r.status)) || Date.now() % 12000 < 1200)) void refreshRuns();
    }, 1200);
  } catch(e) { fail(e); }
});
onUnmounted(() => { closed = true; serial++; clearPreviews(); if (timer) clearInterval(timer); });
</script>

<template>
  <main class="collection">
    <header><h1>{{ t('collection.promptInterrogation') }}</h1><Tabs v-model="tab" :tabs="[{value:'collection', label:t('collection.instanceImages')}]" /><p>{{ page?.label }}</p></header>
    <p v-if="error" role="alert" class="error">{{ error }} <span v-if="expired">{{ t('collection.reopenFromInstanceManagement') }}</span></p>
    <template v-if="!expired">
      <section class="panel">
        <div class="toolbar">
          <label>{{ t('collection.search') }} <input v-model="query" @keyup.enter="filter" :placeholder="t('collection.imageNameOrRelativePath')" /></label>
          <label>{{ t('collection.directory') }} <select v-model="root" @change="filter"><option value="">{{ t('collection.allDirectories') }}</option><option v-for="r in page?.roots" :key="r.rootId" :value="r.rootId">{{ r.label }}</option></select></label>
          <button :disabled="busy" @click="filter">{{ t('collection.search') }}</button>
          <button :disabled="busy" @click="load(true)">{{ t('collection.refreshImages') }}</button>
        </div>
        <p v-if="busy" role="status">{{ t('collection.scanningImages') }}</p>
        <p v-else-if="page && !page.items.length">{{ t('collection.noImagesInThisViewNoOtherInstanceDirectoriesWillBeShown') }}</p>
        <ul v-if="page?.issues.length" role="status"><li v-for="(issue, i) in page.issues" :key="i">{{ issue.rootLabel }} — {{ issue.code }}</li></ul>
        <p v-if="page">{{ page.total }} / {{ page.collectionTotal }} {{ t('collection.images') }} <span v-if="!page.complete">{{ t('collection.scanIncompleteAllImageSelectionUnavailable') }}</span></p>
        <div class="toolbar" v-if="page">
          <Checkbox :model-value="page.items.length > 0 && page.items.every(i => isSelected(i.imageId))" :indeterminate="page.items.some(i => isSelected(i.imageId)) && !page.items.every(i => isSelected(i.imageId))" :disabled="!page.items.length" @update:model-value="value => value ? selectPage() : page?.items.forEach(p => { if (isSelected(p.imageId)) toggle(p.imageId); })">{{ t('collection.selectPage') }}</Checkbox>
          <button :disabled="!page.complete || !page.collectionTotal" @click="selectAll">{{ t('collection.selectAllDirectories') }}</button>
          <button @click="clear">{{ t('collection.clearSelection') }}</button>
          <span role="status">{{ selectedCount }} {{ t('collection.selected') }} · {{ hiddenCount }} {{ t('collection.hidden') }}</span>
        </div>
        <div class="grid">
          <article v-for="item in page?.items" :key="item.imageId">
            <button class="photo" :aria-label="t('collection.preview') + item.name" @click="preview = item">
              <img v-if="previews[item.imageId]" :src="previews[item.imageId]" :alt="item.name" /><span v-else>{{ t('collection.previewUnavailable') }}</span>
            </button>
            <Checkbox dense :model-value="isSelected(item.imageId)" :label="item.name" @update:model-value="toggle(item.imageId)" />
            <small :title="item.relativeDisplayPath">{{ item.rootLabel }}/{{ item.relativeDisplayPath }}</small>
          </article>
        </div>
        <div class="toolbar"><button :disabled="busy || history.length === 0" @click="previous">{{ t('collection.previousPage') }}</button><button :disabled="busy || !page?.nextCursor" @click="next">{{ t('collection.nextPage') }}</button></div>
      </section>
      <section class="panel">
        <h2>{{ t('collection.interrogationOptions') }}</h2>
        <div class="toolbar">
          <label>{{ t('collection.model') }} <select v-model="model" @change="resetModel"><option v-for="m in models" :key="m.id" :value="m.id">{{ m.title }}{{ m.installed ? '' : t('collection.notDownloaded') }}</option></select></label>
          <label>{{ t('collection.device') }} <select v-model="device"><option value="auto">{{ t('collection.auto') }}</option><option v-for="d in devices" :key="d.id" :value="d.id">{{ d.name }}</option></select></label>
          <label>{{ t('collection.language') }} <select v-model="language"><option v-for="lang in currentModel?.languages ?? ['en']" :key="lang">{{ lang }}</option></select></label>
          <label>{{ t('collection.batchSize') }} <input v-model.number="batch" type="number" min="1" max="8" /></label>
          <label>{{ t('collection.saveCaptions') }} <select v-model="save"><option value="none">{{ t('collection.doNotWriteFiles') }}</option><option value="skip">{{ t('collection.skipExisting') }}</option><option value="fill_empty">{{ t('collection.fillEmpty') }}</option><option value="overwrite">{{ t('collection.overwrite') }}</option><option value="append">{{ t('collection.append') }}</option><option value="prepend">{{ t('collection.prepend') }}</option></select></label>
        </div>
        <label v-if="currentModel?.mode !== 'tags'">{{ t('collection.prompt') }} <textarea v-model="prompt" rows="3" /></label>
        <div class="toolbar">
          <label v-for="p in currentModel?.params" :key="p.name">{{ p.label }}
            <select v-if="p.choices?.length" v-model="params[p.name]"><option v-for="c in p.choices" :key="c">{{ c }}</option></select>
            <Checkbox v-else-if="p.type === 'boolean'" :model-value="Boolean(params[p.name])" @update:model-value="value => params[p.name] = value" />
            <input v-else v-model.number="params[p.name]" type="number" :min="p.min" :max="p.max" :step="p.step" />
          </label>
        </div>
        <AppButton :loading="sending" :disabled="!selectedCount || selectedCount > 2000 || !currentModel" @click="submit">{{ t('collection.runInterrogation') }} ({{ selectedCount }})</AppButton>
        <AppButton variant="outlined" :disabled="!page?.complete || !page.collectionTotal || page.collectionTotal > 2000 || sending || !currentModel" @click="startAll">{{ t('collection.interrogateAll') }} ({{ page?.collectionTotal ?? 0 }})</AppButton>
        <p v-if="selectedCount > 2000">{{ t('collection.atMost2000ImagesPerRunReduceYourSelection') }}</p>
      </section>
      <section class="panel">
        <h2>{{ t('collection.collectionRuns') }}</h2>
        <select v-if="runs.length" v-model="active" :aria-label="t('collection.run')"><option v-for="run in runs" :key="run.runId" :value="run.runId">{{ run.status }} · {{ run.completed }}/{{ run.plannedCount }}</option></select>
        <p v-else>{{ t('collection.noRunsYetSelectImagesToBegin') }}</p>
        <template v-if="currentRun">
          <p role="status">{{ currentRun.status }} · {{ currentRun.completed }}/{{ currentRun.plannedCount }} · {{ currentRun.succeeded }} {{ t('collection.succeeded') }} · {{ currentRun.failed }} {{ t('collection.failed') }} · {{ currentRun.skipped }} {{ t('collection.skipped') }}</p>
          <button v-if="running(currentRun.status)" @click="cancel">{{ t('collection.cancelRun') }}</button>
          <div class="results"><article v-for="item in currentRun.items" :key="item.imageId"><strong>{{ item.name }}</strong> · {{ item.state }} <p v-if="item.text">{{ item.text }} <button @click="copy(item.text)">{{ t('collection.copy') }}</button></p><small>{{ item.message || item.writeStatus }}</small></article></div>
        </template>
      </section>
    </template>
    <div v-if="preview" class="overlay" @click.self="preview = undefined"><section class="panel" role="dialog" :aria-label="preview.name"><button @click="preview = undefined">{{ t('collection.close') }}</button><p>{{ preview.name }}</p><img v-if="previews[preview.imageId]" :src="previews[preview.imageId]" :alt="preview.name" /></section></div>
  </main>
</template>
<style scoped>
.collection{font:400 1rem/1.5 var(--md-ref-typeface-plain);color:var(--md-sys-color-on-surface);background:var(--md-sys-color-surface);min-height:100vh;padding:1rem;box-sizing:border-box}
h1,h2,p{margin:0 0 .75rem} .panel{padding:1rem;margin-bottom:1rem;border-radius:var(--md-sys-shape-corner-medium);background:var(--md-sys-color-surface-container)}
.toolbar{display:flex;flex-wrap:wrap;gap:.65rem;align-items:end;margin:.6rem 0} label{display:flex;flex-direction:column;gap:.25rem;font-size:.85rem} button,select,input,textarea{font:inherit;border:1px solid var(--md-sys-color-outline);border-radius:var(--md-sys-shape-corner-small);padding:.5rem;background:var(--md-sys-color-surface);color:inherit} button{cursor:pointer} button:disabled{opacity:.5;cursor:default} .primary{background:var(--md-sys-color-primary);color:var(--md-sys-color-on-primary);margin-top:.5rem}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(135px,1fr));gap:.6rem} .grid article{min-width:0;padding:.4rem;border-radius:var(--md-sys-shape-corner-small);background:var(--md-sys-color-surface)} .grid label{flex-direction:row;align-items:center;overflow-wrap:anywhere} .grid small{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} .photo{width:100%;height:125px;display:grid;place-items:center;padding:0;overflow:hidden} .photo img{width:100%;height:100%;object-fit:contain} .error{color:var(--md-sys-color-error)} .results article{border-bottom:1px solid var(--md-sys-color-outline-variant);padding:.5rem;overflow-wrap:anywhere}.overlay{position:fixed;inset:0;display:grid;place-items:center;background:rgb(0 0 0/.5);z-index:10}.overlay img{max-width:85vw;max-height:75vh;object-fit:contain}
</style>
