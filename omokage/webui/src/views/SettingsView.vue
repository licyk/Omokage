<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue';
import { useMeta, useSettings, useUpdateSettings } from '@/api/queries/app';
import { useComputeInfo, useComputeUsage, useReleaseCompute, useRuntime } from '@/api/queries/models';
import { useDoctor, useRemoteHosts, useStorageActions } from '@/api/queries/system';
import type { RemoteHostConfig, SettingsPatch, SettingsView } from '@/api/types';
import ErrorNotice from '@/components/ErrorNotice.vue';
import { useI18n } from '@/i18n';
import { formatBytes } from '@/format';
import { usePreferencesStore } from '@/stores/preferences';
import { AppButton, AxisPanes, Badge, DataList, FieldRow, PathField, SegmentedControl, SelectField, Skeleton, Surface, Switch, Tabs, TextArea, TextField, icons, useAxisDirection, useSnackbar } from '@/ui';

/**
 * The service's settings, one section at a time: general (language, access), compute (jobs, memory,
 * devices, acceleration), the training defaults, the download sources, the remote hosts, the
 * diagnostics (devices, memory, the doctor), the storage check, the appearance (theme, colour,
 * contrast, motion) and about (version, the component gallery).
 */
type Section = 'general' | 'compute' | 'training' | 'downloads' | 'remote' | 'diagnostics' | 'storage' | 'appearance' | 'about';
const SECTIONS: Section[] = ['general', 'compute', 'training', 'downloads', 'remote', 'diagnostics', 'storage', 'appearance', 'about'];
const { t, tOr, localeOptions } = useI18n();
const prefs = usePreferencesStore();
const settings = useSettings();
const update = useUpdateSettings();
const meta = useMeta();
const compute = useComputeInfo();
const runtime = useRuntime();
const snackbar = useSnackbar();
const section = ref<Section>('general');
const tabs = computed(() => SECTIONS.map((v) => ({ value: v, label: t(`settings.sections.${v}`) })));
const dir = useAxisDirection(section, () => SECTIONS);
const error = ref<unknown>(null);
const s = computed<SettingsView | undefined>(() => settings.data.value);
/** The training defaults, defaulted by the server, so the section always has its fields. */
const training = computed(() => s.value?.training);
const patch = (p: SettingsPatch) => update.mutate(p, { onSuccess: () => snackbar.show(t('settings.saved')), onError: (e) => (error.value = e) });
const locale = computed({ get: () => prefs.prefs.locale, set: (v) => (prefs.prefs.locale = v as 'auto') });

const vramModes = computed(() => ['auto', 'high', 'normal', 'low', 'none', 'shared'].map((v) => ({ value: v, label: t(`settings.vramModes.${v}`) })));
const hostStorage = computed(() => ['ram', 'auto', 'mmap'].map((v) => ({ value: v, label: t(`settings.hostStorage.${v}`) })));
const allocators = computed(() => [{ value: '', label: t('common.auto') }, ...['native', 'cudaMallocAsync'].map((v) => ({ value: v, label: v }))]);
const cpuAllocators = computed(() => ['system', 'tuned'].map((v) => ({ value: v, label: t(`settings.cpuAllocator.${v}`) })));
const cpuThreads = computed(() => ['off', 'cores'].map((v) => ({ value: v, label: t(`settings.cpuThreads.${v}`) })));
const FAST = ['tf32', 'fp16_accumulation', 'cudnn_benchmark', 'sdpa_reduced_precision'] as const;
const fastOn = (f: string) => (s.value?.fast ?? []).includes(f as never);
const toggleFast = (f: string, on: boolean) => patch({ fast: (on ? [...(s.value?.fast ?? []), f] : (s.value?.fast ?? []).filter((x) => x !== f)) as never });
const trainDevices = computed(() => [{ value: 'auto', label: t('inspect.auto') }, { value: 'cpu', label: 'CPU' }, ...(compute.data.value?.devices ?? []).filter((d) => d.id !== 'cpu').map((d) => ({ value: d.id, label: `${d.id} · ${d.name}` }))]);

