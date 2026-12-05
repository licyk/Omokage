<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { useAllDatasets } from '@/api/queries/datasets';
import { useExperimentActions, useExperimentPlan, useExperiments, useExperimentValidation, useTrainingJob, useTrainingMethods } from '@/api/queries/experiments';
import { useComputeInfo, useModels } from '@/api/queries/models';
import type { ExperimentPlan, MetricPoint, TrainOptions, TrainingMethod } from '@/api/types';
import ErrorNotice from '@/components/ErrorNotice.vue';
import { useI18n } from '@/i18n';
import { formatBytes } from '@/format';
import { AppButton, Badge, Checkbox, ConfirmDialog, DataList, EmptyState, ExpansionPanel, LineChart, PageFooter, SelectField, Surface, Switch, Tabs, TextField, icons, morphStyle, useSnackbar } from '@/ui';

/**
 * One training experiment: its definition (dataset, model, method, steps and the method's options),
 * a preflight plan (how many samples, the estimated bytes, a suggested memory and batch), running it
 * stage by stage, and its job (state, metric curves by stage, validation previews, artifact).
 */
const props = defineProps<{ id: string }>();
const router = useRouter();
const { t, tOr } = useI18n();
const snackbar = useSnackbar();
const models = useModels();
const compute = useComputeInfo();
const experiments = useExperiments();
const datasets = useAllDatasets();
const actions = useExperimentActions();
const error = ref<unknown>(null);
const onError = (e: unknown) => (error.value = e);

const DEFAULTS = (): TrainOptions =>
  ({
    dataset: '',
    validation_samples: [],
    validation_stages: ['fit'],
    model: 'blip-large',
    method: 'decoder-last-layer',
    device: 'auto',
    steps: 10,
    learning_rate: 1e-5,
    priority: 0,
    batch_size: 1,
    precision: 'float32',
    memory: 'normal',
    attention: 'auto',
    keep_checkpoints: 0,
    checkpoint_interval: 10,
    hyperparams: {},
    seed: 1234,
    deterministic: false,
  }) as unknown as TrainOptions;
const name = ref('');
const options = ref<TrainOptions>(DEFAULTS());
const methods = useTrainingMethods(computed(() => options.value.model));
const definition = computed(() => experiments.data.value?.find((e) => e.id === props.id));
const title = computed(() => definition.value?.name ?? t('experiments.definition'));
const dirty = computed(() => !definition.value || definition.value.name !== name.value || JSON.stringify(definition.value.options) !== JSON.stringify(options.value));
watch(
  definition,
  (row) => {
    name.value = row?.name ?? '';
    options.value = row ? JSON.parse(JSON.stringify(row.options)) : DEFAULTS();
  },
  { immediate: true },
);
watch(
  () => datasets.data.value,
  (rows) => {
    const id = options.value.dataset;
    if (id && rows && !rows.some((d) => d.id === id)) options.value.dataset = '';
  },
);
// A method the model does not offer (after a model change) falls back to its first.
watch(methods.data, (value) => {
  const available = Object.keys(value ?? {});
  if (available.length && !available.includes(options.value.method)) options.value.method = available[0];
});
const method = computed<TrainingMethod | undefined>(() => methods.data.value?.[options.value.method]);
const hyperparams = computed<Record<string, string | number | boolean>>({
  get: () => (options.value.hyperparams ?? {}) as Record<string, string | number | boolean>,
  set: (v) => (options.value.hyperparams = v as never),
});
const stages = computed(() => method.value?.stages?.map((s) => s.id) ?? ['fit']);
const deviceOptions = computed(() => [
  { value: 'auto', label: t('inspect.auto') },
  { value: 'cpu', label: 'CPU' },
  ...(compute.data.value?.devices ?? []).filter((d) => d.id !== 'cpu').map((d) => ({ value: d.id, label: `${d.id} · ${d.name}` })),
]);
const choice = <T,>(values: readonly T[]) => values.map((v) => ({ value: String(v), label: tOr(`values.${String(v)}`, String(v)) }));

const plan = useExperimentPlan(computed(() => props.id));
const planData = computed<ExperimentPlan | undefined>(() => plan.data.value);
const jobId = ref('');
watch(
  () => planData.value?.job,
  (id) => (jobId.value = id ?? jobId.value),
  { immediate: true },
);
const job = useTrainingJob(computed(() => jobId.value || null));
const candidates = useExperimentValidation(computed(() => props.id), computed(() => planData.value?.signature ?? null));

