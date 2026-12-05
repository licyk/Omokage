<script setup lang="ts">
/**
 * A page's action bar at the bottom of the scroller: the run button, the jobs it started and their
 * errors stay in view however far the page scrolls.
 *
 * It sits at the bottom of its container, and a page whose content is shorter than the window keeps
 * it there: the page is a column with ``min-height: 100%`` and the footer takes ``margin-top: auto``.
 * While the content is longer it stays sticky, so the actions remain reachable.
 */
</script>

<template>
  <!-- data-page-footer: in-page dropdowns scroll clear of it (ui/reveal.ts). -->
  <footer class="page-footer" data-page-footer><slot /></footer>
</template>

<style scoped>
.page-footer {
  position: sticky; bottom: 0; z-index: var(--app-z-page-footer); display: flex; flex-direction: column; gap: var(--app-space-2);
  margin: auto calc(-1 * var(--app-space-6)) calc(-1 * var(--app-space-6)); padding: var(--app-space-3) var(--app-space-6);
  background: var(--md-sys-color-surface-container); border-top: 1px solid var(--md-sys-color-outline-variant);
}
@container app-content (max-width: 599px) {
  .page-footer { margin: auto calc(-1 * var(--app-space-3)) calc(-1 * var(--app-space-3)); padding: var(--app-space-3); }
}
</style>