// Downloads: the known sources as switches in the order they are tried, then one custom endpoint.
const KNOWN_SOURCES = ['huggingface', 'hf-mirror', 'modelscope'] as const;
const isKnown = (source: string) => (KNOWN_SOURCES as readonly string[]).includes(source);
const sourceOn = (name: string) => (s.value?.download_sources ?? []).includes(name);
const custom = ref('');
watch(
  s,
  (v) => v && (custom.value = (v.download_sources ?? []).find((x) => !isKnown(x)) ?? ''),
  { immediate: true },
);
/** The sources as the server takes them: the known ones in their fixed order, then the custom one. */
function setSources(chosen: string[], endpoint = custom.value.trim()) {
  patch({ download_sources: [...KNOWN_SOURCES.filter((x) => chosen.includes(x)), ...(endpoint ? [endpoint] : [])] });
}
function toggleSource(name: string, on: boolean) {
  const current = s.value?.download_sources ?? [];
  setSources(on ? [...current, name] : current.filter((x) => x !== name));
}

const hosts = useRemoteHosts();
const hostName = ref('');
const hostUrl = ref('');
const env = ref('');
const caFile = ref('');
const editingHost = ref('');
function editHost(name: string) {
  const host = s.value?.hosts?.[name];
  editingHost.value = name;
  hostName.value = name;
  hostUrl.value = host?.url ?? '';
  env.value = host?.token_env ?? '';
  caFile.value = host?.ca_file ?? '';
}
function saveHost(remove = false) {
  const next: Record<string, RemoteHostConfig> = { ...(s.value?.hosts ?? {}) };
  if (remove) delete next[hostName.value];
  else next[hostName.value] = { url: hostUrl.value, token_env: env.value || null, ca_file: caFile.value || null };
  patch({ hosts: next } as never);
  editingHost.value = '';
}

const doctor = useDoctor(section.value === 'diagnostics');
const usage = useComputeUsage(computed(() => section.value === 'diagnostics'));
const release = useReleaseCompute();
const releaseDevice = (device: string) => release.mutate(device, { onSuccess: () => snackbar.show(t('runtime.freed')), onError: (e) => (error.value = e) });

const storage = useStorageActions();
const oldPath = ref('');
const newPath = ref('');
const repair = ref<Awaited<ReturnType<typeof storage.check.mutateAsync>> | null>(null);
async function checkStorage(fix = false) {
  try {
    repair.value = await storage.check.mutateAsync({ old: oldPath.value, moved: newPath.value, fix });
  } catch (e) {
    error.value = e;
  }
}

const themes = computed(() => (['light', 'dark', 'system'] as const).map((v) => ({ value: v, label: t(`settings.themes.${v}`) })));
const motions = computed(() => (['system', 'reduced'] as const).map((v) => ({ value: v, label: t(`settings.motions.${v}`) })));
const theme = computed({ get: () => prefs.prefs.theme, set: (v) => (prefs.prefs.theme = v as 'system') });
const motion = computed({ get: () => prefs.prefs.motion, set: (v) => (prefs.prefs.motion = v as 'system') });
const contrast = computed({ get: () => String(prefs.prefs.contrast), set: (v) => (prefs.prefs.contrast = Number(v)) });
const contrastOptions = computed(() => [
  { value: '0', label: t('settings.contrastLevels.standard') },
  { value: '0.5', label: t('settings.contrastLevels.medium') },
  { value: '1', label: t('settings.contrastLevels.high') },
]);