async function save() {
  try {
    await actions.save.mutateAsync({ id: props.id, name: name.value, options: options.value });
    snackbar.show(t('settings.saved'));
  } catch (e) {
    onError(e);
  }
}
async function run(through: string) {
  try {
    const result = await actions.run.mutateAsync({ id: props.id, through });
    if (result.job) jobId.value = result.job;
    await plan.refetch();
  } catch (e) {
    onError(e);
  }
}
const removing = ref(false);
async function remove() {
  await actions.remove.mutateAsync(props.id).catch(onError);
  router.push('/train');
}
const cancel = () => jobId.value && actions.cancel.mutateAsync(jobId.value).catch(onError);

// Metric curves, by stage.
const stage = ref('fit');
const points = computed<MetricPoint[]>(() => job.data.value?.metrics ?? []);
const metricNames = computed(() => [...new Set(points.value.flatMap((p) => Object.keys(p.metrics)))]);
const chosenMetrics = ref<string[]>(['loss']);
watch(metricNames, (names) => {
  chosenMetrics.value = chosenMetrics.value.filter((m) => names.includes(m));
  if (!chosenMetrics.value.length && names.length) chosenMetrics.value = [names[0]];
});
watch(
  () => job.data.value?.metric_stages,
  (list) => {
    if (list?.length && !list.includes(stage.value)) stage.value = list[0];
  },
);
const series = computed(() => chosenMetrics.value.map((key) => ({ label: tOr(`values.${key}`, key), points: points.value.filter((p) => p.stage === stage.value && p.metrics[key] !== undefined).map((p) => [p.step, p.metrics[key]] as [number, number]) })));
const last = computed(() => points.value.filter((p) => p.stage === stage.value).at(-1));
const previews = computed(() => {
  const rows = (job.data.value?.validation ?? []).length ? job.data.value!.validation : (candidates.data.value ?? []);
  const groups = new Map<string, typeof rows>();
  for (const row of rows) {
    if (!groups.has(row.sample)) groups.set(row.sample, []);
    groups.get(row.sample)!.push(row);
  }
  return [...groups.values()];
});
</script>

