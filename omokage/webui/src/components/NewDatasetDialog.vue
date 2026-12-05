<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useDatasetActions, useProjects } from '@/api/queries/datasets';
import type { DatasetSummary } from '@/api/types';
import ErrorNotice from '@/components/ErrorNotice.vue';
import { useI18n } from '@/i18n';
import { AppButton, AppDialog, SelectField, TextField } from '@/ui';

/**
 * A new, empty dataset: its name and the project it belongs to, which may be one made here. The
 * images are added on its page.
 */
const NEW = '__new';
const open = defineModel<boolean>('open', { default: false });
const props = defineProps<{ project?: string }>();
const emit = defineEmits<{ created: [DatasetSummary] }>();
const { t } = useI18n();
const actions = useDatasetActions();
const projects = useProjects();
const project = ref(props.project ?? '');
const projectName = ref('');
const name = ref('');
const error = ref<unknown>(null);
watch(open, (value) => {
  if (!value) return;
  project.value = props.project || projects.data.value?.[0]?.id || NEW;
  projectName.value = '';
  name.value = '';
  error.value = null;
});
const projectOptions = computed(() => [
  ...(projects.data.value ?? []).map((p) => ({ value: p.id, label: p.name })),
  { value: NEW, label: t('train.newProject') },
]);
const ready = computed(() => !!name.value.trim() && (project.value !== NEW || !!projectName.value.trim()));

async function create() {
  error.value = null;
  try {
    const parent = project.value === NEW ? (await actions.createProject.mutateAsync(projectName.value.trim())).id : project.value;
    const dataset = await actions.createDataset.mutateAsync({ project: parent, name: name.value.trim() });
    open.value = false;
    emit('created', { ...dataset, project_name: null, samples: 0, reviewed: 0, excluded: 0 });
  } catch (e) {
    error.value = e;
  }
}
</script>

<template>
  <AppDialog v-model:open="open" :title="t('train.newDataset')" width="small" :close-label="t('common.close')">
    <div class="body">
      <SelectField v-model="project" :label="t('train.project')" :options="projectOptions" />
      <TextField v-if="project === NEW" v-model="projectName" :label="t('train.projectName')" />
      <TextField v-model="name" :label="t('train.datasetName')" @enter="ready && create()" />
      <ErrorNotice v-if="error" :error="error" />
    </div>
    <template #actions>
      <AppButton variant="text" @click="open = false">{{ t('common.cancel') }}</AppButton>
      <AppButton :disabled="!ready" :loading="actions.createDataset.isPending.value" @click="create">{{ t('common.create') }}</AppButton>
    </template>
  </AppDialog>
</template>

<style scoped>
.body { display: flex; flex-direction: column; gap: var(--app-space-3); min-width: 0; }
</style>
