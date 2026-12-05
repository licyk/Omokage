<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useAllDatasets } from '@/api/queries/datasets';
import { useExperimentActions, useTrainingMethods } from '@/api/queries/experiments';
import { useModels } from '@/api/queries/models';
import type { Experiment, TrainOptions } from '@/api/types';
import ErrorNotice from '@/components/ErrorNotice.vue';
import { useI18n } from '@/i18n';
import { AppButton, AppDialog, SelectField, TextField } from '@/ui';

/**
 * A new experiment: a name, the base model, the dataset to learn from, the method that trains it
 * and the settings it starts with. The rest — the plan, the stages, the metrics — lives on the
 * experiment's own page.
 */
const open = defineModel<boolean>('open', { default: false });
const props = defineProps<{ dataset?: string }>();
const emit = defineEmits<{ created: [Experiment] }>();
const { t, tOr } = useI18n();
const models = useModels();
const datasets = useAllDatasets();
const actions = useExperimentActions();
const name = ref('');
const model = ref('');
const dataset = ref('');
const method = ref('');
const steps = ref(10);
const learningRate = ref(0.00001);
const batch = ref(1);
const keep = ref(0);
const error = ref<unknown>(null);
const methods = useTrainingMethods(model);
const methodOptions = computed(() =>
  Object.entries(methods.data.value ?? {}).map(([id, spec]) => ({ value: id, label: (spec as { available?: boolean }).available === false ? `${tOr(`values.${id}`, id)} (${t('train.unavailable')})` : tOr(`values.${id}`, id) })),
);
const chosen = computed(() => (methods.data.value ?? {})[method.value] as { available?: boolean; reason?: string; hyperparams?: Record<string, { default?: unknown }> } | undefined);

watch(open, (value) => {
  if (!value) return;
  error.value = null;
  dataset.value = props.dataset ?? dataset.value ?? datasets.data.value?.[0]?.id ?? '';
  model.value = model.value || models.data.value?.[0]?.id || '';
  name.value = '';
});
watch(
  () => models.data.value,
  (rows) => {
    if (!model.value && rows?.length) model.value = rows[0].id;
  },
);
// The first method of the model, unless the chosen one still fits.
watch(
  () => methods.data.value,
  (specs) => {
    const ids = Object.keys(specs ?? {});
    if (!ids.includes(method.value)) method.value = ids.find((id) => (specs?.[id] as { available?: boolean }).available !== false) ?? ids[0] ?? '';
  },
);
const ready = computed(() => !!name.value.trim() && !!model.value && !!dataset.value && !!method.value);

function create() {
  error.value = null;
  const hyperparams = Object.fromEntries(
    Object.entries(chosen.value?.hyperparams ?? {})
      .filter(([, spec]) => spec.default !== undefined)
      .map(([key, spec]) => [key, spec.default]),
  );
  const options = {
    dataset: dataset.value,
    model: model.value,
    method: method.value,
    steps: Number(steps.value),
    learning_rate: Number(learningRate.value),
    batch_size: Number(batch.value),
    keep_checkpoints: Number(keep.value),
    hyperparams,
  } as unknown as TrainOptions;
  actions.save.mutate(
    { id: null, name: name.value.trim(), options },
    {
      onSuccess: (experiment) => {
        open.value = false;
        emit('created', experiment);
      },
      onError: (e) => (error.value = e),
    },
  );
}
</script>

<template>
  <AppDialog v-model:open="open" :title="t('train.newExperiment')" width="medium" :close-label="t('common.close')">
    <div class="body">
      <TextField v-model="name" :label="t('train.experimentName')" />
      <div class="grid">
        <SelectField v-model="model" :label="t('train.baseModel')" :options="(models.data.value ?? []).map((m) => ({ value: m.id, label: m.title }))" />
        <SelectField v-model="dataset" :label="t('train.dataset')" :options="(datasets.data.value ?? []).map((d) => ({ value: d.id, label: d.project_name ? `${d.project_name} · ${d.name}` : d.name }))" />
        <SelectField v-model="method" :label="t('train.method')" :options="methodOptions" />
      </div>
      <p v-if="chosen && chosen.available === false" class="type-body-medium err">{{ chosen.reason }}</p>
      <div class="grid">
        <TextField v-model="steps" type="number" :min="1" :label="t('train.steps')" />
        <TextField v-model="learningRate" type="number" :min="0" :step="'any'" :label="t('train.learningRate')" />
        <TextField v-model="batch" type="number" :min="1" :label="t('train.batch')" />
        <TextField v-model="keep" type="number" :min="0" :label="t('train.keepCheckpoints')" />
      </div>
      <p class="type-body-small muted">{{ t('train.moreLater') }}</p>
      <ErrorNotice v-if="error" :error="error" />
    </div>
    <template #actions>
      <AppButton variant="text" @click="open = false">{{ t('common.cancel') }}</AppButton>
      <AppButton :disabled="!ready" :loading="actions.save.isPending.value" @click="create">{{ t('common.create') }}</AppButton>
    </template>
  </AppDialog>
</template>

<style scoped>
.body { display: flex; flex-direction: column; gap: var(--app-space-3); min-width: 0; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(220px, 100%), 1fr)); gap: var(--app-space-3); align-items: start; }
p { margin: 0; }
.muted { color: var(--md-sys-color-on-surface-variant); }
.err { color: var(--md-sys-color-error); }
</style>
