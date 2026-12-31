<script setup lang="ts">
import MediaImage from '@/components/MediaImage.vue';
import { useQuery } from '@tanstack/vue-query';
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { useRoute } from 'vue-router';
import { useModels, usePlan } from '@/api/queries/models';
import { fetchOutputRequest, fetchRun, submitJob } from '@/api/queries/outputs';
import { onRunEvents } from '@/api/socket';
import { api, checked, fetchApi, saveBlob, unwrap, urls } from '@/api/client';
import type { Job, Options, RunEvent } from '@/api/types';
import ErrorNotice from '@/components/ErrorNotice.vue';
import { dropHasEntries, imagesInDrop } from '@/components/droppedFiles';
import ImageViewer, { type ViewerItem } from '@/components/ImageViewer.vue';
import InspectOptions from '@/components/InspectOptions.vue';
import JobsTray from '@/components/JobsTray.vue';
import TagList from '@/components/TagList.vue';
import FolderBrowser from '@/components/FolderBrowser.vue';
import { trackedPaths, trackedScope, type TrackedGroup, type TrackedScope } from '@/components/trackedFolders';
import { useI18n } from '@/i18n';
import { copyText, errorView } from '@/components/errors';
import { shownState, useJobsStore } from '@/stores/jobs';
import { usePreferencesStore } from '@/stores/preferences';
import { AppButton, AppIcon, AxisPanes, Badge, DropZone, EmptyState, ExpansionPanel, IconButton, PageFooter, SelectField, Skeleton, Surface, Switch, Tabs, TextField, TRANSITIONS, icons, keepLeavingInPlace, useSnackbar } from '@/ui';

/**
 * Image interrogation: what to run on, the settings, and the results as they come.
 *
 * A run goes to the queue like every other task, and its progress is the footer's — the jobs this
 * page started, the settings, then the buttons that start another. Nothing here waits for a run to
 * finish, so several can be submitted in a row and each keeps its own images and results.
 */
const { t, tOr } = useI18n();
const route = useRoute();
const scope = ref<TrackedScope>(trackedScope(route.query));
watch(() => route.fullPath, () => {
  if (route.name === 'inspect') scope.value = trackedScope(route.query);
});
const tracking = computed(() => scope.value !== undefined);
const tracked = useQuery({
  queryKey: computed(() => ['storage', 'tracked', scope.value]),
  queryFn: () => unwrap<TrackedGroup[]>(api.GET('/api/v1/storage/tracked', { params: { query: { group: scope.value ?? undefined } } })),
  enabled: computed(() => tracking.value && route.name === 'inspect'),
  refetchInterval: 2000,
});
const trackedNames = computed(() => (tracked.data.value ?? []).map((group) => group.label));

const prefs = usePreferencesStore();
const snackbar = useSnackbar();
const jobs = useJobsStore();
const models = useModels();
const planMutation = usePlan();

type Source = { sample: string } | { run: string; item: number } | { folder: string };
interface Image {
  name: string;
  file?: File;
  source?: Source;
  url?: string;
  /** Where it sat inside a dropped folder, e.g. ``photos/a.png``; absent for a loose file. */
  path?: string;
}
/** A result as it is built from the run's events: the item's name, its text so far, its tags and timings. */
interface Row {
  item_id: number;
  name: string;
  type: string;
  text?: string;
  message?: string;
  tags?: { text: string; score: number; category?: string }[];
  timings?: { load: number; first_output: number; total: number };
  backend?: string;
  compute_device?: string;
  sidecar?: string;
  write_status?: string;
}
/** One submission of this page: its images, the run it became and what has come back. */
interface Session {
  id: string;
  run: string;
  images: Image[];
  folder: string;
  items: Record<number, Row>;
  state: string;
  /** Which of its results are unfolded, by item. A new one is open; folding it stays folded. */
  open: Record<number, boolean>;
}

const defaults = (): Options =>
  ({
    model: prefs.prefs.inspectModel ?? 'wd-vit-v3',
    device: 'auto',
    dtype: 'auto',
    attention: null,
    oom_retry: null,
    oom_fallback: true,
    timeout: null,
    priority: 0,
    batch_size: 1,
    params: {},
    prompt: '',
    language: 'en',
    backend: 'auto',
    weight_budget_mb: null,
    raw: false,
    seed: null,
    preset: null,
    compile: false,
    cuda_graphs: false,
    static_cache: false,
    attention_self_test: false,
    attention_strict: false,
  }) as Options;
