<script setup lang="ts">
import { computed, ref } from 'vue';
import { useI18n } from '@/i18n';
import { copyText } from '@/components/errors';
import { Chip } from '@/ui';

/**
 * The tags of one result as chips with their score: a click copies that tag. The whole line is
 * copied from the result's own copy button, beside the text it belongs to, not from in here.
 */
const props = defineProps<{ tags: { text: string; score: number; category?: string }[]; text?: string }>();
const { t } = useI18n();
const copied = ref<number | null>(null);
const categories = computed(() => [...new Set(props.tags.map((tag) => tag.category ?? ''))]);
const shown = (category: string) => props.tags.filter((tag) => (tag.category ?? '') === category);

async function copyTag(tag: string, index: number) {
  if (!(await copyText(tag))) return;
  copied.value = index;
  setTimeout(() => (copied.value = null), 1200);
}
</script>

<template>
  <div class="tags">
    <div class="bar">
      <span class="type-label-medium muted">{{ t('inspect.tags') }} · {{ tags.length }}</span>
    </div>
    <div v-for="category in categories" :key="category" class="group">
      <span v-if="category" class="type-label-small muted">{{ category }}</span>
      <div class="chips">
        <Chip v-for="(tag, i) in shown(category)" :key="tag.text" :label="tag.text" :count="tag.score" :title="copied === i ? t('inspect.copied') : tag.text" @click="copyTag(tag.text, i)" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.tags { display: flex; flex-direction: column; gap: var(--app-space-1); min-width: 0; }
.bar { display: flex; align-items: center; justify-content: space-between; }
.group { display: flex; flex-direction: column; gap: var(--app-space-1); }
.chips { display: flex; flex-wrap: wrap; gap: var(--app-space-1); }
.muted { color: var(--md-sys-color-on-surface-variant); }
</style>
