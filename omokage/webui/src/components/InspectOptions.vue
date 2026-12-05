<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue';
import { getClientState, putClientState } from '@/api/queries/app';
import { useComputeInfo, usePresets, usePresetActions } from '@/api/queries/models';
import type { AttentionSite, ModelInfo, Options, ParamField, Postprocess } from '@/api/types';
import { errorView } from '@/components/errors';
import { useI18n } from '@/i18n';
import { usePreferencesStore } from '@/stores/preferences';
import { AppButton, ExpansionPanel, IconButton, SelectField, Switch, TextArea, TextField, icons, useSnackbar } from '@/ui';
import ModelPicker from '@/components/ModelPicker.vue';

/**
 * Everything a run takes, except the images: the model and what stops it, the device and backend,
 * the model's parameters, the tag output and the advanced switches, with presets over all of it.
 * ``modelValue`` is the ``Options`` the server takes (``null`` where a default applies); the model's
 * parameters and the tag post-processing are kept here and merged into it on every change.
 */
const props = defineProps<{ model: ModelInfo | undefined; disabled?: boolean }>();
const model = defineModel<Options>({ required: true });
const emit = defineEmits<{ change: [] }>();
const { t, tOr } = useI18n();
const prefs = usePreferencesStore();
const snackbar = useSnackbar();
const compute = useComputeInfo();
const presets = usePresets();
const actions = usePresetActions();
const profile = computed(() => props.model);
const devices = computed(() => [
  { value: 'auto', label: t('inspect.auto') },
  ...(compute.data.value?.devices ?? [{ id: 'cpu', name: 'CPU' }]).map((d) => ({ value: d.id, label: `${d.id} · ${d.name}` })),
]);
const valueLabel = (v: string) => tOr(`values.${v}`, v);
const native = computed(() => !!profile.value?.weight_modes.includes('torch_blocks') && profile.value?.mode === 'tags');
const caption = computed(() => profile.value?.mode === 'caption');
const attentionEnabled = computed(() => caption.value || (native.value && (model.value.backend === 'torch' || (model.value.backend === 'auto' && !!model.value.weight_budget_mb))));
const attentionModes = computed(() => {
  const d = model.value.device === 'auto' ? compute.data.value?.devices[1]?.id || 'cpu' : model.value.device;
  return (compute.data.value?.device_attention[d] || ['auto']).filter((a) => profile.value?.attention_modes.includes(a));
});
const effectiveBackend = computed(() => (native.value && model.value.backend === 'auto' && model.value.weight_budget_mb ? 'torch' : model.value.backend));
watch(attentionModes, (modes) => {
  if (!modes.includes(model.value.attention ?? '')) model.value.attention = null;
});

type Param = string | number | boolean;
const defaults = () => ({ additionalTags: [] as string[], excludeTags: [] as string[], replaceUnderscore: true, replaceUnderscoreExcludes: [] as string[], escapeTags: false, deduplicate: true, includeConfidence: false, separator: ', ', prefix: '', suffix: '' });
const params = reactive<Record<string, Param>>({});
const post = reactive<ReturnType<typeof defaults>>(defaults());
const rules = ref<(AttentionSite & { path: string })[]>([]);
const TAG_LISTS = ['additionalTags', 'excludeTags', 'replaceUnderscoreExcludes'] as const;
const TAG_FLAGS = ['escapeTags', 'deduplicate', 'includeConfidence', 'replaceUnderscore'] as const;
/** A tag list as the text area shows it: one tag per line. */
const lines = (key: (typeof TAG_LISTS)[number]) => post[key].join('\n');
const setLines = (key: (typeof TAG_LISTS)[number], text: string) => (post[key] = text.split('\n').map((x) => x.trim()).filter(Boolean));