const options = ref<Options>(defaults());
const profile = computed(() => models.data.value?.find((m) => m.id === options.value.model));
const form = ref<InstanceType<typeof InspectOptions>>();
const images = ref<Image[]>([]);
const retain = ref(false);
const sessions = ref<Session[]>([]);
const warnings = ref<string[]>([]);
const error = ref<unknown>(null);
const settingsOpen = ref(true);
/** The folder run's own settings: folded until they are wanted, so the image queue leads. */
const folderOptionsOpen = ref(false);
/** The results area as a whole: open while there is something to read, and foldable like any panel. */
const resultsOpen = ref(true);

/** Where a run's results come from: the images chosen here, or a folder on the server. */
const mode = ref<'files' | 'folder'>(tracking.value ? 'folder' : 'files');
/**
 * The folders on the server a run interrogates. A folder appears as soon as it is chosen, with
 * ``images`` still null: the server is reading it, and the row says so until the list arrives.
 */
interface ChosenFolder {
  path: string;
  images: { name: string; path: string; caption: boolean }[] | null;
}
const folders = ref<ChosenFolder[]>([]);
/** The folder path being typed, before it is added to the list. */
const folderInput = ref('');
const folderOpen = ref(false);
/** Why a folder could not be read, and the folder a drop named, for the operator to complete. */
const folderError = ref('');
const folderDropped = ref('');
const sep = window.navigator.userAgent.includes('Windows') ? '\\' : '/';
/** What to do with a caption that already sits beside an image of a folder. */
const save = ref<'none' | 'skip' | 'overwrite' | 'fill_empty' | 'prepend' | 'append'>(tracking.value ? 'none' : 'overwrite');
/** Whether a chosen folder is walked all the way down, or only its own images are taken. */
const deepScan = ref(tracking.value);
const MODES = ['files', 'folder'] as const;
const modes = computed(() => [
  { value: 'files' as const, label: t('inspect.files') },
  { value: 'folder' as const, label: t('inspect.folder') },
]);
const saveOptions = computed(() =>
  (['none', 'skip', 'overwrite', 'fill_empty', 'prepend', 'append'] as const).map((v) => ({ value: v as string, label: t(`inspect.saveModes.${v}`) })),
);

function add(list: File[]) {
  images.value.push(...list.map((file) => ({ file, name: file.name, url: URL.createObjectURL(file) })));
}
/** The images found inside a dropped folder: each keeps the place it was found at, so the queue shows it. */
function addDropped(list: { file: File; path: string }[]) {
  images.value.push(...list.map(({ file, path }) => ({ file, name: file.name, path, url: URL.createObjectURL(file) })));
}
function remove(index: number) {
  const url = images.value[index].url;
  if (url) URL.revokeObjectURL(url);
  images.value.splice(index, 1);
}
function clear() {
  for (const image of images.value) image.url && URL.revokeObjectURL(image.url);
  images.value = [];
}

/** Every image of the chosen folders that has been read, each remembering the folder it came from. */
const folderImages = computed(() => folders.value.flatMap((entry) => (entry.images ?? []).map((row) => ({ ...row, folder: entry.path }))));
/** Whether any chosen folder is still being read. */
const scanning = computed(() => folders.value.some((entry) => entry.images === null));

/** Read one folder's images from the server, and put them on the folder it belongs to. */
async function scanFolder(target: string) {
  const found = await checked(await fetchApi(`storage/folder?path=${encodeURIComponent(target)}${deepScan.value ? '&deep=true' : ''}`)).then((r) => r.json());
  const images = found.images ?? [];
  folders.value = folders.value.map((entry) => (entry.path === target ? { ...entry, images } : entry));
  if (!images.length) folderError.value = t('inspect.noImagesInFolder', { path: target });
  return images.length;
}

/**
 * Choose folders to interrogate. Each appears in the list at once, marked as being read, and its
 * images are filled in when the server answers — so a folder picked here is seen immediately, even
 * when the tree under it takes a while to walk.
 */
