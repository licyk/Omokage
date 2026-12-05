import { defineStore } from 'pinia';
import { ref } from 'vue';

/**
 * The panels the top bar opens, shared so a page can open one too: a task that was just started, the
 * models in memory. There is no separate page for either — they are what the top bar is for.
 */
export const usePanelsStore = defineStore('panels', () => {
  const jobs = ref(false);
  /** The task to bring into view when the tasks panel opens. */
  const focus = ref<string | null>(null);
  const models = ref(false);

  function openJobs(id: string | null = null) {
    focus.value = id;
    jobs.value = true;
  }
  return { jobs, focus, models, openJobs };
});
