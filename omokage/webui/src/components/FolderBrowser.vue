<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useQuery } from '@tanstack/vue-query';
import { api, unwrap } from '@/api/client';
import ErrorNotice from '@/components/ErrorNotice.vue';
import { covers, dragSelect, type Box } from '@/components/folderChoice';
import { canGoUp, upFrom } from '@/components/folderPath';
import { useI18n } from '@/i18n';
import { AppButton, AppDialog, AppIcon, AxisPanes, IconButton, Skeleton, Surface, TextField, TRANSITIONS, icons } from '@/ui';

/**
 * A folder on the server, chosen the way a file manager does it: one click on a row chooses it, two
 * open it, and dragging across the list chooses everything it passes over. Several can be chosen,
 * because a run interrogates each of them in turn and writes each caption back beside its image.
 */
interface Entry {
  name: string;
  path: string;
  directory: boolean;
}
interface Listing {
  path: string;
  parent: string;
  entries: Entry[];
}
// ``title`` names the dialog, ``single`` takes one folder instead of several, and ``hint`` replaces
// the line under the list: a caller importing weights asks for one folder and says what it is for.
const props = withDefaults(defineProps<{ title?: string; single?: boolean; hint?: string }>(), { title: '', single: false, hint: '' });
const open = defineModel<boolean>('open', { default: false });
const emit = defineEmits<{ select: [string[]] }>();
const { t } = useI18n();
const path = ref('');
const chosen = ref<string[]>([]);
/** The path typed into the field, which leads straight to a folder without walking to it. */
const typed = ref('');
const listing = useQuery({
  queryKey: computed(() => ['storage', 'browse', path.value]),
  queryFn: () => unwrap<Listing>(api.GET('/api/v1/storage/browse', { params: { query: { path: path.value, files: false } } })),
});
// Opened again, it starts where it was left rather than at the drives, so a folder further down
// is one step away; what was chosen stays chosen until the run takes it.
watch(open, (value) => !value && (path.value = ''));
const entries = computed(() => listing.data.value?.entries ?? []);
const canGo = computed(() => canGoUp(listing.data.value));
/** The folder being looked at, which can be chosen as it is; nothing at the list of drives. */
const here = computed(() => listing.data.value?.path ?? '');

/**
 * The way the last move went, for the pane that slides in: entering a folder is forward, going back
 * up is back. Both are synchronous, set before the listing changes, so the panes read them at once.
 */
const axis = ref<1 | -1>(1);
/** Which pane is showing: the listing of the drives reads the same way as any other folder. */
const paneKey = computed(() => path.value || 'roots');
function up() {
  axis.value = -1;
  path.value = upFrom(listing.data.value);
}
/** Go to the folder that was typed. It is the server that says whether there is one. */
function go() {
  const target = typed.value.trim();
  if (!target) return;
  axis.value = 1;
  path.value = target;
  typed.value = '';
}
/** Into a folder, which slides in from the side it lies on. */
function enter(entry: Entry) {
  axis.value = 1;
  path.value = entry.path;
}

function toggle(entry: Entry) {
  // One folder only: choosing another replaces the one before it.
  if (props.single) {
    chosen.value = [entry.path];
    return;
  }
  chosen.value = chosen.value.includes(entry.path) ? chosen.value.filter((p) => p !== entry.path) : [...chosen.value, entry.path];
}