async function loadFolders(paths: string[]) {
  const wanted = paths.map((path) => path.trim()).filter((path) => path && !folders.value.some((entry) => entry.path === path));
  if (!wanted.length) return;
  folderError.value = '';
  folderInput.value = '';
  folders.value = [...folders.value, ...wanted.map((path) => ({ path, images: null }))];
  const empty: string[] = [];
  await Promise.all(
    wanted.map(async (path) => {
      try {
        if (!(await scanFolder(path))) empty.push(path);
      } catch (e) {
        empty.push(path);
        folders.value = folders.value.map((entry) => entry.path === path ? { ...entry, images: [] } : entry);
        folderError.value = errorView(e, t, (_k, f) => f).message;
      }
    }),
  );
  if (empty.length) folderError.value = t('inspect.noImagesInFolders', { paths: empty.join(', ') });
}
/** One folder, as the path field and a drop name it. */
async function loadFolder(path: string) {
  await loadFolders([path]);
}
function removeFolder(path: string) {
  folders.value = folders.value.filter((entry) => entry.path !== path);
}
/** Read every chosen folder again, after the depth of the walk has changed. */
async function rescan() {
  folderError.value = '';
  const wanted = folders.value.map((entry) => entry.path);
  folders.value = wanted.map((path) => ({ path, images: null }));
  const empty: string[] = [];
  await Promise.all(
    wanted.map(async (path) => {
      try {
        if (!(await scanFolder(path))) empty.push(path);
      } catch {
        empty.push(path);
        folders.value = folders.value.map((entry) => entry.path === path ? { ...entry, images: [] } : entry);
      }
    }),
  );
  if (empty.length) folderError.value = t('inspect.noImagesInFolders', { paths: empty.join(', ') });
}
watch(deepScan, () => folders.value.length && rescan());

/**
 * A folder dropped on the server pane. The browser will not reveal where the folder is on disk, so
 * it cannot be named to the server; what it does give is the folder's own contents. Those are read
 * here and added to the queue as images of this computer, which is what a dropped folder can be.
 */
async function dropFolder(event: DragEvent) {
  if (tracking.value) return;
  if (!dropHasEntries(event.dataTransfer)) return;
  event.preventDefault();
  const found = await imagesInDrop(event.dataTransfer);
  if (!found.length) {
    folderError.value = t('inspect.dropNoImages');
    return;
  }
  folderError.value = '';
  folderDropped.value = found[0].path.split('/')[0];
  // They are files of this computer, not of the server: they belong in the queue, not in a path.
  mode.value = 'files';
  addDropped(found);
}

/**
 * The system's own folder chooser, where the browser has one: it hands back a handle, whose name is
 * all the page may know, so the folder is looked up under the path already chosen and otherwise
 * left for the operator to complete.
 */
async function pickFolder() {
  type DirectoryPicker = (options?: { mode?: 'read' | 'readwrite' }) => Promise<{ name: string }>;
  const picker = (window as unknown as { showDirectoryPicker?: DirectoryPicker }).showDirectoryPicker;
  if (!picker) {
    folderOpen.value = true;
    return;
  }
  try {
    const handle = await picker({ mode: 'readwrite' });
    folderDropped.value = handle.name;
    const base = folders.value.at(-1)?.path ?? folderInput.value;
    const guess = base ? `${base.replace(/[\\/]+$/, '')}${sep}${handle.name}` : handle.name;
    await loadFolder(guess);
  } catch {
    /* the operator closed the chooser */
  }
}

function sessionOf(run: string) {
  return sessions.value.find((s) => s.run === run);
}
/** A run's events are this page's own: subscribe once per run, and stop when the page goes. */
const listeners = new Map<string, () => void>();
function listen(run: string) {
  if (listeners.has(run)) return;
  listeners.set(run, onRunEvents(run, (event) => apply(run, event)));
}

/** The run's state as REST has it, for what the events missed before the page subscribed. */
async function refresh(run: string) {
  try {
    const snapshot = await fetchRun(run);
    const session = sessionOf(run);
    if (!session) return;
    session.state = snapshot.status;
    for (const item of snapshot.items) apply(run, { ...item, seq: 0 } as unknown as RunEvent);
  } catch {
    /* a run whose results were not written yet: its events still arrive */
  }
}
function apply(run: string, e: RunEvent) {
  const event = e as Record<string, unknown>;
  const type = event.type as string;
  const session = sessionOf(run);
  if (!session) return;
  if (type === 'run.warning') warnings.value.push((event.message as string) || t('inspect.warnings'));
  if ('item_id' in event) {
    const id = event.item_id as number;
    const old = session.items[id];
    session.items[id] =
      type === 'text.delta'
        ? { ...old, item_id: id, name: old?.name ?? '', type, text: (old?.text || '') + (event.delta as string) }
        : type === 'item.reset'
          ? { item_id: id, name: event.name as string, type, text: '' }
          : (event as unknown as Row);
    // A retained input becomes a reference to the run, so the image is run again or added to a dataset without the upload.
    if (retain.value && type === 'item.result' && session.images[id]) session.images[id].source = { run, item: id };
    // A result the page has not shown before is unfolded; one the operator folded stays folded.
    if (!(id in session.open)) session.open[id] = true;
  }
  if ('status' in event && event.status) session.state = event.status as string;
  if (type === 'run.error') error.value = new Error((event.message as string) || t('inspect.failed'));
}

