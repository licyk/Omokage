<script setup lang="ts">
import MediaImage from '@/components/MediaImage.vue';
import { computed, nextTick, onBeforeUnmount, reactive, ref, watch } from 'vue';
import { useI18n } from '@/i18n';
import { AppIcon, IconButton, prefersReducedMotion, useLayer, icons } from '@/ui';

/**
 * A full-screen look at the images the page holds: ← → walk them, the wheel, a pinch or a
 * double-click zoom, dragging pans, Escape closes. The filmstrip along the bottom is the whole
 * list, so what is on screen is always one click from any other.
 *
 * ``items`` are what the page has — a local file's object URL, a sample's image, a retained input —
 * and ``index`` is the one open (``null`` when the viewer is closed).
 */
export interface ViewerItem {
  name: string;
  url: string;
}
const props = defineProps<{ items: ViewerItem[]; index: number | null }>();
const emit = defineEmits<{ 'update:index': [number | null] }>();
const { t } = useI18n();
const open = computed(() => props.index !== null && !!props.items[props.index]);
const current = computed(() => (props.index === null ? undefined : props.items[props.index]));

const shell = ref<HTMLElement | null>(null);
const stage = ref<HTMLElement | null>(null);
const natural = reactive({ w: 0, h: 0 });
const stageSize = reactive({ w: 0, h: 0 });
const view = reactive({ fit: true, scale: 1, x: 0, y: 0 });
const loaded = ref(false);

const fitScale = computed(() => (natural.w && stageSize.w ? Math.min(stageSize.w / natural.w, stageSize.h / natural.h, 1) : 1));
const scale = computed(() => (view.fit ? fitScale.value : view.scale));
const imageStyle = computed(() => {
  const s = scale.value;
  return {
    width: `${natural.w}px`,
    height: `${natural.h}px`,
    transform: `translate(${stageSize.w / 2 + view.x - (natural.w * s) / 2}px, ${stageSize.h / 2 + view.y - (natural.h * s) / 2}px) scale(${s})`,
  };
});
const zoomLabel = computed(() => `${Math.round(scale.value * 100)}%`);

function measure() {
  if (!stage.value) return;
  stageSize.w = stage.value.clientWidth;
  stageSize.h = stage.value.clientHeight;
}
let resize: ResizeObserver | null = null;
watch(stage, (el) => {
  resize?.disconnect();
  if (!el) return;
  resize = new ResizeObserver(measure);
  resize.observe(el);
  measure();
});
watch(
  () => [props.index, current.value?.url] as const,
  () => {
    view.fit = true;
    view.x = view.y = 0;
    loaded.value = false;
    natural.w = natural.h = 0;
  },
);
function onLoad(event: Event) {
  const img = event.target as HTMLImageElement;
  natural.w = img.naturalWidth;
  natural.h = img.naturalHeight;
  loaded.value = true;
  measure();
}

function zoomAt(next: number, px = stageSize.w / 2, py = stageSize.h / 2) {
  const clamped = Math.min(16, Math.max(0.05, next));
  const s = scale.value;
  const left = stageSize.w / 2 + view.x - (natural.w * s) / 2;
  const top = stageSize.h / 2 + view.y - (natural.h * s) / 2;
  const qx = (px - left) / s;
  const qy = (py - top) / s;
  view.fit = false;
  view.scale = clamped;
  view.x = px - qx * clamped - stageSize.w / 2 + (natural.w * clamped) / 2;
  view.y = py - qy * clamped - stageSize.h / 2 + (natural.h * clamped) / 2;
}
const fit = () => Object.assign(view, { fit: true, x: 0, y: 0 });
const actual = (px?: number, py?: number) => zoomAt(1, px, py);
function onWheel(event: WheelEvent) {
  event.preventDefault();
  const rect = stage.value!.getBoundingClientRect();
  zoomAt(scale.value * Math.pow(1.0015, -event.deltaY), event.clientX - rect.left, event.clientY - rect.top);
}
function onDoubleClick(event: MouseEvent) {
  const rect = stage.value!.getBoundingClientRect();
  if (view.fit) actual(event.clientX - rect.left, event.clientY - rect.top);
  else fit();
}

