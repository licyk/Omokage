<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue';
import { fetchOutputRequest, useOutput, useOutputActions } from '@/api/queries/outputs';
import type { ModelInfo, Options } from '@/api/types';
import { useI18n } from '@/i18n';
import { AppButton, Switch, TextArea, TextField, icons } from '@/ui';

/**
 * Re-format an output's tags from the scores the model produced (the post-processing again with
 * other thresholds and lists), as a preview or saved as a new candidate. A caption has only the
 * prefix, suffix and separator to change.
 */
const props = defineProps<{ run: string; item: number; model: ModelInfo | undefined }>();
const emit = defineEmits<{ saved: [] }>();
const { t } = useI18n();
const detail = useOutput(computed(() => [props.run, props.item]));
const actions = useOutputActions();
const raw = computed(() => !!detail.data.value?.raw && Array.isArray((detail.data.value.raw as { tags?: unknown[] }).tags));
const params = reactive<Record<string, string | number | boolean>>({});
const post = reactive({ prefix: '', suffix: '', separator: ', ' });
const exclude = ref('');
const confidence = ref(false);
const text = ref('');
const saved = ref(false);
onMounted(async () => {
  const request = await fetchOutputRequest(props.run, props.item);
  const options = request.options as Options;
  Object.assign(params, options.params ?? {});
  const p = (options.postprocess ?? {}) as Record<string, unknown>;
  Object.assign(post, { prefix: p.prefix ?? '', suffix: p.suffix ?? '', separator: p.separator ?? ', ' });
  exclude.value = ((p.excludeTags as string[] | undefined) ?? []).join('\n');
  confidence.value = !!p.includeConfidence;
});
const sdTags = computed(() => props.model?.engine === 'sd-tags');
async function apply(save: boolean) {
  const postprocess: Record<string, unknown> = { ...post };
  if (!sdTags.value) postprocess.includeConfidence = confidence.value;
  if (raw.value) postprocess.excludeTags = exclude.value.split('\n').map((x) => x.trim()).filter(Boolean);
  const result = await actions.refilter.mutateAsync({ run: props.run, item: props.item, body: { params: raw.value ? params : {}, postprocess, save } });
  text.value = result.text;
  saved.value = save;
  if (save) emit('saved');
}
</script>

<template>
  <div class="refilter">
    <template v-if="raw">
      <div class="grid">
        <TextField v-for="p in model?.params ?? []" :key="p.name" v-model="params[p.name] as number" type="number" :min="p.min" :max="p.max" :step="p.step" :label="p.label" />
      </div>
      <TextArea v-model="exclude" :rows="3" :label="t('inspect.excludeTags')" :show-count="false" />
    </template>
    <p v-else class="type-body-small muted">{{ t('history.formatOnly') }}</p>
    <div class="grid">
      <TextField v-model="post.prefix" :label="t('inspect.prefix')" />
      <TextField v-model="post.suffix" :label="t('inspect.suffix')" />
      <TextField v-model="post.separator" :label="t('inspect.separator')" />
      <Switch v-if="!sdTags" v-model="confidence" :label="t('inspect.includeConfidence')" />
    </div>
    <div class="row">
      <AppButton variant="text" :icon="icons.Eye" :disabled="actions.refilter.isPending.value" @click="apply(false)">{{ t('history.previewFilter') }}</AppButton>
      <AppButton variant="tonal" :icon="icons.Save" :disabled="actions.refilter.isPending.value" @click="apply(true)">{{ t('history.saveCandidate') }}</AppButton>
      <span v-if="saved" class="type-body-small muted">{{ t('common.save') }} ✓</span>
    </div>
    <p v-if="text" class="type-body-medium text">{{ text }}</p>
  </div>
</template>

<style scoped>
.refilter { display: flex; flex-direction: column; gap: var(--app-space-2); padding: var(--app-space-3); border-radius: var(--md-sys-shape-corner-medium); background: var(--md-sys-color-surface-container-high); min-width: 0; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: var(--app-space-2); }
.row { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2); }
.text { margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.muted { margin: 0; color: var(--md-sys-color-on-surface-variant); }
</style>