/**
 * Submit what the page holds. It returns at once: the run is a task, its events arrive through the
 * socket into the session it started, and the footer shows it running.
 */
async function start() {
  warnings.value = [];
  error.value = null;
  const folderRun = mode.value === 'folder';
  if (!folderRun && !images.value.length) return;
  if (folderRun && !folderImages.value.length) return;
  // A folder still being read has nothing to run yet.
  if (folderRun && scanning.value) return;
  const body = {
    images: folderRun ? [] : images.value.flatMap((x) => (x.file ? [x.file] : [])),
    // Each folder is a source of its own: the run takes them in turn and writes each caption beside its own image.
    sources: folderRun ? folders.value.map((entry) => JSON.stringify({ folder: entry.path })) : images.value.flatMap((x) => (x.source ? [JSON.stringify(x.source)] : [])),
    retain: retain.value,
    save: folderRun ? save.value : undefined,
    // The run walks the folders as deeply as the listing that offered them did.
    deep: folderRun ? deepScan.value : undefined,
    options: options.value,
  };
  // The queue holds the images: a submission leaves what is on the page where it is, so the same
  // set can be run again or added to, and its thumbnails stay to compare against the results.
  try {
    const run = await submitJob(body);
    const session: Session = {
      id: run,
      run,
      images: folderRun ? folderImages.value.map((row) => ({ name: row.name, source: { folder: row.folder } })) : images.value.map((image) => ({ ...image })),
      folder: folderRun ? folders.value.map((entry) => entry.path).join(', ') : '',
      items: {},
      state: 'queued',
      open: {},
    };
    sessions.value.unshift(session);
    listen(session.run);
    // A run that finished before the subscription would send nothing: read what it already holds.
    await refresh(run);
    snackbar.show(t('jobs.queued', { title: t('nav.inspect') }));
  } catch (e) {
    error.value = e;
  }
}

async function preview() {
  try {
    const plan = await planMutation.mutateAsync(options.value);
    snackbar.show(`${plan.model} · ${plan.revision} · ${tOr(`values.${plan.target}`, plan.target)} · ${plan.device}`);
  } catch (e) {
    error.value = e;
  }
}
function exportJson(session: Session) {
  saveBlob(new Blob([JSON.stringify(Object.values(session.items), null, 2)], { type: 'application/json' }), 'omokage-results.json');
}
function paste(event: ClipboardEvent) {
  if (tracking.value) return;
  const files = Array.from(event.clipboardData?.files ?? []).filter((file) => file.type.startsWith('image/'));
  if (files.length) {
    event.preventDefault();
    add(files);
  }
}

/**
 * The tasks this page started, as the footer shows them. The footer keeps only the ones still
 * going, so an ended run leaves it by itself; its results stay on the page above.
 */
const pageJobs = computed<Job[]>(() =>
  sessions.value
    .map((s) => {
      const live = jobs.byId[s.run];
      // The run's own events are this page's first-hand account of it: its `run.finished` is the
      // end, whether or not the queue's listing has caught up with the task.
      const state = shownState(s.state as Job['state'], live?.status);
      const total = s.images.length;
      const finished = Object.values(s.items).filter((r) => r.type === 'item.result' || r.type === 'item.error').length;
      // The queue counts the items that came back too; whichever saw more is the truth.
      const done = Math.max(finished, Math.round((live?.progress ?? 0) * total));
      return {
        id: s.run,
        kind: 'inspect',
        title: profile.value?.title ?? options.value.model,
        state,
        waiting_for: live?.waiting_for ?? null,
        progress: total ? done / total : null,
        step: total ? `${done}/${total}` : null,
        message: live?.label ?? null,
        error: null,
        request: {},
        result: null,
        origin: 'inspect',
        created_at: null,
        started_at: null,
        finished_at: null,
        can_retry: false,
        can_run_anyway: false,
        transfer: live?.transfer ?? null,
      } satisfies Job;
    }),
);

