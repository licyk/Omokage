<script setup lang="ts">
import { ref } from 'vue';
import { AppButton, Badge, Chip, DropZone, EmptyState, ExpansionPanel, FieldRow, FilterChip, IconButton, LineChart, ProgressBar, SearchField, SegmentedControl, SelectField, Skeleton, Slider, Surface, Switch, Tabs, TextArea, TextField, icons } from '@/ui';

/** The component gallery: what the library offers, with its states, on one page. */
const files = ref<File[]>([]);
const text = ref('');
const number = ref(1);
const choice = ref('a');
const flag = ref(true);
const segment = ref('one');
const segmented = [{ value: 'one', label: 'One' }, { value: 'two', label: 'Two' }];
const options = [{ value: 'a', label: 'Alpha' }, { value: 'b', label: 'Beta' }];
const tab = ref('first');
const tabs = [{ value: 'first', label: 'First' }, { value: 'second', label: 'Second' }];
</script>

<template>
  <div class="dev sections">
    <Surface :level="0" shape="large" class="section">
      <h2 class="type-title-medium">Buttons</h2>
      <div class="row">
        <AppButton :icon="icons.Play">Filled</AppButton>
        <AppButton variant="tonal" :icon="icons.Save">Tonal</AppButton>
        <AppButton variant="outlined">Outlined</AppButton>
        <AppButton variant="text">Text</AppButton>
        <AppButton loading>Loading</AppButton>
        <AppButton disabled>Disabled</AppButton>
        <IconButton :icon="icons.Copy" label="Copy" />
        <IconButton :icon="icons.Cpu" label="Status" tonal :badge="3" />
      </div>
    </Surface>
    <Surface :level="0" shape="large" class="section">
      <h2 class="type-title-medium">Fields</h2>
      <div class="row">
        <TextField v-model="text" label="Text" supporting-text="Supporting text" />
        <TextField v-model="number" type="number" label="Number" />
        <SelectField v-model="choice" label="Select" :options="options" />
        <SearchField v-model="text" label="Search" />
      </div>
      <TextArea v-model="text" :rows="3" label="Text area" />
      <div class="row">
        <Switch v-model="flag" label="Switch" />
        <FilterChip v-model="flag" label="Filter chip" />
        <SegmentedControl v-model="segment" :options="segmented" />
        <Slider v-model="number" label="Slider" :max="10" />
      </div>
      <FieldRow>
        <TextField v-model="text" label="A field with an action" />
        <template #end>
          <AppButton variant="tonal">Act</AppButton>
        </template>
      </FieldRow>
    </Surface>
    <Surface :level="0" shape="large" class="section">
      <h2 class="type-title-medium">Display</h2>
      <div class="row">
        <Badge value="Primary" tone="primary" />
        <Badge value="Warning" tone="warning" />
        <Badge value="Error" tone="error" />
        <Chip label="Tag" :count="1" />
        <Chip label="Removable" removable />
      </div>
      <Tabs v-model="tab" :tabs="tabs" />
      <ProgressBar :value="0.4" label="Progress" />
      <ProgressBar :value="null" label="Indeterminate" />
      <Skeleton height="24px" />
      <ExpansionPanel label="Expansion panel"><p class="type-body-medium">Body.</p></ExpansionPanel>
      <LineChart :series="[{ label: 'loss', points: [[1, 4.5], [2, 3.9], [3, 3.2], [4, 2.8]] }]" :height="180" />
      <EmptyState :icon="icons.Aperture" title="Nothing here yet" text="An empty state names what is missing." />
      <DropZone label="Drop files" hint="or click to choose" @files="files = $event" />
      <p v-for="file in files" :key="file.name" class="type-body-small">{{ file.name }}</p>
    </Surface>
  </div>
</template>

<style scoped>
.dev { display: flex; flex-direction: column; gap: var(--app-space-4); padding: var(--app-space-4) var(--app-space-6) var(--app-space-6); min-width: 0; }
.section { display: flex; flex-direction: column; gap: var(--app-space-3); padding: var(--app-space-4) var(--app-space-6); min-width: 0; }
.row { display: flex; flex-wrap: wrap; align-items: center; gap: var(--app-space-2) var(--app-space-3); }
.row > .text-field, .row > .select { flex: 1 1 180px; }
h2 { margin: 0; }
</style>
