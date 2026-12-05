<script setup lang="ts">
import { computed, ref } from 'vue';
import { useRouter } from 'vue-router';
import { useAllDatasets } from '@/api/queries/datasets';
import { useExperiments } from '@/api/queries/experiments';
import type { Experiment } from '@/api/types';
import ErrorNotice from '@/components/ErrorNotice.vue';
import NewDatasetDialog from '@/components/NewDatasetDialog.vue';
import NewExperimentDialog from '@/components/NewExperimentDialog.vue';
import { useI18n } from '@/i18n';
import { AppButton, AppCard, AxisPanes, Badge, EmptyState, Tabs, TRANSITIONS, icons, morphStyle, staggerStyle, useSnackbar } from '@/ui';

/**
 * Training: the experiments (a base model fine-tuned on a dataset) and the datasets they learn
 * from, as two grids of cards. A card opens what it names; creating one happens in a dialog, so the
 * page itself is only ever the list.
 */
const { t, tOr } = useI18n();
const router = useRouter();
const snackbar = useSnackbar();
const experiments = useExperiments();
const datasets = useAllDatasets();
const TABS = ['experiments', 'datasets'] as const;
type Tab = (typeof TABS)[number];
const tab = ref<Tab>('experiments');
const tabs = computed(() => TABS.map((value) => ({ value, label: t(`train.tabs.${value}`) })));
const newExperiment = ref(false);
const newDataset = ref(false);
const datasetName = (id: string) => (datasets.data.value ?? []).find((d) => d.id === id)?.name ?? id;
const statusTone = (status: string) => (status === 'completed' ? 'primary' : status === 'failed' ? 'error' : status === 'running' ? 'primary' : 'neutral') as 'primary' | 'error' | 'neutral';
const summary = (e: Experiment) => tOr(`jobs.states.${e.status}`, e.status);
</script>

<template>
  <div class="train">
    <header class="bar">
      <Tabs v-model="tab" :tabs="tabs" class="tabs" />
      <AppButton v-if="tab === 'experiments'" :icon="icons.Plus" @click="newExperiment = true">{{ t('train.newExperiment') }}</AppButton>
      <AppButton v-else :icon="icons.Plus" @click="newDataset = true">{{ t('train.newDataset') }}</AppButton>
    </header>
    <ErrorNotice v-if="experiments.error.value || datasets.error.value" :error="experiments.error.value ?? datasets.error.value" />

    <AxisPanes :value="tab" :order="TABS">
      <div v-if="tab === 'experiments'" key="experiments" class="pane">
        <EmptyState v-if="experiments.isSuccess.value && !experiments.data.value?.length" :icon="icons.GraduationCap" :title="t('train.noExperiments')" :text="t('train.noExperimentsHint')" />
        <TransitionGroup v-else :name="TRANSITIONS.list" tag="div" class="grid">
          <AppCard
            v-for="(e, i) in experiments.data.value ?? []"
            :key="e.id"
            variant="filled"
            interactive
            class="card"
            :style="[staggerStyle(i), morphStyle(`experiment:${e.id}`)]"
            @activate="router.push(`/train/experiments/${e.id}`)"
          >
            <div class="head">
              <span class="type-title-medium name">{{ e.name }}</span>
              <Badge :value="summary(e)" :tone="statusTone(e.status)" />
            </div>
            <div class="facts type-body-small muted">
              <span>{{ e.options.model }}</span>
              <span>{{ tOr(`values.${e.options.method}`, e.options.method) }}</span>
              <span>{{ datasetName(e.options.dataset) }}</span>
            </div>
            <div class="facts type-body-small muted">
              <span>{{ t('train.stepsCount', { n: e.options.steps }) }}</span>
              <span>{{ t('train.learningRateValue', { rate: e.options.learning_rate }) }}</span>
            </div>
          </AppCard>
        </TransitionGroup>
      </div>

      <div v-else key="datasets" class="pane">
        <EmptyState v-if="datasets.isSuccess.value && !datasets.data.value?.length" :icon="icons.Layers" :title="t('train.noDatasets')" :text="t('train.noDatasetsHint')" />
        <TransitionGroup v-else :name="TRANSITIONS.list" tag="div" class="grid">
          <AppCard v-for="(d, i) in datasets.data.value ?? []" :key="d.id" variant="filled" interactive class="card" :style="[staggerStyle(i), morphStyle(`dataset:${d.id}`)]" @activate="router.push(`/train/datasets/${d.id}`)">
            <div class="head">
              <span class="type-title-medium name">{{ d.name }}</span>
              <Badge v-if="d.project_name" :value="d.project_name" tone="neutral" />
            </div>
            <div class="facts type-body-small muted">
              <span>{{ t('train.images', { n: d.samples }) }}</span>
              <span>{{ t('train.reviewedCount', { n: d.reviewed }) }}</span>
              <span v-if="d.excluded">{{ t('train.excludedCount', { n: d.excluded }) }}</span>
            </div>
            <div class="bar-share" aria-hidden="true">
              <span class="share reviewed" :style="{ width: `${d.samples ? (100 * d.reviewed) / d.samples : 0}%` }" />
              <span class="share excluded" :style="{ width: `${d.samples ? (100 * d.excluded) / d.samples : 0}%` }" />
            </div>
          </AppCard>
        </TransitionGroup>
      </div>
    </AxisPanes>

    <NewExperimentDialog v-model:open="newExperiment" @created="(e) => (snackbar.show(t('train.created', { name: e.name })), router.push(`/train/experiments/${e.id}`))" />
    <NewDatasetDialog v-model:open="newDataset" @created="(d) => (snackbar.show(t('train.created', { name: d.name })), router.push(`/train/datasets/${d.id}`))" />
  </div>
</template>

<style scoped>
.train { display: flex; flex-direction: column; gap: var(--app-space-4); padding: var(--app-space-4) var(--app-space-6) var(--app-space-6); min-width: 0; }
.bar { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2) var(--app-space-3); }
.tabs { flex: 1; min-width: 240px; }
.pane { display: flex; flex-direction: column; min-width: 0; }
.grid { position: relative; display: grid; grid-template-columns: repeat(auto-fill, minmax(min(300px, 100%), 1fr)); gap: var(--app-space-3); }
.card { display: flex; flex-direction: column; gap: var(--app-space-2); padding: var(--app-space-4); min-width: 0; }
.head { display: flex; align-items: center; gap: var(--app-space-2); min-width: 0; }
.name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.facts { display: flex; flex-wrap: wrap; gap: var(--app-space-1) var(--app-space-3); }
.muted { color: var(--md-sys-color-on-surface-variant); }
.bar-share { display: flex; height: 4px; margin-top: auto; overflow: hidden; border-radius: var(--md-sys-shape-corner-full); background: var(--md-sys-color-surface-container-highest); }
.share { height: 100%; }
.share.reviewed { background: var(--md-sys-color-primary); }
.share.excluded { background: var(--md-sys-color-tertiary); }
@container app-content (max-width: 599px) {
  .train { padding: var(--app-space-3); }
}
</style>
