<script setup lang="ts">
import { computed, watch } from 'vue';
import { useReleaseCompute, useRuntime } from '@/api/queries/models';
import type { LoadedModelInfo } from '@/api/types';
import { errorView } from '@/components/errors';
import { useI18n } from '@/i18n';
import { AppButton, AppCard, Badge, EmptyState, ProgressBar, SideSheet, TRANSITIONS, icons, staggerStyle, useSnackbar } from '@/ui';
import { formatBytes } from '@/format';

/**
 * The models in memory (or on a remote host): each with its device, how much of its weights is on
 * the device (a model that does not fit streams the rest from RAM as it runs) and Unload; Free
 * device memory (idle engines unload their models). Engines whose last request failed say why.
 */
const open = defineModel<boolean>('open', { default: false });
const { t } = useI18n();
const runtime = useRuntime();
const release = useReleaseCompute();
const snackbar = useSnackbar();
const models = computed(() => runtime.data.value?.resident ?? []);
const failed = computed(() => Object.entries(runtime.data.value?.last_errors ?? {}));
const onError = (e: unknown) => snackbar.error(errorView(e, t, (_k, f) => f).message);

// What is resident now, not what the last poll saw: the sheet is opened to answer that question.
watch(open, (value) => value && runtime.refetch());

/**
 * Where a model's weights are: all on its device, part of them (the rest streams from RAM), none
 * (moved to RAM as a whole), or ``null`` where sharing them out is not the engine's business (the
 * CPU, a remote host, an engine that does not report bytes).
 */
function residency(m: LoadedModelInfo) {
  if (m.device === 'cpu' || m.remote || !m.total_weight_bytes || m.resident_weight_bytes === undefined) return null;
  const share = m.resident_weight_bytes / m.total_weight_bytes;
  if (!m.resident_weight_bytes) return { share: 0, text: t('runtime.inRam'), held: 0 };
  if (share < 1) return { share, text: t('runtime.partly', { size: formatBytes(m.resident_weight_bytes) }), held: m.resident_weight_bytes };
  return { share: 1, text: t('runtime.whole'), held: m.resident_weight_bytes };
}

/** What the model weighs in all, whatever is held where. */
const total = (m: LoadedModelInfo) => formatBytes(m.total_weight_bytes ?? m.resident_weight_bytes ?? 0);

function free() {
  for (const slot of new Set(models.value.map((m) => m.slot))) release.mutate(slot, { onSuccess: () => snackbar.show(t('runtime.freed')), onError });
}
</script>

<template>
  <SideSheet v-model:open="open" :title="t('runtime.title')" :close-label="t('common.close')">
    <template #header-actions>
      <AppButton variant="text" :icon="icons.MemoryStick" :disabled="!models.length || release.isPending.value" @click="free">{{ t('runtime.free') }}</AppButton>
    </template>
    <EmptyState v-if="!models.length && !failed.length" :icon="icons.Cpu" :title="t('runtime.none')" />
    <TransitionGroup v-else :name="TRANSITIONS.list" tag="div" class="list">
      <AppCard v-for="(m, i) in models" :key="`${m.model}@${m.slot}`" variant="outlined" class="model" :style="staggerStyle(i)">
        <div class="head">
          <div class="titles">
            <span class="type-title-small">{{ m.model }}</span>
            <span class="type-body-small muted">{{ m.remote || m.slot }} · {{ m.dtype }} · {{ m.backend }}</span>
          </div>
          <Badge :value="m.busy ? t('runtime.busy') : t('runtime.idle')" :tone="m.busy ? 'primary' : 'neutral'" />
        </div>
        <template v-if="residency(m)">
          <ProgressBar :value="residency(m)?.share" :label="residency(m)?.text" />
          <span class="type-body-small muted">{{ residency(m)?.text }}</span>
          <span class="type-body-small muted">{{ t('runtime.deviceAndTotal', { device: formatBytes(residency(m)?.held ?? 0), total: total(m) }) }}</span>
        </template>
        <template v-else>
          <!-- Not placed on a device: what it occupies all the same. -->
          <span v-if="m.total_weight_bytes" class="type-body-small muted">{{ t('runtime.weights', { size: formatBytes(m.total_weight_bytes) }) }}</span>
        </template>
      </AppCard>
      <AppCard v-for="[engine, message] in failed" :key="`${engine}:error`" variant="outlined" class="model">
        <div class="head">
          <span class="type-title-small">{{ engine }}</span>
          <Badge :value="t('runtime.failed')" tone="error" />
        </div>
        <p class="type-body-small err">{{ message }}</p>
      </AppCard>
    </TransitionGroup>
  </SideSheet>
</template>

<style scoped>
.list { position: relative; display: flex; flex-direction: column; gap: var(--app-space-2); }
.model { display: flex; flex-direction: column; gap: var(--app-space-1); padding: var(--app-space-3); }
.head { display: flex; align-items: center; gap: var(--app-space-2); }
.titles { display: flex; flex-direction: column; flex: 1; min-width: 0; }
.titles > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.muted { color: var(--md-sys-color-on-surface-variant); }
.err { margin: 0; color: var(--md-sys-color-error); overflow-wrap: anywhere; }
</style>
