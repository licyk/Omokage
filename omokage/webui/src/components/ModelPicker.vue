<script setup lang="ts">
import { computed, type MaybeRefOrGetter, toValue } from 'vue';
import { useModels, useReadiness } from '@/api/queries/models';
import type { ModelInfo, Readiness } from '@/api/types';
import { formatBytes } from '@/format';
import { useI18n } from '@/i18n';
import { Badge, PickerMenu, icons, type PickerOption } from '@/ui';

/**
 * The model to run, chosen the way Mizuoto chooses a speech model: a field that opens a searchable
 * list, each row naming the model's engine, mode and size, and carrying what stops it (the engine
 * disabled, a licence to accept, packages missing, the weights not downloaded). A model that is not
 * ready can still be chosen; the line under the field says what is missing and how to get it.
 */
const props = withDefaults(defineProps<{ backend?: MaybeRefOrGetter<string>; disabled?: boolean; label?: string; installedOnly?: boolean }>(), { installedOnly: false });
const model = defineModel<string>({ required: true });
const { t, tOr } = useI18n();
const models = useModels();
const backend = computed(() => toValue(props.backend ?? 'auto'));
const readiness = useReadiness(model, backend);
const state = computed(() => readiness.data.value as Readiness | undefined);
const selected = computed<ModelInfo | undefined>(() => models.data.value?.find((m) => m.id === model.value));
/** What stops the chosen model running, if anything: the only thing worth a line under the field. */
const problem = computed(() => {
  const s = state.value;
  if (!s || s.ready) return '';
  if (!s.enabled) return 'disabled';
  if (s.licence) return 'licence';
  if (!s.compatible) return 'incompatible';
  return Object.keys(s.errors ?? {}).length ? 'errors' : '';
});
const shown = computed(() => (models.data.value ?? []).filter((m) => !props.installedOnly || m.installed));
const size = (m: ModelInfo) => (m.size_bytes ? formatBytes(m.size_bytes) : '');

const options = computed<PickerOption[]>(() =>
  shown.value.map((m) => {
    const badges: PickerOption['badges'] = [];
    if (m.installed) badges.push({ text: t('inspect.installed'), tone: 'primary' });
    if (m.partial) badges.push({ text: t('models.partial'), tone: 'warning' });
    if (m.missing.length) badges.push({ text: t('inspect.missing'), tone: 'warning' });
    return {
      value: m.id,
      label: m.title,
      description: [m.engine, tOr(`values.${m.mode}`, m.mode), size(m)].filter(Boolean).join(' · '),
      keywords: [m.id, m.engine, m.mode],
      badges,
    };
  }),
);
defineExpose({ readiness, selected, state });
</script>

<template>
  <div class="picker">
    <PickerMenu
      v-model="model"
      :label="label ?? t('inspect.model')"
      :options="options"
      :icon="icons.Boxes"
      :placeholder="models.isLoading.value ? t('common.loading') : t('inspect.chooseModel')"
      :loading="models.isLoading.value"
      :disabled="disabled"
      :search-label="t('inspect.find')"
      :no-matches="t('common.noMatches')"
    />
    <!-- Only what stops the model: its engine and size are already on the field and in the list. -->
    <div v-if="problem" class="state type-body-small">
      <Badge v-if="problem === 'disabled'" :value="t('inspect.enableEngine')" tone="warning" />
      <Badge v-else-if="problem === 'licence'" :value="state?.licence?.key ?? ''" tone="warning" />
      <Badge v-else-if="problem === 'incompatible'" :value="t('inspect.incompatible')" tone="error" />
      <span v-else class="muted" role="alert">{{ state?.errors ? Object.values(state.errors).join(' · ') : '' }}</span>
    </div>
    <div v-if="selected?.missing.length && !state?.remote" class="missing">
      <span class="type-body-small muted">{{ t('inspect.missing') }}</span>
      <code class="type-body-small">python -m pip install {{ selected.missing.map((p) => (p === 'cv2' ? 'opencv-python-headless' : p)).join(' ') }}</code>
    </div>
  </div>
</template>

<style scoped>
.picker { display: flex; flex-direction: column; gap: var(--app-space-1); min-width: 0; }
.state { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-1) var(--app-space-2); }
.missing { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-1) var(--app-space-2); }
.muted { margin: 0; color: var(--md-sys-color-on-surface-variant); overflow-wrap: anywhere; }
code { overflow-wrap: anywhere; }
</style>
