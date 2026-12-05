<script setup lang="ts">
import FolderBrowser from '@/components/FolderBrowser.vue';

/**
 * A folder on the server, for the callers that take one: a dataset's directory, the folder weights
 * are imported from. It is the same browser the image queue uses — one click chooses, two open, a
 * drag chooses several, the path can be typed — so the gesture is the same wherever a server folder
 * is picked. Only the chosen path is handed back, not the list the browser works with.
 */
withDefaults(defineProps<{ title?: string; hint?: string }>(), { title: '', hint: '' });
const open = defineModel<boolean>('open', { default: false });
const emit = defineEmits<{ select: [string] }>();
</script>

<template>
  <FolderBrowser v-model:open="open" single :title="title" :hint="hint" @select="(paths) => emit('select', paths[0] ?? '')" />
</template>