/** The run's options as the server takes them, from the fields above. */
function build(): Options {
  return {
    ...model.value,
    params: { ...params },
    attention: attentionEnabled.value ? model.value.attention ?? null : null,
    postprocess: { ...post } as Postprocess,
    attention_sites: attentionEnabled.value ? Object.fromEntries(rules.value.filter((r) => r.path).map(({ path, ...rule }) => [path, rule])) : {},
  } as Options;
}
/** Fill the fields from saved options (a preset, an earlier run), model included. */
let pendingParams: Record<string, Param> | null = null;
function fill(o: Partial<Options>) {
  const m = o.model ?? model.value.model;
  const sameModel = m === profile.value?.id;
  model.value = { ...model.value, ...o, model: m } as Options;
  const base = Object.fromEntries((sameModel ? profile.value?.params ?? [] : []).map((p) => [p.name, p.default as Param]));
  Object.assign(params, base, o.params ?? {});
  if (!sameModel) pendingParams = { ...(o.params ?? {}) } as Record<string, Param>;
  Object.assign(post, defaults(), o.postprocess ?? {});
  rules.value = Object.entries(o.attention_sites ?? {}).map(([path, rule]) => ({ path, ...(rule as object) } as (typeof rules.value)[number]));
  emit('change');
}
defineExpose({ fill });
watch([params, post, rules], () => emit('change'), { deep: true });

// A new model: its backend, attention and budget start over; its parameters take their defaults.
watch(
  () => model.value.model,
  async (id, old) => {
    if (id === old) return;
    prefs.prefs.inspectModel = id;
    model.value = { ...model.value, backend: 'auto', attention: null, weight_budget_mb: null, dtype: 'auto' };
    const spec = profile.value;
    Object.assign(params, Object.fromEntries((spec?.params ?? []).map((p) => [p.name, p.default as Param])), pendingParams ?? {});
    pendingParams = null;
    const saved = prefs.prefs.inspectLanguage;
    model.value.language = saved && spec?.languages.includes(saved) ? saved : (spec?.languages[0] ?? 'en');
    await loadDefault();
  },
  { immediate: true },
);
watch(
  () => model.value.language,
  (l) => (prefs.prefs.inspectLanguage = l),
);

// Presets: saved option sets; one may be the default for a model (client state on the server).
const preset = ref('');
const common = ref(false);
const defaultName = ref('');
const available = computed(() => Object.keys(presets.data.value ?? {}).filter((name) => !presets.data.value?.[name]?.model || presets.data.value[name].model === model.value.model));
const commonOptions = (): Partial<Options> => {
  const o = build();
  return { device: o.device, batch_size: o.batch_size, timeout: o.timeout, priority: o.priority, oom_retry: o.oom_retry, oom_fallback: o.oom_fallback, postprocess: o.postprocess, raw: o.raw };
};
async function loadDefault() {
  const id = model.value.model;
  const name = await getClientState<string>(`preset-default-${id}`).catch(() => null);
  if (id !== model.value.model) return;
  defaultName.value = name || '';
  if (name && available.value.includes(name)) {
    preset.value = name;
    applyPreset();
  }
}
function applyPreset() {
  const o = presets.data.value?.[preset.value];
  if (o) fill(o.model ? o : { ...build(), ...o });
}
async function setDefault() {
  const id = model.value.model;
  const next = defaultName.value === preset.value ? '' : preset.value;
  await putClientState(`preset-default-${id}`, next).catch(() => undefined);
  defaultName.value = next;
}
const onError = (e: unknown) => snackbar.error(errorView(e, t, (_k, f) => f).message);
function save() {
  actions.save.mutate({ name: preset.value, options: common.value ? commonOptions() : (build() as Record<string, unknown>) }, { onSuccess: () => snackbar.show(t('inspect.save') + ' · ' + preset.value), onError });
}
function removePreset() {
  actions.remove.mutate(preset.value, { onSuccess: () => (preset.value = ''), onError });
}
/** ``oom_retry`` is a three-way switch: the server's default, on, or off. */
const retry = computed({
  get: () => (model.value.oom_retry == null ? 'null' : String(model.value.oom_retry)),
  set: (v: string) => (model.value.oom_retry = v === 'null' ? null : v === 'true'),
});
</script>