// Dragging across the list chooses what it passes over: from an unchosen row it adds, from a chosen
// one it takes away. The box is drawn from where the drag began to where the pointer is.
const list = ref<HTMLElement | null>(null);
const box = ref<Box | null>(null);
let adding = true;
/** Where the press began, so a click is told from a drag: a press that barely moves is a click. */
let origin: { x: number; y: number } | null = null;
const DRAG_THRESHOLD = 4;
/** Set when a drag has begun, so the row under the pointer is not also opened by the release. */
const dragged = ref(false);
function startDrag(event: PointerEvent) {
  if (event.button !== 0) return;
  const rect = list.value?.getBoundingClientRect();
  if (!rect) return;
  const row = (event.target as HTMLElement).closest<HTMLElement>('[data-path]');
  adding = !row || !chosen.value.includes(row.dataset.path ?? '');
  origin = { x: event.clientX, y: event.clientY };
  dragged.value = false;
  // No box and no capture yet: the press may turn out to be a click on whatever is under it.
  box.value = null;
}
function moveDrag(event: PointerEvent) {
  if (!origin || !list.value) return;
  if (!box.value) {
    if (Math.hypot(event.clientX - origin.x, event.clientY - origin.y) < DRAG_THRESHOLD) return;
    const start = list.value.getBoundingClientRect();
    box.value = { x0: origin.x - start.left, y0: origin.y - start.top, x1: event.clientX - start.left, y1: event.clientY - start.top };
    dragged.value = true;
  }
  const rect = list.value.getBoundingClientRect();
  box.value = { ...box.value, x1: event.clientX - rect.left, y1: event.clientY - rect.top };
  // The rows are measured in the same coordinates as the box: both from the list's own corner.
  const hit = [...list.value.querySelectorAll<HTMLElement>('[data-path]')]
    .filter((el) => {
      const r = el.getBoundingClientRect();
      return covers(box.value!, { left: r.left - rect.left, right: r.right - rect.left, top: r.top - rect.top, bottom: r.bottom - rect.top });
    })
    .map((el) => el.dataset.path ?? '')
    .filter(Boolean);
  if (hit.length) chosen.value = dragSelect(chosen.value, hit, adding);
}
function endDrag() {
  box.value = null;
  origin = null;
  // The click that follows this release belongs to the drag, not to the row; the next one is a press.
  setTimeout(() => (dragged.value = false), 0);
}
/** One click chooses a row and nothing else; a drag across the list has already done the choosing. */
function clickRow(entry: Entry) {
  if (!dragged.value) toggle(entry);
}
/** Two clicks open the folder: the row is where it leads, not just what it chooses. */
function openRow(entry: Entry) {
  if (dragged.value) return;
  enter(entry);
}
/** The box's place in the list, for the outline that shows what is being chosen. */
const boxStyle = computed(() => {
  if (!box.value) return {};
  const left = Math.min(box.value.x0, box.value.x1);
  const top = Math.min(box.value.y0, box.value.y1);
  return { left: `${left}px`, top: `${top}px`, width: `${Math.abs(box.value.x1 - box.value.x0)}px`, height: `${Math.abs(box.value.y1 - box.value.y0)}px` };
});
</script>

