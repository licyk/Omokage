import { createPinia, setActivePinia } from 'pinia';
import { afterEach, describe, expect, it } from 'vitest';
import { bootstrapAccessToken, useAuthStore } from '@/stores/auth';

afterEach(() => {
  useAuthStore().setToken(null);
  localStorage.clear();
  sessionStorage.clear();
  history.replaceState(null, '', '/');
});

describe('embedded access', () => {
  it('consumes a fragment token without losing the exact image group', () => {
    setActivePinia(createPinia());
    history.replaceState(null, '', '/#/inspect?group=id%2Fa&access_token=temporary%2Bsecret');
    bootstrapAccessToken();
    expect(location.hash).toBe('#/inspect?group=id%2Fa');
    expect(useAuthStore().token).toBe('temporary+secret');
    expect(localStorage.getItem('omokage:token')).toBeNull();
    expect(sessionStorage.getItem('omokage:embedded-token')).toBe('temporary+secret');
  });
});
