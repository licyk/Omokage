import { defineStore } from 'pinia';
import { ref } from 'vue';

const KEY = 'omokage:token';
const EMBEDDED_KEY = 'omokage:embedded-token';
const EMBEDDED_MODE = 'omokage:embedded';
let bootstrapped: string | null = null;

/** Consume the embedding application's token before Vue Router reads the fragment. */
export function bootstrapAccessToken() {
  const hash = window.location.hash;
  const question = hash.indexOf('?');
  if (question < 0) return false;
  const params = new URLSearchParams(hash.slice(question + 1));
  if (!params.has('access_token')) return false;
  bootstrapped = params.get('access_token') || null;
  try {
    sessionStorage.setItem(EMBEDDED_MODE, '1');
    if (bootstrapped) sessionStorage.setItem(EMBEDDED_KEY, bootstrapped);
    else sessionStorage.removeItem(EMBEDDED_KEY);
  } catch {
    // The current page still has the token in memory.
  }
  params.delete('access_token');
  const query = params.toString();
  history.replaceState(history.state, '', window.location.pathname + window.location.search + hash.slice(0, question) + (query ? '?' + query : ''));
  return true;
}

export function hasEmbeddedAccessToken(): boolean {
  if (bootstrapped) return true;
  try {
    return sessionStorage.getItem(EMBEDDED_MODE) === '1' || !!sessionStorage.getItem(EMBEDDED_KEY);
  } catch {
    return false;
  }
}
export const TOKEN_COOKIE = 'omokage_token';

function readToken(): string | null {
  if (bootstrapped) return bootstrapped;
  try {
    return hasEmbeddedAccessToken() ? sessionStorage.getItem(EMBEDDED_KEY) : localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

function writeCookie(token: string | null) {
  // The cookie lets <img> previews and the socket handshake carry the token; the API also accepts the header.
  document.cookie = token ? `${TOKEN_COOKIE}=${encodeURIComponent(token)}; path=/; SameSite=Strict` : `${TOKEN_COOKIE}=; path=/; max-age=0; SameSite=Strict`;
}

/** Access token for servers that require one (non-loopback hosts). Sent as a Bearer header. */
export const useAuthStore = defineStore('auth', () => {
  const token = ref<string | null>(readToken());
  const needed = ref(false);
  if (token.value && !hasEmbeddedAccessToken()) writeCookie(token.value);

  function setToken(value: string | null) {
    token.value = value;
    if (hasEmbeddedAccessToken()) {
      bootstrapped = value;
      try {
        if (value) sessionStorage.setItem(EMBEDDED_KEY, value);
        else sessionStorage.removeItem(EMBEDDED_KEY);
      } catch { /* memory-only */ }
      needed.value = false;
      return;
    }
    bootstrapped = null;
    try {
      sessionStorage.removeItem(EMBEDDED_KEY);
      if (value) localStorage.setItem(KEY, value);
      else localStorage.removeItem(KEY);
    } catch {
      /* private mode: keep it in memory */
    }
    writeCookie(value);
    needed.value = false;
  }
  return { token, needed, setToken };
});