const numbers = reactive<Record<string, number>>({});
watch(
  s,
  (v) => {
    if (!v) return;
    for (const k of ['inference_jobs', 'device_jobs', 'micro_batch', 'transfer_streams', 'working_mib', 'os_reserve_mib', 'reserve_mib', 'pinned_mib', 'ram_reserve_mib', 'vram_limit_mb', 'simulate_vram_mb'])
      numbers[k] = (v as unknown as Record<string, number>)[k] ?? 0;
  },
  { immediate: true },
);
/** How much runs at once: separate from what they may occupy. */
const PARALLEL_FIELDS: [key: string, label: string][] = [
  ['inference_jobs', 'settings.fields.inferenceJobs'],
  ['device_jobs', 'settings.fields.deviceJobs'],
  ['micro_batch', 'settings.fields.microBatch'],
  ['transfer_streams', 'settings.fields.transferStreams'],
];
/** How much memory a run may take, and how much stays out of its reach. */
const MEMORY_FIELDS: [key: string, label: string][] = [
  ['vram_limit_mb', 'settings.fields.vramLimit'],
  ['reserve_mib', 'settings.fields.reserve'],
  ['pinned_mib', 'settings.fields.pinned'],
  ['working_mib', 'settings.fields.working'],
  ['os_reserve_mib', 'settings.fields.osReserve'],
  ['ram_reserve_mib', 'settings.fields.ramReserve'],
];
</script>

