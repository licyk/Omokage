<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue';
import { BASE_URL } from '@/api/baseUrl';
import { hasEmbeddedAccessToken, useAuthStore } from '@/stores/auth';
const props = defineProps<{ src?: string }>();
const source = ref('');
let abort: AbortController | undefined, objectUrl: string | undefined;
function release() {
  abort?.abort();
  if (objectUrl) URL.revokeObjectURL(objectUrl);
  objectUrl = undefined;
}
watch(() => props.src, async (src) => {
  release();
  source.value = '';
  if (!src) return;
  const url = new URL(src, location.href);
  if (!hasEmbeddedAccessToken() || !url.href.startsWith(BASE_URL + '/api/')) { source.value = src; return; }
  const token = useAuthStore().token;
  if (!token) return;
  const controller = new AbortController();
  abort = controller;
  try {
    const response = await fetch(url, { credentials: 'omit', headers: { Authorization: 'Bearer ' + token }, signal: controller.signal });
    if (!response.ok) return;
    const blob = await response.blob();
    if (!controller.signal.aborted) { objectUrl = URL.createObjectURL(blob); source.value = objectUrl; }
  } catch { /* an unavailable or replaced image remains blank */ }
}, { immediate: true });
onUnmounted(release);
</script>
<template><img :src="source || undefined" /></template>
