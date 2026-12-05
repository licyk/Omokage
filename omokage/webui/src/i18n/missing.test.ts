import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import en from '@/i18n/en';

/** Every message key the sources ask for exists in the dictionary (run while adding a view). */
function flatten(tree: unknown, prefix = ''): Set<string> {
  const out = new Set<string>();
  for (const [key, value] of Object.entries(tree as Record<string, unknown>)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === 'string') out.add(path);
    else for (const k of flatten(value, path)) out.add(k);
  }
  return out;
}
function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return files(path);
    return /\.(ts|vue)$/.test(name) && !name.includes('.test.') ? [path] : [];
  });
}
const known = flatten(en);

describe('dictionary coverage', () => {
  it('has every key the sources use', () => {
    const missing = new Set<string>();
    for (const file of files(join(process.cwd(), 'src'))) {
      const text = readFileSync(file, 'utf8');
      for (const m of text.matchAll(/\bt\(\s*'([a-zA-Z0-9_.]+)'/g)) if (!known.has(m[1])) missing.add(m[1]);
      // tOr / t(`a.${x}`) families: the family is checked for a prefix instead of every value
      for (const m of text.matchAll(/\bt\(\s*`([a-zA-Z0-9_.]+)\.\$\{/g)) {
        if (![...known].some((k) => k.startsWith(`${m[1]}.`))) missing.add(`${m[1]}.*`);
      }
      for (const m of text.matchAll(/\btOr\(\s*`([a-zA-Z0-9_.]+)\.\$\{/g)) {
        if (![...known].some((k) => k.startsWith(`${m[1]}.`))) missing.add(`${m[1]}.*`);
      }
    }
    expect([...missing].sort()).toEqual([]);
  });
});