/** Copy what the model said about one image: the text, tags included when they are the result. */
async function copyResult(row: Row) {
  const text = row.text ?? row.tags?.map((tag) => tag.text).join(', ') ?? row.message ?? '';
  if (await copyText(text)) snackbar.show(t('inspect.copied'));
}
const setSave = (value: string | null) => (save.value = (value ?? 'none') as typeof save.value);
const resultsOf = (session: Session) => Object.values(session.items).sort((a, b) => a.item_id - b.item_id);
const doneOf = (session: Session) => resultsOf(session).some((r) => r.type === 'item.result');
const timings = (r: Row) => (r.timings ? t('inspect.runTimes', { load: r.timings.load.toFixed(3), first: r.timings.first_output.toFixed(3), total: r.timings.total.toFixed(3) }) : '');
const stateText = (state: string) => tOr(`jobs.states.${state}`, state);

/**
 * The image a result is about, as a thumbnail can show it. A run's images are what was submitted:
 * a file chosen here has its object URL, a folder's images are read from the server by path, and
 * what a retained run kept is read back by run and item. An item with no image of its own (one
 * that failed before it was read) has none.
 */
function thumbnailOf(session: Session, item: number): string {
  const image = session.images[item];
  if (image?.url) return image.url;
  if (image?.source && 'folder' in image.source) {
    // By the folder it came from as well as its name: two folders may hold the same file name.
    const folder = image.source.folder;
    const row = folderImages.value.find((candidate) => candidate.folder === folder && candidate.name === image.name);
    return row ? urls.folderImage(row.path) : '';
  }
  if (image?.source && 'run' in image.source) return urls.retainedInput(image.source.run, image.source.item);
  return '';
}

/** The images the viewer can show: uploaded files, a folder's images, or the input a run kept. */
const viewable = computed(() =>
  mode.value === 'folder'
    ? folderImages.value.map((image, position) => ({ name: image.name, url: urls.folderImage(image.path), position }))
    : images.value.flatMap((image, position) => {
    const url = image.url ?? (image.source && 'run' in image.source ? urls.retainedInput(image.source.run, image.source.item) : '');
    return url ? [{ name: image.path ?? image.name, url, position }] : [];
  }),
);
const viewerItems = computed<ViewerItem[]>(() => viewable.value.map(({ name, url }) => ({ name, url })));
const viewerIndex = ref<number | null>(null);
function openFolderImage(path: string) {
  const index = folderImages.value.findIndex((image) => image.path === path);
  if (index >= 0) viewerIndex.value = index;
}

watch(scope, (value, previous) => {
  if (value === previous) return;
  viewerIndex.value = null;
  folders.value = [];
  sessions.value = [];
  clear();
  folderError.value = '';
  mode.value = value === undefined ? 'files' : 'folder';
  deepScan.value = value !== undefined;
  save.value = value === undefined ? 'overwrite' : 'none';
});

watch([scope, () => tracked.data.value], ([value, groups]) => {
  if (value === undefined || !groups) return;
  const paths = trackedPaths(groups, value);
  if (folders.value.some((entry) => !paths.includes(entry.path))) viewerIndex.value = null;
  folders.value = folders.value.filter((entry) => paths.includes(entry.path));
  void loadFolders(paths);
}, { immediate: true });

function previewAt(position: number) {
  const i = viewable.value.findIndex((item) => item.position === position);
  if (i >= 0) viewerIndex.value = i;
}

onMounted(async () => {
  window.addEventListener('paste', paste);
  if (tracking.value) return;
  const query = route.query as Record<string, string>;
  try {
    if (query.sample) {
      const blob = await (await checked(await fetchApi(`samples/${encodeURIComponent(query.sample)}/image`))).blob();
      images.value.push({ name: query.name || query.sample, source: { sample: query.sample }, url: URL.createObjectURL(blob) });
      return;
    }
    if (query.edit) {
      const saved = await fetchOutputRequest(query.edit, Number(query.item));
      form.value?.fill(saved.options);
      if (saved.has_input) images.value.push({ name: saved.name, source: { run: query.edit, item: Number(query.item) } });
      else warnings.value = [t('inspect.pickAgain')];
      return;
    }
    if (query.run) {
      const snapshot = await fetchRun(query.run);
      const session: Session = {
        id: query.run,
        run: query.run,
        images: Array.from({ length: snapshot.total }, (_, i) => ({ name: `#${i + 1}` })),
        folder: '',
        items: {},
        state: snapshot.status,
        open: {},
      };
      sessions.value.unshift(session);
      // A run restored from the address has already finished: its events are in its items.
      for (const item of snapshot.items) apply(query.run, { ...item, seq: 0 } as unknown as RunEvent);
    }
  } catch (e) {
    error.value = e;
  }
});
onBeforeUnmount(() => {
  window.removeEventListener('paste', paste);
  for (const off of listeners.values()) off();
  listeners.clear();
  clear();
});
watch(
  () => options.value.model,
  () => (sessions.value = []),
);
</script>