<template>
  <div class="options">
    <ModelPicker v-model="model.model" :backend="effectiveBackend" :disabled="disabled" />
    <div v-if="model.model" class="row">
      <SelectField v-model="model.device" :label="t('inspect.device')" :options="devices" :disabled="disabled" />
      <SelectField v-if="native" v-model="model.backend" :label="t('inspect.backend')" :options="['auto', 'onnx', 'torch'].map((v) => ({ value: v, label: t(`inspect.backends.${v}`) }))" :disabled="disabled" />
      <SelectField v-if="attentionEnabled" v-model="model.attention" :label="t('inspect.attention')" :options="[{ value: '', label: t('inspect.modelDefault') }, ...attentionModes.map((a) => ({ value: a, label: valueLabel(a) }))]" :disabled="disabled" />
    </div>
    <div class="row">
      <SelectField v-model="model.dtype" :label="t('inspect.precision')" :options="['auto', 'float32', ...(caption ? ['float16', 'bfloat16'] : [])].map((v) => ({ value: v, label: t(`inspect.precisions.${v}`) }))" :disabled="disabled" />
      <TextField v-if="profile && profile.weight_modes.length > 1" v-model="model.weight_budget_mb" type="number" :min="1" :label="t('inspect.budget')" :supporting-text="t('inspect.resident')" :disabled="disabled" />
      <TextField v-model="model.batch_size" type="number" :min="1" :max="64" :label="t('inspect.batch')" :disabled="disabled" />
    </div>
    <Switch v-model="model.oom_fallback" :label="t('inspect.fallback')" :disabled="disabled" />
    <template v-if="profile?.prompt">
      <TextArea v-model="model.prompt" :rows="3" :label="t('inspect.prompt')" :placeholder="t('inspect.defaultPrompt')" :disabled="disabled" />
      <div class="row">
        <SelectField v-model="model.language" :label="t('inspect.outputLanguage')" :options="(profile.languages ?? []).map((l) => ({ value: l, label: valueLabel(l) }))" :disabled="disabled" />
        <TextField v-if="caption" v-model="model.seed" type="number" :label="t('inspect.seed')" :placeholder="t('inspect.auto')" :disabled="disabled" />
      </div>
    </template>
    <div class="row">
      <TextField v-model="post.prefix" :label="t('inspect.prefix')" :disabled="disabled" />
      <TextField v-model="post.suffix" :label="t('inspect.suffix')" :disabled="disabled" />
    </div>

    <ExpansionPanel v-if="profile?.params.length" :label="t('inspect.parameters')" :supporting-text="`${Object.keys(params).length}`" :disabled="disabled">
      <div class="grid">
        <template v-for="p in profile.params as ParamField[]" :key="p.name">
          <SelectField v-if="p.choices?.length" v-model="params[p.name] as string" :label="p.label" :options="p.choices.map((c) => ({ value: c, label: tOr(`params.${c}`, c) }))" />
          <Switch v-else-if="p.type === 'boolean'" v-model="params[p.name] as boolean" :label="p.label" />
          <TextField v-else v-model="params[p.name] as number" type="number" :min="p.min" :max="p.max" :step="p.step" :label="p.label" :supporting-text="p.default !== undefined ? `${t('inspect.defaultValue')}: ${p.default}` : ''" />
        </template>
      </div>
    </ExpansionPanel>

    <ExpansionPanel v-if="profile?.mode === 'tags'" :label="t('inspect.tagOutput')" :disabled="disabled">
      <div class="grid">
        <TextArea v-for="k in TAG_LISTS" :key="k" :model-value="lines(k)" :rows="3" :label="t(`inspect.${k}`)" :show-count="false" @update:model-value="(v) => setLines(k, String(v))" />
        <TextField v-model="post.separator" :label="t('inspect.separator')" />
        <Switch v-for="k in TAG_FLAGS" :key="k" v-model="post[k]" :label="t(`inspect.${k}`)" />
      </div>
    </ExpansionPanel>

    <ExpansionPanel :label="t('inspect.advanced')" :disabled="disabled">
      <div class="grid">
        <TextField v-model="model.priority" type="number" :label="t('inspect.priority')" />
        <TextField v-model="model.timeout" type="number" :min="0.01" :step="'any'" :label="t('inspect.timeout')" :placeholder="t('inspect.auto')" />
        <SelectField v-model="retry" :label="t('inspect.sameDevice')" :options="[{ value: 'null', label: t('inspect.auto') }, { value: 'true', label: t('inspect.enabled') }, { value: 'false', label: t('inspect.disabled') }]" />
        <Switch v-model="model.raw" :label="t('inspect.raw')" />
        <template v-if="caption">
          <Switch v-model="model.cuda_graphs" :label="t('inspect.graphs')" />
          <Switch v-model="model.compile" :label="t('inspect.compileModel')" />
          <Switch v-model="model.static_cache" :label="t('inspect.staticCache')" />
        </template>
        <template v-if="attentionEnabled && profile?.attention_modes.includes('fast')">
          <Switch v-model="model.attention_strict" :label="t('inspect.strict')" />
          <Switch v-model="model.attention_self_test" :label="t('inspect.selfTest')" />
        </template>
      </div>
      <template v-if="attentionEnabled && profile?.attention_modes.includes('fast')">
        <h3 class="type-title-small">{{ t('inspect.sites') }}</h3>
        <div v-for="(rule, i) in rules" :key="i" class="row site">
          <TextField v-model="rule.path" :label="t('inspect.modulePath')" placeholder="blocks.*" class="grow" />
          <SelectField v-model="rule.backend" :label="t('inspect.attention')" :options="['sdpa', 'fast', 'xformers', 'sageattention'].map((v) => ({ value: v, label: v }))" />
          <Switch v-model="rule.approximate" :label="t('inspect.approximate')" />
          <Switch v-model="rule.backward" :label="t('inspect.backward')" />
          <IconButton :icon="icons.Trash2" :label="t('inspect.remove')" @click="rules.splice(i, 1)" />
        </div>
        <AppButton variant="text" :icon="icons.Plus" @click="rules.push({ path: '', backend: 'sdpa', approximate: false, backward: false })">{{ t('inspect.addRule') }}</AppButton>
      </template>
    </ExpansionPanel>

    <ExpansionPanel :label="t('inspect.presets')" :supporting-text="preset || defaultName" :disabled="disabled">
      <div class="block">
        <TextField v-model="preset" :label="t('inspect.presetName')" :placeholder="t('common.name')" />
        <Switch v-model="common" :label="t('inspect.commonPreset')" inline class="common" />
        <div class="preset-actions">
          <AppButton variant="tonal" :icon="icons.Save" :disabled="!preset" @click="save">{{ t('inspect.save') }}</AppButton>
          <AppButton variant="outlined" :icon="icons.Play" :disabled="!presets.data.value?.[preset]" @click="applyPreset">{{ t('inspect.apply') }}</AppButton>
          <AppButton variant="text" :disabled="!available.includes(preset)" @click="setDefault">{{ t(defaultName === preset ? 'inspect.unsetDefault' : 'inspect.makeDefault') }}</AppButton>
          <IconButton :icon="icons.Trash2" :label="t('inspect.remove')" :disabled="!presets.data.value?.[preset]" @click="removePreset" />
        </div>
      </div>
    </ExpansionPanel>
  </div>
</template>

<style scoped>
.options { display: flex; flex-direction: column; gap: var(--app-space-3); min-width: 0; }
.row { display: flex; flex-wrap: wrap; gap: var(--app-space-3); align-items: flex-start; }
.row > * { flex: 1 1 200px; min-width: 0; }
.row.wrap > * { flex: 0 0 auto; }
.block { display: flex; flex-direction: column; gap: var(--app-space-3); padding-top: var(--app-space-1); }
.common { align-self: flex-start; }
.preset-actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2); }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: var(--app-space-3); align-items: start; }
.site { align-items: center; }
.grow { flex: 2 1 240px; }
h3 { margin: var(--app-space-2) 0 0; }
</style>
