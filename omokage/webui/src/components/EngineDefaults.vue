<script setup lang="ts">
import { computed, ref } from 'vue';
import { useI18n } from '@/i18n';
import { ExpansionPanel, SelectField, TextField } from '@/ui';

/**
 * An engine's default run options, as the fields they are: each one set or left alone, rather than a
 * JSON object to type. The options are the run's own (``Options``), so what the engine defaults to is
 * read and written the same way the inspect page's settings are.
 *
 * They are grouped by what they decide — where it runs, how it computes, how a batch is fed, how it
 * waits — so the list is a few short groups rather than nineteen fields in one column.
 *
 * A key the list does not know is kept as it is: an engine may default an option this page has no
 * field for, and saving the others must not drop it.
 */
type Kind = 'text' | 'number' | 'enum' | 'flag';
interface Field {
  key: string;
  kind: Kind;
  options?: string[];
}
/** One group of options, named and folded: the group a field decides what happens to. */
interface Group {
  id: string;
  fields: Field[];
}
const GROUPS: Group[] = [
  {
    id: 'target',
    fields: [
      { key: 'model', kind: 'text' },
      { key: 'device', kind: 'text' },
      { key: 'dtype', kind: 'enum', options: ['auto', 'float32', 'float16', 'bfloat16'] },
      { key: 'backend', kind: 'enum', options: ['auto', 'onnx', 'torch'] },
    ],
  },
  {
    id: 'compute',
    fields: [
      { key: 'attention', kind: 'text' },
      { key: 'compile', kind: 'flag' },
      { key: 'cuda_graphs', kind: 'flag' },
      { key: 'static_cache', kind: 'flag' },
      { key: 'attention_strict', kind: 'flag' },
      { key: 'attention_self_test', kind: 'flag' },
    ],
  },
  {
    id: 'batch',
    fields: [
      { key: 'batch_size', kind: 'number' },
      { key: 'weight_budget_mb', kind: 'number' },
      { key: 'seed', kind: 'number' },
      { key: 'prompt', kind: 'text' },
      { key: 'raw', kind: 'flag' },
    ],
  },
  {
    id: 'waiting',
    fields: [
      { key: 'timeout', kind: 'number' },
      { key: 'priority', kind: 'number' },
      { key: 'oom_retry', kind: 'flag' },
      { key: 'oom_fallback', kind: 'flag' },
    ],
  },
];
const FIELDS = GROUPS.flatMap((group) => group.fields);
const props = defineProps<{ modelValue: Record<string, unknown>; disabled?: boolean }>();
const emit = defineEmits<{ 'update:modelValue': [Record<string, unknown>] }>();
const { t, tOr } = useI18n();
const known = new Set(FIELDS.map((f) => f.key));
const extra = computed(() => Object.fromEntries(Object.entries(props.modelValue).filter(([k]) => !known.has(k))));
/** Whether a field is set here, which is what a group's heading reports. */
const isSet = (key: string) => {
  const v = props.modelValue[key];
  return v !== undefined && v !== null && v !== '';
};
const setIn = (group: Group) => group.fields.filter((f) => isSet(f.key)).length;

// A group opens when it holds something, so what an engine already defaults to is what is seen.
const open = ref(Object.fromEntries(GROUPS.map((g) => [g.id, setIn(g) > 0])));

const value = (key: string) => props.modelValue[key];
const text = (key: string) => (value(key) === undefined || value(key) === null ? '' : String(value(key)));
const flag = (key: string) => (value(key) === undefined || value(key) === null ? '' : String(value(key)));
const set = (key: string, next: unknown) => {
  const copy = { ...props.modelValue };
  if (next === '' || next === undefined || next === null) delete copy[key];
  else copy[key] = next;
  emit('update:modelValue', copy);
};
const setText = (key: string, raw: string) => set(key, raw === '' ? '' : raw);
const setNumber = (key: string, raw: string) => set(key, raw === '' || Number.isNaN(Number(raw)) ? '' : Number(raw));
const setFlag = (key: string, raw: string) => set(key, raw === '' ? '' : raw === 'true');
</script>

<template>
  <div class="groups">
    <ExpansionPanel
      v-for="group in GROUPS"
      :key="group.id"
      v-model:open="open[group.id]"
      :label="t(`engines.groups.${group.id}`)"
      :supporting-text="setIn(group) ? t('engines.setCount', { n: setIn(group) }) : t('common.auto')"
    >
      <div class="defaults">
    <template v-for="f in group.fields" :key="f.key">
      <SelectField
        v-if="f.kind === 'enum'"
        :model-value="text(f.key)"
        :label="tOr(`inspect.${f.key}`, f.key)"
        :options="[{ value: '', label: t('common.auto') }, ...(f.options ?? []).map((v) => ({ value: v, label: tOr(`values.${v}`, v) }))]"
        :disabled="disabled"
        @update:model-value="(v) => setText(f.key, String(v))"
      />
      <SelectField
        v-else-if="f.kind === 'flag'"
        :model-value="flag(f.key)"
        :label="tOr(`inspect.${f.key}`, f.key)"
        :options="[
          { value: '', label: t('common.auto') },
          { value: 'true', label: t('inspect.enabled') },
          { value: 'false', label: t('inspect.disabled') },
        ]"
        :disabled="disabled"
        @update:model-value="(v) => setFlag(f.key, String(v))"
      />
      <TextField
        v-else-if="f.kind === 'number'"
        :model-value="text(f.key)"
        type="number"
        :label="tOr(`inspect.${f.key}`, f.key)"
        :placeholder="t('common.auto')"
        :disabled="disabled"
        @update:model-value="(v) => setNumber(f.key, String(v))"
      />
      <TextField
        v-else
        :model-value="text(f.key)"
        :label="tOr(`inspect.${f.key}`, f.key)"
        :placeholder="t('common.auto')"
        :disabled="disabled"
        @update:model-value="(v) => setText(f.key, String(v))"
      />
    </template>
      </div>
    </ExpansionPanel>
    <p v-if="Object.keys(extra).length" class="type-body-small muted extra">{{ t('engines.defaultsKept', { keys: Object.keys(extra).join(', ') }) }}</p>
  </div>
</template>

<style scoped>
.groups { display: flex; flex-direction: column; gap: var(--app-space-1); min-width: 0; }
.defaults { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(200px, 100%), 1fr)); gap: var(--app-space-3); align-items: start; }
.extra { margin: 0; }
.muted { color: var(--md-sys-color-on-surface-variant); }
</style>