<template>
  <div class="inspect sections">
    <Surface :level="0" shape="large" class="section">
      <Tabs v-if="!tracking" v-model="mode" :tabs="modes" />
      <div v-else class="bar">
        <h2 class="type-title-medium grow">{{ trackedNames.join(' · ') || t('inspect.trackedFolders') }}</h2>
        <AppButton variant="text" :disabled="scanning" @click="rescan">{{ t('common.refresh') }}</AppButton>
      </div>
      <ErrorNotice v-if="tracking && tracked.error.value" :error="tracked.error.value" />
      <p v-if="tracking && tracked.isSuccess.value && !folders.length" class="type-body-small muted">{{ t('inspect.noTrackedFolders') }}</p>
      <AxisPanes :value="mode" :order="MODES">
      <div v-if="mode === 'files'" key="files" class="pane">
        <DropZone :label="t('inspect.drop')" :hint="t('inspect.dropHint')" accept="image/*" images @files="add" @dropped="addDropped" />
        <div v-if="images.length" class="queue">
          <div class="bar">
            <span class="type-title-small">{{ t('inspect.queue') }} · {{ images.length }}</span>
            <IconButton :icon="icons.Trash2" :label="t('inspect.clear')" @click="clear" />
          </div>
          <ul class="gallery">
            <li v-for="(image, i) in images" :key="image.url || i" class="shot">
              <button v-if="image.url" type="button" class="thumb" :aria-label="t('inspect.preview', { name: image.name })" @click="previewAt(i)">
                <MediaImage :src="image.url" :alt="image.name" />
              </button>
              <div v-else class="placeholder type-body-small muted">{{ image.name }}</div>
              <IconButton class="remove" :icon="icons.X" :label="t('inspect.removeImage', { name: image.name })" @click="remove(i)" />
              <span class="type-label-medium name" :title="image.path ?? image.name">{{ image.path ?? image.name }}</span>
            </li>
          </ul>
        </div>
      </div>
      <div v-else key="folder" class="pane" @dragenter.prevent @dragover.prevent @drop.prevent="dropFolder">
        <div v-if="!tracking" class="bar">
          <TextField v-model="folderInput" :label="t('inspect.folderPath')" :placeholder="t('inspect.folderPathHint')" class="grow" @enter="folderInput && loadFolder(folderInput)" />
          <div class="actions">
            <AppButton variant="text" :icon="icons.Plus" :disabled="!folderInput" @click="loadFolder(folderInput)">{{ t('inspect.addFolder') }}</AppButton>
            <AppButton variant="tonal" :icon="icons.FolderOpen" @click="pickFolder">{{ t('inspect.pickFolder') }}</AppButton>
            <AppButton variant="text" :icon="icons.Folder" @click="folderOpen = true">{{ t('inspect.browseServer') }}</AppButton>
          </div>
        </div>
        <!-- How the walk goes, folded away until it is wanted. -->
        <ExpansionPanel v-model:open="folderOptionsOpen" :label="t('inspect.folderOptions')" :supporting-text="deepScan ? t('inspect.deepScan') : ''" :icon="icons.SlidersHorizontal">
          <div class="notice">
            <Switch v-model="deepScan" :label="t('inspect.deepScan')" inline />
            <span class="type-body-small muted">{{ t('inspect.deepScanHint') }}</span>
          </div>
          <p v-if="!tracking" class="type-body-small muted">{{ t('inspect.folderDropHint') }}</p>
          <p v-if="folderDropped" class="type-body-small muted">{{ t('inspect.folderDropped', { name: folderDropped }) }}</p>
        </ExpansionPanel>
        <!-- What went wrong, in one place, whether or not the options are open. -->
        <p v-if="folderError" class="type-body-small warn notice-box" role="alert">{{ folderError }}</p>
        <!-- The folders the run interrogates: each is here at once, and filled in when it is read. -->
        <TransitionGroup v-if="folders.length" :name="TRANSITIONS.list" tag="ul" class="chosen" v-bind="keepLeavingInPlace">
          <li v-for="entry in folders" :key="entry.path" class="folder">
            <AppIcon :icon="icons.Folder" :size="20" />
            <span class="type-body-medium name" :title="entry.path">{{ entry.path }}</span>
            <Skeleton v-if="!entry.images" width="72px" height="16px" shape="full" />
            <span v-else class="type-body-small muted">{{ t('inspect.folderFound', { n: entry.images.length }) }}</span>
            <IconButton v-if="!tracking" :icon="icons.X" :label="t('inspect.removeFolder', { path: entry.path })" @click="removeFolder(entry.path)" />
          </li>
        </TransitionGroup>
        <p v-if="folderImages.length" class="type-body-small muted">{{ t('inspect.foldersFound', { n: folderImages.length, folders: folders.length }) }}</p>
        <TransitionGroup v-if="folderImages.length" :name="TRANSITIONS.list" tag="ul" class="gallery" v-bind="keepLeavingInPlace">
          <li v-for="row in folderImages.slice(0, 60)" :key="row.path" class="shot">
            <button type="button" class="thumb" :aria-label="t('inspect.preview', { name: row.name })" @click="openFolderImage(row.path)">
              <MediaImage :src="urls.folderImage(row.path)" :alt="row.name" loading="lazy" />
            </button>
            <span class="type-label-medium name">{{ row.name }}</span>
            <Badge v-if="row.caption" :value="t('inspect.hasCaption')" tone="neutral" />
          </li>
        </TransitionGroup>
      </div>
      </AxisPanes>
    </Surface>

    <!-- The results area is always here: where a run's results are read, empty until one has finished. -->
    <Surface :level="0" shape="large" class="section results">
      <ExpansionPanel v-model:open="resultsOpen" :label="t('inspect.results')" :supporting-text="sessions.length ? t('inspect.runs', { n: sessions.length }) : ''" :icon="icons.Aperture">
        <EmptyState v-if="!sessions.length" :icon="icons.Aperture" :title="t('inspect.empty')" />
        <div v-for="session in sessions" :key="session.run" class="run">
          <div class="bar">
            <h3 class="type-title-small">{{ session.folder || t('inspect.results') }}</h3>
            <Badge :value="stateText(session.state)" :tone="session.state === 'completed' ? 'primary' : session.state === 'failed' || session.state === 'interrupted' ? 'error' : 'neutral'" />
            <span v-if="session.images.length" class="type-body-small muted">{{ t('history.selected', { n: session.images.length }) }}</span>
            <AppButton v-if="doneOf(session)" variant="text" :icon="icons.Download" @click="exportJson(session)">{{ t('inspect.export') }}</AppButton>
          </div>
          <p v-for="(warning, i) in warnings" :key="i" class="type-body-small warn">{{ warning }}</p>
          <EmptyState v-if="!resultsOf(session).length" :icon="icons.Aperture" :title="t('inspect.empty')" />
          <!-- Each result folds on its own; the area around them stays as it is. -->
          <ExpansionPanel v-for="r in resultsOf(session)" :key="r.item_id" v-model:open="session.open[r.item_id]" class="result" :label="r.name" :supporting-text="[r.backend, r.compute_device].filter(Boolean).join(' · ')">
            <template #leading>
              <MediaImage v-if="thumbnailOf(session, r.item_id)" class="shot-thumb" :src="thumbnailOf(session, r.item_id)" :alt="r.name" loading="lazy" />
              <AppIcon v-else :icon="r.type === 'item.error' ? icons.AlertTriangle : icons.Image" :size="20" />
            </template>
            <template #trailing>
              <IconButton :icon="icons.Copy" :label="t('inspect.copy')" @click.stop="copyResult(r)" />
            </template>
            <p v-if="r.message || r.text" class="type-body-medium text">{{ r.message || r.text }}</p>
            <ExpansionPanel v-if="r.tags?.length" :label="t('inspect.tags')" :supporting-text="`${r.tags.length}`">
              <TagList :tags="r.tags" :text="r.text" />
            </ExpansionPanel>
            <span v-if="r.sidecar" class="type-body-small muted">{{ t('inspect.savedTo', { path: r.sidecar, status: r.write_status ?? '' }) }}</span>
            <span v-if="timings(r)" class="type-body-small muted">{{ timings(r) }}</span>
          </ExpansionPanel>
        </div>
      </ExpansionPanel>
    </Surface>

    <Surface :level="0" shape="large" class="section settings">
      <ExpansionPanel v-model:open="settingsOpen" :label="t('inspect.settings')" :supporting-text="profile?.title" :icon="icons.SlidersHorizontal" />
      <InspectOptions v-if="settingsOpen" ref="form" v-model="options" :model="profile" />
      <div v-if="mode === 'folder'" class="row">
        <SelectField :model-value="save" :label="t('inspect.saveCaptions')" :options="saveOptions" @update:model-value="setSave" />
      </div>
      <div v-if="settingsOpen" class="row">
        <AppButton variant="text" :icon="icons.Eye" @click="preview">{{ t('inspect.previewPlan') }}</AppButton>
      </div>
    </Surface>

    <PageFooter>
      <ErrorNotice v-if="error" :error="error" dismissible @dismiss="error = null" />
      <JobsTray :jobs="pageJobs" />
      <div class="footer">
        <Switch v-model="retain" :label="t('inspect.retain')" inline class="retain" />
        <div class="actions">
          <AppButton :icon="icons.Play" :disabled="mode === 'files' ? !images.length || !options.model : !folderImages.length || scanning || !options.model" @click="start">{{ t('inspect.start') }}</AppButton>
        </div>
      </div>
    </PageFooter>

    <ImageViewer v-model:index="viewerIndex" :items="viewerItems" />
    <FolderBrowser v-if="!tracking" v-model:open="folderOpen" @select="loadFolders" />
  </div>
