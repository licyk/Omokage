<script setup lang="ts">
import { computed, ref } from 'vue';
import { useTaskActions } from '@/api/queries/tasks';
import type { Job, JobState } from '@/api/types';
import ErrorNotice from '@/components/ErrorNotice.vue';
import JobLogView from '@/components/JobLogView.vue';
import { useI18n } from '@/i18n';
import { formatBytes, formatEta } from '@/format';
import { isFinished, type Job as StoredJob } from '@/stores/jobs';
import { AppCard, Badge, IconButton, ProgressBar, TRANSITIONS, collapseHooks, icons } from '@/ui';

/** One long operation: title, state, progress, cancel, retry and its log. */
const props = defineProps<{ job: Job; live?: StoredJob; compact?: boolean }>();
const { t, tOr } = useI18n();
const actions = useTaskActions();
const showLog = ref(false);
const finished = computed(() => isFinished(props.job.state as JobState));
const TONES: Record<string, 'primary' | 'error' | 'warning' | 'neutral'> = { completed: 'primary', failed: 'error', interrupted: 'warning', cancelled: 'neutral', partial: 'warning' };
const tone = computed(() => TONES[props.job.state] ?? 'neutral');
const active = computed(() => !finished.value);
// A waiting task names its resource: cuda:0, engine:wd-tagger, io, inference.
const stateText = computed(() =>
  props.job.state === 'waiting' && props.job.waiting_for ? tOr(`jobs.waitingFor.${props.job.waiting_for.split(':')[0]}`, props.job.waiting_for) : tOr(`jobs.states.${props.job.state}`, props.job.state),
);
/** A download's bytes, speed and time left: "88 MB of 210 MB · 8.4 MB/s · 14s left". */

const sub = computed(() => {
  // An ended task's state is its badge, so the line under the title says what else there is to know.
  const parts = finished.value ? [] : [stateText.value];
  if (props.job.kind !== 'inspect') parts.push(tOr(`jobs.kinds.${props.job.kind}`, props.job.kind));
  if (!finished.value && props.job.step) parts.push(props.job.step);
  return parts.join(' · ');
});
/** What the running work last reported, which is newer than the listing the card was built from. */
const live = computed(() => props.live);
const share = computed(() => live.value?.progress ?? (props.job.state === 'running' ? props.job.progress : null));
/** A download's bytes, speed and time left: "88 MB of 210 MB · 8.4 MB/s · 14s left". */
const liveTransfer = computed(() => {
  const x = live.value?.transfer ?? props.job.transfer;
  if (!x || finished.value) return '';
  const parts = [t('jobs.transfer', { done: formatBytes(x.done_bytes), total: x.total_bytes ? formatBytes(x.total_bytes) : '?' })];
  if (x.bytes_per_second) parts.push(t('jobs.speed', { speed: formatBytes(x.bytes_per_second) }));
  if (x.bytes_per_second && x.eta_seconds != null) parts.push(t('jobs.eta', { time: formatEta((x.total_bytes ?? x.done_bytes) - x.done_bytes, x.bytes_per_second) || '0s' }));
  return parts.join(' · ');
});
/** The file or item it is on now. */
const liveLabel = computed(() => live.value?.label ?? props.job.message ?? '');
</script>

<template>
  <AppCard variant="outlined" class="job" :class="{ compact }">
    <div class="head">
      <div class="titles">
        <span class="type-title-small name">{{ job.title }}</span>
        <span class="type-body-small muted sub">{{ sub }}</span>
      </div>
      <Badge v-if="finished" :value="tOr(`jobs.states.${job.state}`, job.state)" :tone="tone" />
      <template v-if="active">
        <IconButton v-if="job.state === 'waiting' && job.can_run_anyway" :icon="icons.Play" :label="t('jobs.runAnyway')" @click="actions.runAnyway.mutate(job.id)" />
        <IconButton :icon="icons.X" :label="t('jobs.cancel')" @click="actions.cancel.mutate(job.id)" />
      </template>
      <IconButton v-if="job.can_retry" :icon="icons.RotateCcw" :label="t('jobs.retry')" @click="actions.retry.mutate({ id: job.id })" />
      <IconButton :icon="icons.FileText" :label="showLog ? t('jobs.hideLog') : t('jobs.log')" @click="showLog = !showLog" />
      <slot name="dismiss" />
    </div>
    <ProgressBar v-if="active" :value="share" :label="job.title" />
    <span v-if="liveLabel" class="type-body-small muted label">{{ liveLabel }}</span>
    <span v-if="liveTransfer" class="type-body-small muted transfer">{{ liveTransfer }}</span>
    <ErrorNotice v-if="job.error" :error="job.error" />
    <Transition :name="TRANSITIONS.collapse" v-bind="collapseHooks">
      <JobLogView v-if="showLog" :job-id="job.id" :kind="job.kind" />
    </Transition>
  </AppCard>
</template>

<style scoped>
.job { display: flex; flex-direction: column; gap: var(--app-space-2); padding: var(--app-space-3) var(--app-space-2) var(--app-space-3) var(--app-space-4); min-width: 0; }
.head { display: flex; align-items: center; gap: var(--app-space-1); min-width: 0; }
.titles { display: flex; flex-direction: column; flex: 1; min-width: 0; }
.name, .sub { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.label, .transfer { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.transfer { font-variant-numeric: tabular-nums; }
.muted { color: var(--md-sys-color-on-surface-variant); }
</style>
