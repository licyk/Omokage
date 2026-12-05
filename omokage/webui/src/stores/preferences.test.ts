import { createPinia, setActivePinia } from 'pinia';
import { beforeEach, describe, expect, it } from 'vitest';
import { usePreferencesStore } from '@/stores/preferences';
import { DEFAULT_SOURCE_COLOR } from '@/theme/scheme';

const KEY = 'omokage:preferences';

function load(saved: object) {
  localStorage.setItem(KEY, JSON.stringify(saved));
  setActivePinia(createPinia());
  return usePreferencesStore().prefs;
}

describe('preferences', () => {
  beforeEach(() => localStorage.clear());

  it('starts with Animation following the system', () => {
    setActivePinia(createPinia());
    expect(usePreferencesStore().prefs.motion).toBe('system');
  });

  it('follows the system for a locale this build does not know', () => {
    expect(load({ locale: 'fr' }).locale).toBe('auto');
    expect(load({ locale: 'zh-CN', theme: 'dark' }).locale).toBe('zh-CN');
  });

  it('takes the mark\'s new colour over the old default, but not over a chosen one', () => {
    // A colour nobody chose is the old default, and follows the mark.
    expect(load({ sourceColor: '#4f6b3a' }).sourceColor).toBe(DEFAULT_SOURCE_COLOR);
    // One the operator picked stays theirs.
    expect(load({ sourceColor: '#b3261e' }).sourceColor).toBe('#b3261e');
  });
});