<template>
  <div class="settings">
    <Tabs v-model="section" :tabs="tabs" />
    <ErrorNotice v-if="error || settings.error.value" :error="error || settings.error.value" dismissible @dismiss="error = null" />
    <div v-if="s" class="panes" :style="{ '--axis-dir': dir }">
      <AxisPanes :value="section" :order="SECTIONS">
        <Surface v-if="section === 'general'" key="general" :level="0" class="panel">
          <SelectField v-model="locale" :label="t('settings.language')" :options="localeOptions" />
          <h3 class="type-title-small">{{ t('settings.access') }}</h3>
          <p class="type-body-small muted">{{ t('settings.accessHint') }}</p>
          <TextArea
            :model-value="(s.allowed_origins ?? []).join('\n')"
            :rows="3"
            :label="t('settings.origins')"
            :show-count="false"
            @update:model-value="(v) => patch({ allowed_origins: String(v).split('\n').map((x) => x.trim()).filter(Boolean) })"
          />
        </Surface>

        <Surface v-else-if="section === 'compute'" key="compute" :level="0" class="panel">
          <section class="group">
            <h3 class="type-title-small">{{ t('settings.groups.parallel') }}</h3>
            <p class="type-body-small muted">{{ t('settings.groups.parallelHint') }}</p>
            <div class="grid">
              <TextField v-for="[k, label] in PARALLEL_FIELDS" :key="k" v-model="numbers[k]" type="number" :min="0" :label="t(label)" @change="patch({ [k]: numbers[k] } as never)" />
            </div>
          </section>
          <section class="group">
            <h3 class="type-title-small">{{ t('settings.groups.memory') }}</h3>
            <p class="type-body-small muted">{{ t('settings.groups.memoryHint') }}</p>
            <div class="grid">
              <SelectField :model-value="s.vram_mode" :label="t('settings.vramMode')" :options="vramModes" @update:model-value="patch({ vram_mode: $event })" />
              <SelectField :model-value="s.host_storage" :label="t('settings.hostStorageLabel')" :options="hostStorage" @update:model-value="patch({ host_storage: $event })" />
              <TextField v-for="[k, label] in MEMORY_FIELDS" :key="k" v-model="numbers[k]" type="number" :min="0" :label="t(label)" @change="patch({ [k]: numbers[k] } as never)" />
            </div>
            <div class="switches">
              <Switch :model-value="s.keep_host_copies" :label="t('settings.keepHostCopies')" :supporting-text="t('settings.keepHostCopiesHint')" @update:model-value="patch({ keep_host_copies: $event })" />
              <Switch :model-value="s.prefetch" :label="t('settings.prefetch')" :supporting-text="t('settings.prefetchHint')" @update:model-value="patch({ prefetch: $event })" />
            </div>
          </section>
          <section class="group">
            <h3 class="type-title-small">{{ t('settings.groups.processor') }}</h3>
            <div class="grid">
              <SelectField :model-value="s.cuda_allocator ?? ''" :label="t('settings.cudaAllocatorLabel')" :options="allocators" @update:model-value="patch({ cuda_allocator: ($event || null) as never })" />
              <SelectField :model-value="s.cpu_allocator" :label="t('settings.cpuAllocatorLabel')" :options="cpuAllocators" @update:model-value="patch({ cpu_allocator: $event })" />
              <SelectField :model-value="s.cpu_threads" :label="t('settings.cpuThreadsLabel')" :options="cpuThreads" @update:model-value="patch({ cpu_threads: $event })" />
            </div>
          </section>
          <section class="group">
            <h3 class="type-title-small">{{ t('settings.acceleration') }}</h3>
            <div class="chips">
              <Switch v-for="f in FAST" :key="f" :model-value="fastOn(f)" :label="t(`settings.fastFeatures.${f}`)" variant="chip" @update:model-value="(v) => toggleFast(f, v)" />
            </div>
          </section>
        </Surface>

        <Surface v-else-if="section === 'training'" key="training" :level="0" class="panel">
          <section class="group">
            <h3 class="type-title-small">{{ t('settings.groups.hardware') }}</h3>
            <div class="grid">
              <SelectField :model-value="training!.device" :label="t('inspect.device')" :options="trainDevices" @update:model-value="patch({ training: { device: $event } })" />
              <SelectField :model-value="training!.precision" :label="t('inspect.precision')" :options="['float32', 'bfloat16', 'float16'].map((v) => ({ value: v, label: v }))" @update:model-value="patch({ training: { precision: $event } })" />
              <SelectField :model-value="training!.memory" :label="t('experiments.memory')" :options="['normal', 'low', 'lowest'].map((v) => ({ value: v, label: t(`settings.trainMemory.${v}`) }))" @update:model-value="patch({ training: { memory: $event } })" />
              <SelectField :model-value="training!.attention" :label="t('inspect.attention')" :options="['auto', 'eager', 'sdpa'].map((v) => ({ value: v, label: tOr(`values.${v}`, v) }))" @update:model-value="patch({ training: { attention: $event } })" />
            </div>
          </section>
          <section class="group">
            <h3 class="type-title-small">{{ t('settings.groups.run') }}</h3>
            <div class="grid">
              <TextField :model-value="training!.batch_size" type="number" :min="1" :label="t('inspect.batch')" @change="patch({ training: { batch_size: Number($event) } })" />
              <TextField :model-value="training!.keep_checkpoints" type="number" :min="0" :label="t('experiments.keepCheckpoints')" @change="patch({ training: { keep_checkpoints: Number($event) } })" />
              <TextField :model-value="training!.checkpoint_interval" type="number" :min="1" :label="t('experiments.checkpointInterval')" @change="patch({ training: { checkpoint_interval: Number($event) } })" />
            </div>
            <Switch :model-value="training!.deterministic" :label="t('settings.deterministic')" :supporting-text="t('settings.deterministicHint')" @update:model-value="patch({ training: { deterministic: $event } })" />
          </section>
        </Surface>

        <Surface v-else-if="section === 'downloads'" key="downloads" :level="0" class="panel">
          <p class="type-body-medium muted">{{ t('settings.sourcesHint') }}</p>
          <div class="switches">
            <Switch v-for="name in KNOWN_SOURCES" :key="name" :model-value="sourceOn(name)" :label="t(`settings.sources.${name}`)" variant="chip" @update:model-value="(v) => toggleSource(name, v)" />
          </div>
          <FieldRow>
            <TextField v-model="custom" type="url" :label="t('settings.customSource')" :supporting-text="t('settings.customSourceHint')" @change="setSources(s?.download_sources ?? [])" />
            <template #end>
              <AppButton variant="tonal" :icon="icons.Save" @click="setSources(s?.download_sources ?? [])">{{ t('common.save') }}</AppButton>
            </template>
          </FieldRow>
          <p class="type-body-small muted">{{ t('settings.sourceOrder', { order: (s.download_sources ?? []).join(' → ') || '—' }) }}</p>
        </Surface>

        <Surface v-else-if="section === 'remote'" key="remote" :level="0" class="panel">
          <div v-for="(host, name) in s.hosts" :key="name" class="host">
            <div class="titles">
              <span class="type-title-small">{{ name }}</span>
              <span class="type-body-small muted">{{ host.url }}</span>
            </div>
            <Badge :value="hosts.data.value?.[name]?.online ? t('values.online') : t('values.offline')" :tone="hosts.data.value?.[name]?.online ? 'primary' : 'neutral'" />
            <p v-if="hosts.data.value?.[name]?.error" class="type-body-small err">{{ hosts.data.value?.[name]?.error }}</p>
            <AppButton variant="text" :icon="icons.Pencil" @click="editHost(String(name))">{{ t('common.edit') }}</AppButton>
          </div>
          <h3 class="type-title-small">{{ editingHost ? t('common.edit') : t('settings.addHost') }}</h3>
          <div class="row">
            <TextField v-model="hostName" :label="t('settings.hostName')" />
            <TextField v-model="hostUrl" type="url" :label="t('settings.hostUrl')" />
            <TextField v-model="env" :label="t('settings.tokenEnv')" />
            <PathField v-model="caFile" :label="t('settings.caFile')" :supporting-text="t('settings.caFileHint')" />
          </div>
          <div class="actions">
            <AppButton :icon="icons.Save" :disabled="!hostName || !hostUrl" @click="saveHost()">{{ t('common.save') }}</AppButton>
            <AppButton v-if="hostName" variant="text" :icon="icons.Trash2" @click="saveHost(true)">{{ t('common.remove') }}</AppButton>
          </div>
        </Surface>

        <Surface v-else-if="section === 'diagnostics'" key="diagnostics" :level="0" class="panel">
          <DataList
            :rows="(compute.data.value?.devices ?? []).map((d) => ({
              label: `${d.id} · ${d.name}`,
              value: (usage.data.value?.devices ?? []).filter((u) => u.id === d.id).map((u) => `${t('settings.free')} ${u.free_bytes != null ? formatBytes(u.free_bytes) : '—'}`).join(' · '),
            }))"
          />
          <p v-if="usage.data.value?.available_ram_bytes" class="type-body-small muted">{{ t('settings.ramFree') }} · {{ formatBytes(usage.data.value.available_ram_bytes) }}</p>
          <div v-for="m in runtime.data.value?.resident ?? []" :key="`${m.model}@${m.slot}`" class="host">
            <span class="type-body-medium">{{ m.model }}</span>
            <span class="type-body-small muted">{{ m.remote || m.slot }} · {{ m.dtype }} · {{ t(`runtime.${m.busy ? 'busy' : 'idle'}`) }}</span>
          </div>
          <div class="actions">
            <AppButton v-for="d in compute.data.value?.devices ?? []" :key="d.id" variant="text" :icon="icons.MemoryStick" @click="releaseDevice(d.id)">{{ t('runtime.free') }} · {{ d.id }}</AppButton>
          </div>
          <h3 class="type-title-small">{{ t('settings.doctor') }}</h3>
          <template v-if="doctor.data.value">
            <p class="type-body-small muted">{{ doctor.data.value.platform }} · Python {{ doctor.data.value.python }}</p>
            <DataList :rows="Object.entries(doctor.data.value.packages).map(([k, v]) => ({ label: k, value: v ?? t('settings.notInstalled'), mono: true }))" />
            <p v-for="m in doctor.data.value.models.filter((x) => x.missing.length)" :key="m.id" class="type-body-small err">{{ m.id }} · {{ t('inspect.missing') }} · {{ m.missing.join(', ') }}</p>
          </template>
          <Skeleton v-else-if="section === 'diagnostics'" height="80px" shape="medium" />
        </Surface>

        <Surface v-else-if="section === 'storage'" key="storage" :level="0" class="panel">
          <p class="type-body-medium">{{ t('settings.storageHint') }}</p>
          <div class="row">
            <PathField v-model="oldPath" :label="t('settings.oldPath')" />
            <PathField v-model="newPath" :label="t('settings.newPath')" />
          </div>
          <div class="actions">
            <AppButton variant="text" :icon="icons.Search" :disabled="!oldPath || !newPath" @click="checkStorage(false)">{{ t('settings.checkStorage') }}</AppButton>
            <AppButton variant="tonal" :icon="icons.Save" :disabled="!repair?.files.some((f) => f.found) || !!repair?.fixed" @click="checkStorage(true)">{{ t('settings.fixStorage') }}</AppButton>
          </div>
          <template v-if="repair">
            <p class="type-body-small muted">{{ t('settings.repairSummary', { files: repair.files.length, fixed: repair.fixed }) }}</p>
            <div v-for="row in repair.files" :key="`${row.kind}:${row.id}:${row.item ?? ''}`" class="type-body-small">
              <code>{{ row.old || row.id }}</code> → {{ row.found || t('settings.notLocated') }}
            </div>
          </template>
        </Surface>

        <Surface v-else-if="section === 'appearance'" key="appearance" :level="0" class="panel">
          <div class="field-row">
            <span class="type-body-large">{{ t('settings.theme') }}</span>
            <SegmentedControl v-model="theme" :options="themes" />
          </div>
          <div class="field-row">
            <span class="type-body-large">{{ t('settings.color') }}</span>
            <input v-model="prefs.prefs.sourceColor" type="color" class="color" :aria-label="t('settings.color')" />
          </div>
          <div class="field-row">
            <span class="type-body-large">{{ t('settings.contrast') }}</span>
            <SelectField v-model="contrast" :options="contrastOptions" />
          </div>
          <div class="field-row">
            <span class="type-body-large">{{ t('settings.motion') }}</span>
            <SegmentedControl v-model="motion" :options="motions" />
          </div>
        </Surface>

        <Surface v-else key="about" :level="0" class="panel">
          <DataList
            :rows="[
              { label: 'Omokage', value: meta.data.value?.version ?? '—' },
              { label: t('settings.models'), value: meta.data.value?.models ?? '—' },
              { label: t('settings.stream'), value: meta.data.value?.stream ?? '—' },
            ]"
          />
          <a class="type-body-medium" href="#/dev">{{ t('nav.components') }}</a>
        </Surface>
      </AxisPanes>
    </div>
    <Surface v-else-if="!settings.error.value" :level="0" class="panel" role="status" aria-busy="true" :aria-label="t('common.loading')">
      <Skeleton v-for="row in 4" :key="row" height="56px" shape="medium" />
    </Surface>
  </div>