</template>

<style scoped>
.sections { display: flex; flex-direction: column; gap: var(--app-space-4); padding: var(--app-space-4) var(--app-space-6) 0; min-width: 0; min-height: 100%; }
.section { display: flex; flex-direction: column; gap: var(--app-space-3); padding: var(--app-space-4) var(--app-space-6) var(--app-space-5); min-width: 0; }
.bar { display: flex; align-items: center; gap: var(--app-space-2) var(--app-space-3); flex-wrap: wrap; min-width: 0; }
.bar h2 { margin: 0; flex: 1; min-width: 0; }
.bar h3 { margin: 0; flex: 1; min-width: 0; }
/* One run's results inside the results area: its own heading, then what came back for it. */
.run { display: flex; flex-direction: column; gap: var(--app-space-2); min-width: 0; }
.queue { display: flex; flex-direction: column; gap: var(--app-space-2); }
/* A setting beside the note that explains it. */
.notice { display: flex; align-items: center; flex-wrap: wrap; gap: var(--app-space-2); }
/* Something the operator has to know: its own surface, not a line of text adrift in the form. */
.notice-box { margin: 0; padding: var(--app-space-2) var(--app-space-3); border-radius: var(--md-sys-shape-corner-medium); background: var(--md-sys-color-error-container); color: var(--md-sys-color-on-error-container); }
/* The folders a folder run will interrogate. */
.chosen { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: var(--app-space-1); }
.folder { display: flex; align-items: center; gap: var(--app-space-2); min-width: 0; padding: var(--app-space-1) var(--app-space-2); border-radius: var(--md-sys-shape-corner-medium); background: var(--md-sys-color-surface-container); }
.folder .name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pane { display: flex; flex-direction: column; gap: var(--app-space-3); min-width: 0; }
.grow { flex: 1 1 280px; min-width: 0; }
.actions { display: flex; flex-wrap: wrap; gap: var(--app-space-2); }
.gallery { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); gap: var(--app-space-3); }
.shot { position: relative; display: flex; flex-direction: column; gap: var(--app-space-1); min-width: 0; padding: var(--app-space-2); border-radius: var(--md-sys-shape-corner-medium); background: var(--md-sys-color-surface-container); }
.thumb { display: block; padding: 0; border: 0; background: none; cursor: zoom-in; border-radius: var(--md-sys-shape-corner-small); overflow: hidden; }
/* The image a result is about, beside its title. */
.shot-thumb { flex: none; width: 32px; height: 32px; object-fit: cover; border-radius: var(--md-sys-shape-corner-small); background: var(--md-sys-color-surface-container-high); }
.shot img, .placeholder { width: 100%; aspect-ratio: 1; object-fit: cover; border-radius: var(--md-sys-shape-corner-small); background: var(--md-sys-color-surface-container-high); display: flex; align-items: center; justify-content: center; padding: var(--app-space-1); text-align: center; overflow-wrap: anywhere; }
.remove { position: absolute; top: var(--app-space-1); right: var(--app-space-1); }
.name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.path { overflow-wrap: anywhere; }
.text { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.warn { margin: 0; color: var(--md-sys-color-tertiary); }
.muted { margin: 0; color: var(--md-sys-color-on-surface-variant); }
.row { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: var(--app-space-2); }
.row > * { flex: 0 1 260px; }
.footer { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2) var(--app-space-3); }
.retain { flex: 0 1 auto; min-width: 0; margin-left: calc(-1 * var(--app-space-2)); }
.actions { display: flex; flex-wrap: wrap; gap: var(--app-space-2); margin-left: auto; }
@container app-content (max-width: 599px) {
  .sections { padding: var(--app-space-3) var(--app-space-3) 0; }
  .section { padding: var(--app-space-3); }
}
</style>