const pointers = new Map<number, { x: number; y: number }>();
let pinch: { distance: number; scale: number; cx: number; cy: number } | null = null;
let pan: { x: number; y: number; vx: number; vy: number } | null = null;
function onPointerDown(event: PointerEvent) {
  if (event.button !== 0) return;
  (event.target as HTMLElement).setPointerCapture?.(event.pointerId);
  pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  if (pointers.size === 2) {
    const [a, b] = [...pointers.values()];
    const rect = stage.value!.getBoundingClientRect();
    pinch = { distance: Math.hypot(a.x - b.x, a.y - b.y), scale: scale.value, cx: (a.x + b.x) / 2 - rect.left, cy: (a.y + b.y) / 2 - rect.top };
    pan = null;
  } else pan = { x: event.clientX, y: event.clientY, vx: view.x, vy: view.y };
}
function onPointerMove(event: PointerEvent) {
  if (!pointers.has(event.pointerId)) return;
  pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  if (pinch && pointers.size === 2) {
    const [a, b] = [...pointers.values()];
    zoomAt((pinch.scale * Math.hypot(a.x - b.x, a.y - b.y)) / pinch.distance, pinch.cx, pinch.cy);
  } else if (pan && !view.fit) {
    view.x = pan.vx + event.clientX - pan.x;
    view.y = pan.vy + event.clientY - pan.y;
  }
}
function onPointerUp(event: PointerEvent) {
  pointers.delete(event.pointerId);
  if (pointers.size < 2) pinch = null;
  pan = null;
}

const close = () => emit('update:index', null);
function go(step: number) {
  if (props.index === null) return;
  const next = props.index + step;
  if (next >= 0 && next < props.items.length) emit('update:index', next);
}

function onKey(event: KeyboardEvent) {
  if (event.key === 'ArrowRight') go(1);
  else if (event.key === 'ArrowLeft') go(-1);
  else if (event.key === '+' || event.key === '=') zoomAt(scale.value * 1.25);
  else if (event.key === '-') zoomAt(scale.value / 1.25);
  else if (event.key === '0') fit();
  else if (event.key === '1') actual();
  else return;
  event.preventDefault();
}
// Escape and a click outside close it; the keys are the viewer's while it is on top.
useLayer({ kind: 'dialog', modal: true, open: () => open.value, close, elements: () => [shell.value], initialFocus: () => shell.value });
watch(open, async (value) => {
  if (!value) return;
  await nextTick();
  shell.value?.focus();
  measure();
});
onBeforeUnmount(() => resize?.disconnect());
const strip = computed(() => props.items.map((item, i) => ({ item, i, current: i === props.index })));
const transition = computed(() => (prefersReducedMotion() ? 'none' : undefined));
</script>

