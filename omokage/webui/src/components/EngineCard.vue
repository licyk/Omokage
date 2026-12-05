<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { api, unwrap } from '@/api/client';
import { useComputeInfo, useEngineActions, useModels } from '@/api/queries/models';
import type { EngineStatus } from '@/api/types';
import EngineDefaults from '@/components/EngineDefaults.vue';
import { errorView } from '@/components/errors';
import { useI18n } from '@/i18n';
import { AppButton, Badge, ExpansionPanel, SelectField, Surface, Switch, TextArea, icons, useSnackbar } from '@/ui';

/**
 * An engine, in the groups its settings fall into: whether it runs here at all (enabled, host), how it
 * computes (the attention its models default to), what it is licensed under, the options its models
 * start from, and the operations it offers. Each group is a panel of its own, so a card is a short
 * list of headings rather than a wall of controls.
 */
const props = defineProps<{ engine: EngineStatus; policy: Record<string, unknown> | null; hosts: string[] }>();
const { t, tOr } = useI18n();
const snackbar = useSnackbar();
const { configure } = useEngineActions();
const models = useModels();
const compute = useComputeInfo();
const onError = (e: unknown) => snackbar.error(errorView(e, t, (_k, f) => f).message);
const enabled = computed(() => props.engine.enabled);
const host = computed(() => (props.policy?.host as string | null | undefined) ?? null);
const attention = computed(() => (props.policy?.attention as string | null | undefined) ?? '');
const attentionOptions = computed(() => [
  { value: '', label: t('inspect.auto') },
  ...(compute.data.value?.attention ?? ['auto', 'eager', 'sdpa']).map((a) => ({ value: a, label: tOr(`values.${a}`, a) })),
]);
const defaults = computed<Record<string, unknown>>({
  get: () => (props.policy?.defaults as Record<string, unknown> | undefined) ?? {},
  set: (value) => patch({ defaults: value }),
});
const accepted = computed(() => (props.policy?.accepted_licence as string | null | undefined) ?? null);
const variants = computed(() => (props.policy?.accepted_variants as Record<string, string> | undefined) ?? {});
const operations = computed(() => (Array.isArray(props.engine.operations) ? props.engine.operations : Object.keys(props.engine.operations ?? {})));
/** The licences to accept: the engine's own, and each variant's. */
const licences = computed(() => [
  ...(props.engine.licence_key ? [{ id: '', key: props.engine.licence_key, text: props.engine.licence_text ?? '', accepted: accepted.value === props.engine.licence_key }] : []),
  ...Object.entries(props.engine.variant_licences ?? {}).map(([id, lic]) => ({ id, key: lic.key, text: lic.text ?? '', accepted: variants.value[id] === lic.key })),
]);
const choices = computed(() => (models.data.value ?? []).filter((m) => m.engine === props.engine.id));
const opsModel = ref('');
const op = ref('');
const payload = ref('{}');
const out = ref<unknown>();
const running = ref(false);
// Each group of settings opens on its own. Whether the engine runs at all starts open, since it is
// the one usually reached for; the rest stay folded, so a card reads as a list of headings.
const runningOpen = ref(true);
const computeOpen = ref(false);
const licenceOpen = ref(false);
const defaultsOpen = ref(false);
const operationsOpen = ref(false);
const hostOptions = computed(() => [{ value: '', label: t('inspect.auto') }, ...props.hosts.map((h) => ({ value: h, label: h }))]);
const patch = (p: Record<string, unknown>) => configure.mutate({ id: props.engine.id, patch: p }, { onError });
watch(
  choices,
  (rows) => {
    if (!rows.some((m) => m.id === opsModel.value)) opsModel.value = rows[0]?.id ?? '';
  },
  { immediate: true },
);

async function run() {
  running.value = true;
  try {
    out.value = await unwrap<Record<string, unknown>>(
      api.POST('/api/v1/models/{model_id}/ops/{name}', { params: { path: { model_id: opsModel.value, name: op.value } }, body: { payload: JSON.parse(payload.value), options: { timeout: null } } as never }),
    );
  } catch (e) {
    onError(e);
  } finally {
    running.value = false;
  }
}
</script>

