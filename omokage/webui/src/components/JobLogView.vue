<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { fetchRunLog, fetchTaskLog } from '@/api/queries/tasks';
import { onRunEvents, onTaskLog } from '@/api/socket';
import type { RunLogEvent } from '@/api/types';
import { useI18n } from '@/i18n';
import { EmptyState, icons } from '@/ui';

/**
 * A task's log. An image job's is its run's events (``run.started``, ``item.result`` …), streamed by
 * the socket while it runs and read from the history before; every other task's is its own lines
 * (``task_log``), which the socket appends as they are written.
 */
const props = defineProps<{ jobId: string; kind: string }>();
const { t } = useI18n();
const lines = ref<string[]>([]);
const events = ref<RunLogEvent[]>([]);
const INSPECT = computed(() => props.kind === 'inspect');
const MAX = 200;

const text = (e: RunLogEvent) => [e.seq, e.type, e.name, e.message, e.status, e.item_id != null ? `#${e.item_id}` : ''].filter((v) => v !== undefined && v !== '').join(' · ');
async function load() {
  if (INSPECT.value) events.value = await fetchRunLog(props.jobId, true);
  else lines.value = (await fetchTaskLog(props.jobId)).lines;
}
let stop: (() => void) | undefined;
onMounted(() => {
  void load();
  stop = INSPECT.value
    ? onRunEvents(props.jobId, (e) => {
        const row = e as unknown as RunLogEvent;
        events.value = [...events.value.filter((x) => x.seq < row.seq), row].slice(-MAX);
      })
    : onTaskLog(props.jobId, (more) => (lines.value = [...lines.value, ...more].slice(-MAX)));
});
onBeforeUnmount(() => stop?.());
watch(() => props.jobId, load);
</script>

<template>
  <div class="log">
    <span class="type-label-medium muted">{{ INSPECT ? t('jobs.runLog') : t('jobs.taskLog') }}</span>
    <EmptyState v-if="INSPECT ? !events.length : !lines.length" :icon="icons.FileText" :title="t('jobs.noLog')" />
    <pre v-else class="box type-body-small">{{ INSPECT ? events.map(text).join('\n') : lines.join('\n') }}</pre>
  </div>
</template>

<style scoped>
.log { display: flex; flex-direction: column; gap: var(--app-space-1); min-width: 0; }
.box { margin: 0; padding: var(--app-space-2) var(--app-space-3); border-radius: var(--md-sys-shape-corner-small); background: var(--md-sys-color-surface-container-highest); max-height: 320px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
.muted { color: var(--md-sys-color-on-surface-variant); }
</style>