<template>
  <Teleport to="body">
    <Transition name="scrim">
      <div v-if="open && current" ref="shell" class="viewer" tabindex="-1" role="dialog" aria-modal="true" :aria-label="current.name" @keydown="onKey">
        <header class="bar">
          <IconButton :icon="icons.X" :label="t('viewer.close')" @click="close" />
          <div class="title">
            <span class="type-title-medium name">{{ current.name }}</span>
            <span class="type-body-small dim">{{ t('viewer.position', { index: (index ?? 0) + 1, total: items.length }) }}</span>
          </div>
          <span class="type-label-medium dim zoom">{{ zoomLabel }}</span>
          <IconButton :icon="icons.Minus" :label="t('viewer.zoomOut')" @click="zoomAt(scale / 1.25)" />
          <IconButton :icon="icons.Plus" :label="t('viewer.zoomIn')" @click="zoomAt(scale * 1.25)" />
          <IconButton :icon="icons.Maximize" :label="view.fit ? t('viewer.actual') : t('viewer.fit')" @click="view.fit ? actual() : fit()" />
        </header>

        <div
          ref="stage"
          class="stage"
          :class="{ zoomed: !view.fit }"
          @wheel="onWheel"
          @dblclick="onDoubleClick"
          @pointerdown="onPointerDown"
          @pointermove="onPointerMove"
          @pointerup="onPointerUp"
          @pointercancel="onPointerUp"
        >
          <MediaImage :key="current.url" :src="current.url" class="image" :class="{ loaded }" :style="[imageStyle, { transition }]" alt="" draggable="false" @load="onLoad" />
          <button v-if="(index ?? 0) > 0" type="button" class="nav prev" :aria-label="t('viewer.previous')" @click.stop="go(-1)" @pointerdown.stop>
            <AppIcon :icon="icons.ChevronLeft" />
          </button>
          <button v-if="(index ?? 0) < items.length - 1" type="button" class="nav next" :aria-label="t('viewer.next')" @click.stop="go(1)" @pointerdown.stop>
            <AppIcon :icon="icons.ChevronRight" />
          </button>
        </div>

        <nav class="filmstrip" :aria-label="t('viewer.filmstrip')">
          <button
            v-for="frame in strip"
            :key="`${frame.i}-${frame.item.name}`"
            type="button"
            class="frame"
            :class="{ current: frame.current }"
            :aria-label="frame.item.name"
            :aria-current="frame.current || undefined"
            @click="emit('update:index', frame.i)"
          >
            <MediaImage :src="frame.item.url" alt="" loading="lazy" draggable="false" />
          </button>
        </nav>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.viewer {
  position: fixed; inset: 0; z-index: var(--app-z-viewer); display: flex; flex-direction: column; outline: none;
  background: color-mix(in srgb, var(--md-sys-color-scrim) 94%, var(--md-sys-color-surface)); color: var(--app-color-on-scrim);
  --md-icon-button-icon-color: var(--app-color-on-scrim);
  --md-icon-button-hover-icon-color: var(--app-color-on-scrim);
  --md-icon-button-focus-icon-color: var(--app-color-on-scrim);
  --md-icon-button-pressed-icon-color: var(--app-color-on-scrim);
  --md-icon-button-hover-state-layer-color: var(--app-color-on-scrim);
  --md-icon-button-pressed-state-layer-color: var(--app-color-on-scrim);
  --md-icon-button-disabled-icon-color: var(--app-color-on-scrim);
}
.bar { display: flex; align-items: center; gap: var(--app-space-1); min-height: 56px; padding: 0 var(--app-space-2); }
.title { flex: 1; min-width: 0; display: flex; flex-direction: column; }
.name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.dim { opacity: 0.72; }
.zoom { min-width: 48px; text-align: right; font-variant-numeric: tabular-nums; }
.stage { position: relative; flex: 1; min-height: 0; overflow: hidden; touch-action: none; cursor: zoom-in; user-select: none; }
.stage.zoomed { cursor: grab; }
.stage.zoomed:active { cursor: grabbing; }
.image { position: absolute; top: 0; left: 0; transform-origin: 0 0; opacity: 0; transition: opacity var(--md-sys-motion-duration-short4) var(--md-sys-motion-easing-standard); }
.image.loaded { opacity: 1; }
.nav {
  position: absolute; top: 50%; translate: 0 -50%; display: grid; place-items: center; width: 48px; height: 96px; border: 0; cursor: pointer;
  background: color-mix(in srgb, var(--md-sys-color-scrim) 40%, transparent); color: var(--app-color-on-scrim);
  opacity: 0; transition: opacity var(--md-sys-motion-duration-short4) var(--md-sys-motion-easing-standard);
}
.stage:hover .nav, .nav:focus-visible { opacity: 1; }
.prev { left: 0; border-radius: 0 var(--md-sys-shape-corner-large) var(--md-sys-shape-corner-large) 0; }
.next { right: 0; border-radius: var(--md-sys-shape-corner-large) 0 0 var(--md-sys-shape-corner-large); }
.filmstrip {
  flex: none; display: flex; gap: var(--app-space-1); overflow-x: auto; overscroll-behavior-x: contain; padding: var(--app-space-2);
  scrollbar-width: thin; scrollbar-color: color-mix(in srgb, var(--app-color-on-scrim) 40%, transparent) transparent;
}
.frame {
  flex: none; width: 56px; height: 56px; padding: 0; border: 2px solid transparent; border-radius: var(--md-sys-shape-corner-small);
  overflow: hidden; background: var(--md-sys-color-surface-container-highest); cursor: pointer; opacity: 0.6;
}
.frame.current { border-color: var(--md-sys-color-primary); opacity: 1; }
.frame img { width: 100%; height: 100%; object-fit: cover; pointer-events: none; }
@media (max-width: 599px) {
  .nav { opacity: 1; width: 40px; height: 64px; }
  .zoom { display: none; }
}
</style>
