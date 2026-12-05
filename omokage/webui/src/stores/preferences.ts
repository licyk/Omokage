import { defineStore } from 'pinia';
import { reactive, watch } from 'vue';
import { getClientState, putClientState } from '@/api/queries/app';
import type { ThemeMode } from '@/theme/applyTheme';
import { DEFAULT_SOURCE_COLOR } from '@/theme/scheme';

export type Locale = 'en' | 'zh-CN';
/** A locale, or ``auto`` to follow the system's language. */
export type LocalePreference = Locale | 'auto';
const LOCALE_PREFERENCES: LocalePreference[] = ['auto', 'en', 'zh-CN'];
export type MotionPreference = 'system' | 'reduced';

export interface Preferences {
  theme: ThemeMode;
  sourceColor: string;
  contrast: number;
  locale: LocalePreference;
  /** "Reduced" applies the reduced-motion rules whatever the system says (Settings › Appearance). */
  motion: MotionPreference;
  lastScreen: string;
  /** The last model and output language chosen in Inspect, so they are selected again next time. */
  inspectModel: string | null;
  inspectLanguage: string | null;
  /** The shape of saved preferences; older ones are migrated on load (``merge``). */
  version: number;
}

const STORAGE_KEY = 'omokage:preferences';
const SERVER_KEY = 'appearance';
/** 1: the first shape the rewritten workbench stores. */
const PREFERENCES_VERSION = 1;

export const DEFAULTS: Preferences = {
  theme: 'system',
  sourceColor: DEFAULT_SOURCE_COLOR,
  contrast: 0,
  locale: 'auto',
  motion: 'system',
  lastScreen: 'inspect',
  inspectModel: null,
  inspectLanguage: null,
  version: PREFERENCES_VERSION,
};

function readLocal(): Partial<Preferences> {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY) ?? '{}');
  } catch {
    return {};
  }
}

function merge(base: Preferences, patch: Partial<Preferences>): Preferences {
  const merged = { ...base, ...patch, version: PREFERENCES_VERSION };
  // A locale this build does not know (saved by a newer one, or edited by hand) follows the system.
  if (!LOCALE_PREFERENCES.includes(merged.locale)) merged.locale = 'auto';
  return merged;
}
/** The theme colour this build used before it had its own mark's colour. */
const PREVIOUS_SOURCE_COLOR = '#4f6b3a';

/**
 * A colour saved as the old default is the old default, not a choice: the mark has a new colour, so
 * it follows. A colour the operator picked for themselves is left alone.
 */
function adoptNewDefaultColor(prefs: Preferences, saved: Partial<Preferences>): void {
  if ((saved.sourceColor ?? '').toLowerCase() === PREVIOUS_SOURCE_COLOR) prefs.sourceColor = DEFAULT_SOURCE_COLOR;
}

/**
 * Interface preferences are client state. They persist to the server's client-state endpoint, so
 * they follow the user across browsers, with a localStorage copy so index.html can apply the theme
 * before the bundle loads.
 */
export const usePreferencesStore = defineStore('preferences', () => {
  const saved = readLocal();
  const prefs = reactive<Preferences>(merge(DEFAULTS, saved));
  // The colour the browser stored may be the old default; the server's copy is checked when it loads.
  adoptNewDefaultColor(prefs, saved);
  let serverTimer: ReturnType<typeof setTimeout> | undefined;
  let loaded = false;

  watch(
    prefs,
    (value) => {
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(value));
      } catch {
        /* private mode */
      }
      if (!loaded) return;
      clearTimeout(serverTimer);
      serverTimer = setTimeout(() => putClientState(SERVER_KEY, { ...value }).catch(() => undefined), 500);
    },
    { deep: true },
  );

  async function loadFromServer() {
    try {
      const remote = await getClientState<Partial<Preferences>>(SERVER_KEY);
      if (remote && typeof remote === 'object') {
        Object.assign(prefs, merge(prefs, remote));
        adoptNewDefaultColor(prefs, remote);
      }
    } catch {
      /* offline or needs a token: keep local values */
    }
    loaded = true;
  }

  return { prefs, loadFromServer };
});
