<script setup lang="ts">
import { computed, watch } from 'vue';
import { useTaskActions, useTaskList } from '@/api/queries/tasks';
import type { Job } from '@/api/types';
import JobCard from '@/components/JobCard.vue';
import { useI18n } from '@/i18n';
import { isFinished, useJobsStore } from '@/stores/jobs';
import { mergeTasks } from '@/components/taskList';
import { AppButton, EmptyState, SideSheet, TRANSITIONS, icons, staggerStyle } from '@/ui';

/** Active and recent tasks, from every screen, in a side sheet. ``focus`` brings one into view. */
const open = defineModel<boolean>('open', { default: false });
const props = defineProps<{ focus?: string | null }>();
const { t } = useI18n();
const jobs = useJobsStore();
const actions = useTaskActions();
const clear = () => actions.clear.mutate('', { onSuccess: () => jobs.remove(jobs.all.filter((j) => isFinished(j.status)).map((j) => j.id)) });
// This session's tasks (with live progress) first, then the recent history REST knows.
const recent = useTaskList({ limit: 30 });
// Opened to see the tasks there are now: the listing is read again, and what the socket has seen
// since is already in the store either way.
watch(open, (value) => value && recent.refetch());
const shown = computed<Job[]>(() => mergeTasks(recent.data.value?.items ?? [], jobs.all));

/** The focused task is drawn first, and scrolled to, so a job just started is the one seen. */
const ordered = computed<Job[]>(() => {
  const all = shown.value;
  const focus = props.focus;
  return focus ? [...all].sort((a, b) => Number(b.id === focus) - Number(a.id === focus)) : all;
});
watch(
  () => [open.value, props.focus] as const,
  ([isOpen, focus]) => {
    if (!isOpen || !focus) return;
    requestAnimationFrame(() => document.querySelector(`[data-job="${focus}"]`)?.scrollIntoView({ block: 'nearest' }));
  },
);
</script>

<template>
  <SideSheet v-model:open="open" :title="t('jobs.title')" :close-label="t('common.close')">
    <template #header-actions>
      <AppButton variant="text" :icon="icons.Trash2" :disabled="!shown.length" @click="clear">{{ t('jobs.clear') }}</AppButton>
    </template>
    <EmptyState v-if="!shown.length" :icon="icons.ListChecks" :title="t('jobs.none')" />
    <TransitionGroup v-else :name="TRANSITIONS.list" tag="div" class="list">
      <JobCard v-for="(job, i) in ordered" :key="job.id" :job="job" :live="jobs.byId[job.id]" compact :data-job="job.id" :style="staggerStyle(i)" />
    </TransitionGroup>
  </SideSheet>
</template>

<style scoped>
.list { position: relative; display: flex; flex-direction: column; gap: var(--app-space-2); }
</style>