<template>
  <Surface :level="1" shape="large" class="engine">
    <div class="head">
      <div class="titles">
        <span class="type-title-medium">{{ engine.id }}</span>
        <span class="type-body-small muted">{{ engine.version }}<template v-if="engine.compatible"> · {{ t('engines.compatible') }}</template></span>
      </div>
      <Badge v-if="!engine.compatible" :value="t('engines.unavailable')" tone="error" />
      <Badge v-else-if="!enabled" :value="t('inspect.disabled')" tone="warning" />
      <Badge v-else :value="t('inspect.enabled')" tone="primary" />
    </div>
    <!-- Whether and where it runs. -->
    <ExpansionPanel v-model:open="runningOpen" :label="t('engines.running')" :supporting-text="enabled ? t('inspect.enabled') : t('inspect.disabled')" :icon="icons.Play">
      <div class="row">
        <Switch :model-value="enabled" :label="t('inspect.enabled')" class="toggle" @update:model-value="patch({ enabled: $event })" />
        <SelectField :model-value="host ?? ''" :label="t('engines.host')" :options="hostOptions" @update:model-value="patch({ host: $event || null, remote: null })" />
      </div>
    </ExpansionPanel>
    <!-- How it computes. -->
    <ExpansionPanel v-model:open="computeOpen" :label="t('engines.compute')" :supporting-text="tOr(`values.${attention || 'auto'}`, t('inspect.auto'))" :icon="icons.Cpu">
      <div class="row">
        <SelectField
          :model-value="attention"
          :label="t('engines.attention')"
          :options="attentionOptions"
          :supporting-text="t('engines.attentionHint')"
          @update:model-value="patch({ attention: $event || null })"
        />
      </div>
    </ExpansionPanel>
    <ExpansionPanel v-if="licences.length" v-model:open="licenceOpen" :label="t('engines.licence')" :icon="icons.ShieldCheck" :supporting-text="t('engines.licencePending', { n: licences.filter((l) => !l.accepted).length })">
      <div v-for="lic in licences" :key="lic.id || lic.key" class="block">
        <span class="type-title-small">{{ lic.id ? `${lic.id} · ${lic.key}` : lic.key }}</span>
        <p class="type-body-small muted">{{ lic.text }}</p>
        <AppButton
          variant="tonal"
          :disabled="lic.accepted"
          @click="lic.id ? patch({ accepted_variants: { ...variants, [lic.id]: lic.key } }) : patch({ accepted_licence: lic.key })"
        >
          {{ lic.accepted ? t('engines.accepted') : t('inspect.accept') }}
        </AppButton>
      </div>
    </ExpansionPanel>
    <ExpansionPanel v-model:open="defaultsOpen" :label="t('engines.defaults')" :supporting-text="t('engines.defaultsHint')" :icon="icons.SlidersHorizontal">
      <EngineDefaults v-model="defaults" />
    </ExpansionPanel>
    <ExpansionPanel v-if="operations.length" v-model:open="operationsOpen" :label="t('engines.operations')" :icon="icons.Hammer" :supporting-text="t('engines.operationsCount', { n: operations.length })">
      <div class="block">
        <div class="row">
          <SelectField v-model="op" :label="t('engines.operation')" :options="operations.map((o) => ({ value: o, label: o }))" />
          <SelectField v-model="opsModel" :label="t('inspect.model')" :options="choices.map((m) => ({ value: m.id, label: m.title }))" />
        </div>
        <TextArea v-model="payload" :rows="3" :show-count="false" />
        <div class="row">
          <AppButton :disabled="!op || !opsModel || running" @click="run">{{ t('engines.execute') }}</AppButton>
        </div>
        <pre v-if="out !== undefined" class="type-body-small out">{{ JSON.stringify(out, null, 2) }}</pre>
      </div>
    </ExpansionPanel>
  </Surface>
</template>

<style scoped>
.engine { display: flex; flex-direction: column; gap: var(--app-space-3); padding: var(--app-space-4) var(--app-space-6); min-width: 0; }
.head { display: flex; align-items: center; gap: var(--app-space-2); flex-wrap: wrap; }
.titles { display: flex; flex-direction: column; flex: 1; min-width: 0; }
.titles > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.row { display: flex; flex-wrap: wrap; gap: var(--app-space-3); align-items: flex-start; }
.row > * { flex: 1 1 240px; min-width: 0; }
.row > .toggle { flex: 0 0 auto; align-self: center; }
.block { display: flex; flex-direction: column; gap: var(--app-space-2); }
.block p { margin: 0; }
.muted { color: var(--md-sys-color-on-surface-variant); }
.out { margin: 0; padding: var(--app-space-2); border-radius: var(--md-sys-shape-corner-small); background: var(--md-sys-color-surface-container-high); max-height: 240px; overflow: auto; }
</style>