</template>

<style scoped>
.settings { display: flex; flex-direction: column; gap: var(--app-space-4); padding: var(--app-space-4) var(--app-space-6) var(--app-space-6); min-width: 0; }
.panes { position: relative; overflow-x: clip; }
.panel { display: flex; flex-direction: column; gap: var(--app-space-3); padding: var(--app-space-4) var(--app-space-6); min-width: 0; }
.row { display: flex; flex-wrap: wrap; gap: var(--app-space-3); align-items: flex-start; }
.row > * { flex: 1 1 200px; min-width: 0; }
.group { display: flex; flex-direction: column; gap: var(--app-space-3); padding-top: var(--app-space-2); border-top: 1px solid var(--md-sys-color-outline-variant); }
.group:first-child { padding-top: 0; border-top: 0; }
.group h3 { margin: 0; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(200px, 100%), 1fr)); gap: var(--app-space-3); align-items: start; }
.switches { display: flex; flex-direction: column; gap: var(--app-space-2); }
.chips { display: flex; flex-wrap: wrap; gap: var(--app-space-2); }
.host { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2); padding: var(--app-space-2) 0; border-bottom: 1px solid var(--md-sys-color-outline-variant); }
.titles { display: flex; flex-direction: column; flex: 1; min-width: 0; }
.actions { display: flex; flex-wrap: wrap; gap: var(--app-space-2); }
.field-row { display: flex; align-items: center; justify-content: space-between; gap: var(--app-space-4); min-height: 56px; flex-wrap: wrap; }
.color { width: 56px; height: 40px; padding: 0; border: 1px solid var(--md-sys-color-outline); border-radius: var(--md-sys-shape-corner-small); background: transparent; cursor: pointer; }
h3 { margin: var(--app-space-2) 0 0; }
.muted { margin: 0; color: var(--md-sys-color-on-surface-variant); }
.err { margin: 0; color: var(--md-sys-color-error); }
@container app-content (max-width: 599px) {
  .settings { padding: var(--app-space-3); }
  .panel { padding: var(--app-space-3); }
}
</style>