<template>
  <div class="experiment" :style="morphStyle(`experiment:${props.id}`)">
    <div class="sections">
      <header class="head">
        <IconButton :icon="icons.ArrowLeft" :label="t('common.back')" @click="router.push('/train')" />
        <h1 class="type-headline-small title">{{ title }}</h1>
        <Badge v-if="definition" :value="tOr(`jobs.states.${definition.status}`, definition.status)" :tone="definition.status === 'completed' ? 'primary' : definition.status === 'failed' ? 'error' : 'neutral'" />
      </header>
      <ErrorNotice v-if="error || experiments.error.value" :error="error || experiments.error.value" dismissible @dismiss="error = null" />

      <Surface :level="0" shape="large" class="section">
        <h2 class="type-title-medium">{{ t('experiments.definition') }}</h2>
        <TextField v-model="name" :label="t('common.name')" />
        <div class="row">
          <SelectField v-model="options.dataset" :label="t('train.dataset')" :options="(datasets.data.value ?? []).map((d) => ({ value: d.id, label: d.project_name ? `${d.project_name} · ${d.name}` : d.name }))" />
          <SelectField v-model="options.model" :label="t('train.baseModel')" :options="(models.data.value ?? []).map((m) => ({ value: m.id, label: m.title }))" />
          <SelectField v-model="options.method" :label="t('train.method')" :options="Object.keys(methods.data.value ?? {}).map((m) => ({ value: m, label: tOr(`values.${m}`, m) }))" />
          <SelectField v-model="options.device" :label="t('inspect.device')" :options="deviceOptions" />
        </div>
        <div class="row">
          <TextField v-model="options.steps" type="number" :min="1" :label="t('train.steps')" />
          <TextField v-model="options.learning_rate" type="number" :min="0" :step="'any'" :label="t('train.learningRate')" />
          <TextField v-model="options.batch_size" type="number" :min="1" :label="t('train.batch')" />
          <SelectField v-model="options.precision" :label="t('inspect.precision')" :options="choice(['float32', 'bfloat16', 'float16'])" />
          <SelectField v-model="options.memory" :label="t('experiments.memory')" :options="choice(['normal', 'low', 'lowest'])" />
          <SelectField v-model="options.attention" :label="t('inspect.attention')" :options="choice(method?.attention_modes ?? ['auto', 'eager', 'sdpa'])" />
          <TextField v-model="options.keep_checkpoints" type="number" :min="0" :label="t('train.keepCheckpoints')" />
          <TextField v-if="options.keep_checkpoints" v-model="options.checkpoint_interval" type="number" :min="1" :label="t('experiments.checkpointInterval')" />
        </div>
        <Switch v-model="options.deterministic" :label="t('train.deterministic')" inline />
        <ExpansionPanel v-if="method?.hyperparams && Object.keys(method.hyperparams).length" :label="t('experiments.hyperparams')">
          <div class="grid">
            <template v-for="(spec, key) in method.hyperparams" :key="key">
              <SelectField v-if="spec.choices" v-model="hyperparams[key] as string" :label="spec.label ?? tOr(`values.${key}`, key)" :options="spec.choices.map((c) => ({ value: c, label: c }))" />
              <Switch v-else-if="spec.type === 'boolean'" v-model="hyperparams[key] as boolean" :label="spec.label ?? tOr(`values.${key}`, key)" inline />
              <TextField v-else v-model="hyperparams[key] as number" type="number" :step="spec.step" :min="spec.min" :max="spec.max" :label="spec.label ?? tOr(`values.${key}`, key)" />
            </template>
          </div>
        </ExpansionPanel>
      </Surface>

      <Surface :level="0" shape="large" class="section">
        <div class="bar">
          <h2 class="type-title-medium">{{ t('experiments.plan') }}</h2>
          <AppButton variant="text" :icon="icons.Eye" :disabled="dirty || plan.isFetching.value" @click="plan.refetch()">{{ t('experiments.preflight') }}</AppButton>
        </div>
        <p v-if="dirty" class="type-body-small muted">{{ t('experiments.saveFirst') }}</p>
        <template v-if="planData">
          <p class="type-body-medium">{{ t('experiments.counts', { reviewed: planData.reviewed, excluded: planData.excluded, used: planData.samples }) }}</p>
          <DataList
            :rows="[
              { label: t('experiments.estimate'), value: formatBytes(planData.estimated_bytes) },
              { label: t('experiments.free'), value: planData.free_bytes != null ? formatBytes(planData.free_bytes) : '—' },
            ]"
          />
          <AppButton v-if="Object.keys(planData.suggested).length" variant="tonal" :icon="icons.Sparkles" @click="Object.assign(options, planData.suggested); save()">{{ t('experiments.applyPlan') }}</AppButton>
          <p v-for="e in planData.errors" :key="e" class="type-body-small err" role="alert">{{ e }}</p>
          <p v-for="w in planData.warnings" :key="w" class="type-body-small warn">{{ w }}</p>
          <div class="stages">
            <div v-for="s in stages" :key="s" class="stage">
              <Badge :value="planData.stages[s] ? t('experiments.done') : t('experiments.pending')" :tone="planData.stages[s] ? 'primary' : 'neutral'" />
              <span class="type-title-small">{{ tOr(`values.${s}`, s) }}</span>
              <AppButton variant="text" :icon="icons.Play" :disabled="dirty || !!planData.errors.length || !!(job.data.value && ['queued', 'running'].includes(job.data.value.status))" @click="run(s)">{{ t('experiments.runStage', { stage: tOr(`values.${s}`, s) }) }}</AppButton>
            </div>
          </div>
        </template>
      </Surface>

      <Surface v-if="job.data.value" :level="0" shape="large" class="section">
        <div class="bar">
          <h2 class="type-title-medium">{{ t('experiments.job') }}</h2>
          <Badge :value="tOr(`jobs.states.${job.data.value.status}`, job.data.value.status)" :tone="job.data.value.status === 'completed' ? 'primary' : job.data.value.status === 'failed' ? 'error' : 'neutral'" />
          <code class="type-body-small">{{ job.data.value.id.slice(0, 8) }}</code>
          <div class="actions">
            <AppButton v-if="['queued', 'running'].includes(job.data.value.status)" variant="outlined" :icon="icons.Square" @click="cancel">{{ t('inspect.cancel') }}</AppButton>
            <AppButton v-if="job.data.value.registered_model" variant="tonal" :icon="icons.Aperture" @click="router.push({ path: '/inspect', query: { model: job.data.value.registered_model } })">{{ t('experiments.useModel') }}</AppButton>
          </div>
        </div>
        <ErrorNotice v-if="job.data.value.error" :error="new Error(job.data.value.error)" />
        <template v-if="metricNames.length">
          <Tabs :model-value="stage" :tabs="(job.data.value.metric_stages.length ? job.data.value.metric_stages : stages).map((s) => ({ value: s, label: tOr(`values.${s}`, s) }))" @update:model-value="(v) => (stage = v)" />
          <div class="actions">
            <Checkbox v-for="m in metricNames" :key="m" dense :model-value="chosenMetrics.includes(m)" :label="tOr(`values.${m}`, m)" @update:model-value="(v) => (chosenMetrics = v ? [...chosenMetrics, m] : chosenMetrics.filter((x) => x !== m))" />
          </div>
          <p v-if="last" class="type-body-small muted">{{ t('experiments.latest', { step: last.step, of: options.steps }) }}</p>
          <LineChart :series="series" :height="220" :empty-text="t('experiments.noMetrics')" />
        </template>
        <p v-if="job.data.value.artifact" class="type-body-small muted">{{ t('experiments.artifact') }} · <code>{{ job.data.value.artifact }}</code></p>
        <template v-if="previews.length">
          <h3 class="type-title-small">{{ t('experiments.validation') }}</h3>
          <div v-for="group in previews" :key="group[0].sample" class="preview">
            <span class="type-label-medium">{{ group[0].name }}</span>
            <p v-for="row in group" :key="row.stage" class="type-body-medium text" :class="{ err: !!row.error }">
              <b class="type-label-small">{{ tOr(`values.${row.stage}`, row.stage) }}</b> · {{ row.error || row.text }}
            </p>
          </div>
        </template>
      </Surface>
      <EmptyState v-else :icon="icons.FlaskConical" :title="t('experiments.noJob')" />
    </div>

    <PageFooter>
      <div class="actions">
        <AppButton variant="text" :icon="icons.Trash2" @click="removing = true">{{ t('common.remove') }}</AppButton>
        <AppButton :icon="icons.Save" :disabled="!name || !options.dataset || !dirty" @click="save">{{ t('common.save') }}</AppButton>
      </div>
    </PageFooter>

    <ConfirmDialog v-model:open="removing" :title="t('common.remove')" :message="t('experiments.deleteConfirm', { name: title })" :confirm-label="t('common.remove')" :cancel-label="t('common.cancel')" danger @confirm="remove" />
  </div>