<template>
  <AppDialog v-model:open="open" :title="title || t('inspect.chooseFolder')" width="medium" :close-label="t('common.close')">
    <div class="body">
      <div class="bar">
        <IconButton :icon="icons.FolderUp" :label="t('server.up')" :disabled="!canGo" @click="up" />
        <TextField v-model="typed" :label="t('inspect.folderPath')" class="grow" @enter="go" />
        <AppButton v-if="chosen.length" variant="text" :icon="icons.X" @click="chosen = []">{{ t('server.clearChoice') }}</AppButton>
      </div>
      <span class="type-body-small muted path" :title="listing.data.value?.path">{{ listing.data.value?.path || t('server.roots') }}</span>
      <ErrorNotice v-if="listing.error.value" :error="listing.error.value" />
      <!-- One pane per folder: entering slides it in, going back slides the old one out the way it came. -->
      <AxisPanes :value="paneKey" :order="[paneKey]" :direction="axis" class="panes">
        <!-- Until the server has listed the folder there is nothing to show, so its shape is shown instead. -->
        <Surface v-if="listing.isPending.value" key="loading" :level="0" shape="large" class="list loading" role="status" aria-busy="true" :aria-label="t('common.loading')">
          <Skeleton v-for="row in 6" :key="row" height="40px" shape="small" />
        </Surface>
        <Surface v-else-if="!entries.length" key="empty" :level="0" shape="large" class="list">
          <p class="type-body-small muted empty">{{ here ? t('server.noSubfolders') : t('server.empty') }}</p>
        </Surface>
        <Surface v-else :key="listing.data.value?.path ?? 'loading'" :level="0" shape="large" class="list">
          <!-- The element the drag is measured against is this plain one, not the component around it. -->
          <div ref="list" class="rows" @pointerdown="startDrag" @pointermove="moveDrag" @pointerup="endDrag" @pointercancel="endDrag">
            <!-- As a file manager lists them: one click chooses, two open, and a drag chooses a run. -->
            <div
              v-for="entry in entries"
              :key="entry.path"
              class="row state-layer"
              :class="{ chosen: chosen.includes(entry.path) }"
              :data-path="entry.path"
              role="option"
              tabindex="0"
              :aria-selected="chosen.includes(entry.path)"
              :aria-label="t('server.choose', { name: entry.name })"
              @click="clickRow(entry)"
              @dblclick="openRow(entry)"
              @keydown.enter.prevent="openRow(entry)"
              @keydown.space.prevent="clickRow(entry)"
            >
              <AppIcon :icon="icons.Folder" :size="20" />
              <span class="type-body-large name">{{ entry.name }}</span>
            </div>
            <div v-if="box" class="marquee" :style="boxStyle" />
          </div>
        </Surface>
      </AxisPanes>
      <!-- What is carried out of the dialog, whichever folder the list is showing now. -->
      <div v-if="chosen.length" class="picked">
        <span class="type-label-medium muted">{{ t('server.chosen', { n: chosen.length }) }}</span>
        <TransitionGroup :name="TRANSITIONS.list" tag="ul" class="chips">
          <li v-for="path in chosen" :key="path" class="chip">
            <span class="type-body-small name" :title="path">{{ path.split(/[\\/]/).filter(Boolean).pop() ?? path }}</span>
            <IconButton :icon="icons.X" :label="t('server.removeChosen', { name: path })" @click="toggle({ name: path, path, directory: true })" />
          </li>
        </TransitionGroup>
      </div>
      <p class="type-body-small muted">{{ hint || t('server.chooseHint') }}</p>
    </div>
    <template #actions>
      <AppButton variant="text" @click="open = false">{{ t('common.cancel') }}</AppButton>
      <!-- The folder being looked at can be taken on its own: a folder of images has no sub-folders to tick. -->
      <AppButton variant="text" :disabled="!here" :icon="icons.Check" @click="emit('select', [here]); open = false">{{ t('server.selectFolder') }}</AppButton>
      <AppButton variant="tonal" :disabled="!chosen.length" :icon="icons.Check" @click="emit('select', chosen); open = false">{{ chosen.length === 1 ? t('server.selectOneFolder') : t('server.selectFolders', { n: chosen.length }) }}</AppButton>
    </template>
  </AppDialog>
</template>

<style scoped>
.body { display: flex; flex-direction: column; gap: var(--app-space-3); min-width: 0; }
.bar { display: flex; align-items: center; gap: var(--app-space-2); min-width: 0; }
/* A long path is cut at its start, so the folder itself stays in view; the whole path is the title. */
.grow { flex: 1 1 240px; min-width: 0; }
.path { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; direction: rtl; text-align: left; }
.list { padding: var(--app-space-1); max-height: 50vh; overflow-y: auto; }
.loading { display: flex; flex-direction: column; gap: var(--app-space-1); }
.panes { min-width: 0; }
.empty { margin: var(--app-space-3); }
/* The folders carried out of the dialog, whichever one the list is showing. */
.picked { display: flex; flex-direction: column; gap: var(--app-space-1); min-width: 0; }
.chips { position: relative; list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: var(--app-space-1); min-width: 0; }
.chip { display: flex; align-items: center; gap: var(--app-space-1); min-width: 0; max-width: 100%; padding-inline-start: var(--app-space-2); border-radius: var(--md-sys-shape-corner-full); background: var(--md-sys-color-secondary-container); }
.chip .name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.muted { color: var(--md-sys-color-on-surface-variant); }
.rows { position: relative; display: flex; flex-direction: column; user-select: none; }
.row { display: flex; align-items: center; gap: var(--app-space-2); min-width: 0; padding: var(--app-space-2) var(--app-space-3); border-radius: var(--md-sys-shape-corner-small); color: var(--md-sys-color-on-surface); cursor: pointer; }
.row:focus-visible { outline: 2px solid var(--md-sys-color-primary); outline-offset: -2px; }
.name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.row.chosen { background: var(--md-sys-color-secondary-container); }
/* The outline drawn while dragging across the list. */
.marquee { position: absolute; border: 1px solid var(--md-sys-color-primary); background: color-mix(in srgb, var(--md-sys-color-primary) 12%, transparent); border-radius: var(--md-sys-shape-corner-extra-small); pointer-events: none; }
</style>