</template>

<style scoped>
/* The page itself carries the side padding, so the footer's negative margin cancels it and not more. */
.experiment { display: flex; flex-direction: column; min-height: 100%; padding-inline: var(--app-space-6); min-width: 0; }
.sections { display: flex; flex-direction: column; gap: var(--app-space-4); flex: 1; padding-top: var(--app-space-4); min-width: 0; }
.section { display: flex; flex-direction: column; gap: var(--app-space-3); padding: var(--app-space-4) var(--app-space-5); min-width: 0; }
.section h2, .section h3 { margin: 0; }
.head { display: flex; align-items: center; gap: var(--app-space-2); min-width: 0; }
.title { margin: 0; flex: 1; min-width: 0; overflow-wrap: anywhere; }
.bar { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2) var(--app-space-3); }
.row { display: flex; flex-wrap: wrap; gap: var(--app-space-3); align-items: flex-start; }
.row > * { flex: 1 1 200px; min-width: 0; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(200px, 100%), 1fr)); gap: var(--app-space-3); align-items: start; }
.actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-1) var(--app-space-2); margin-left: auto; }
.stages { display: flex; flex-direction: column; gap: var(--app-space-2); }
.stage { display: flex; align-items: center; gap: var(--app-space-2); flex-wrap: wrap; }
.preview { display: flex; flex-direction: column; gap: 2px; padding: var(--app-space-2) var(--app-space-3); border-radius: var(--md-sys-shape-corner-small); background: var(--md-sys-color-surface-container); }
.text { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.err { margin: 0; color: var(--md-sys-color-error); }
.warn { margin: 0; color: var(--md-sys-color-tertiary); }
.muted { margin: 0; color: var(--md-sys-color-on-surface-variant); }
@container app-content (max-width: 599px) {
  .experiment { padding-inline: var(--app-space-3); }
  .sections { padding-top: var(--app-space-3); }
  .section { padding: var(--app-space-3); }
}
</style>
