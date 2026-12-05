import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

/**
 * Rows that pair a name with a control must let the name shrink.
 *
 * An image or a model name is often one long unbreakable word (a shot number, a hash), so the
 * row's min-content width is the whole name. A flex item keeps `min-width: auto` by default and
 * refuses to go below that, which pushes the row's buttons out of view. `min-width: 0` on the item
 * that holds the text is what makes the ellipsis work and keeps the control in place.
 */
const SRC = join(process.cwd(), 'src');
const source = (file: string) => readFileSync(join(SRC, file), 'utf8');

/**
 * A card and the page it opens are one surface that moves between the two, and a page whose footer
 * is cancelled out by a negative margin must not be wider than the scroller: the footer's own
 * margin is the page's side padding, so the page has to carry it.
 */
describe('a detail page and its card', () => {
  it('morphs the card into the page, and back', () => {
    const list = source('views/TrainView.vue');
    expect(list).toContain('morphStyle(`experiment:${e.id}`)');
    expect(list).toContain('morphStyle(`dataset:${d.id}`)');
    expect(source('views/ExperimentView.vue')).toContain('morphStyle(`experiment:${props.id}`)');
    expect(source('views/DatasetView.vue')).toContain('morphStyle(`dataset:${props.id}`)');
  });

  it('carries its own side padding, so the footer cannot widen it', () => {
    for (const file of ['views/DatasetView.vue', 'views/ExperimentView.vue']) {
      const text = source(file);
      // The page (the footer's parent) holds the padding the footer's negative margin cancels.
      expect(text).toMatch(/^\.(dataset|experiment) \{[^}]*padding-inline: var\(--app-space-6\)/m);
      // The sections inside it carry only the vertical part.
      expect(text).toMatch(/^\.sections \{[^}]*padding-top: var\(--app-space-4\)/m);
    }
  });
});

const ROWS: [file: string, selector: string][] = [
  ['ui/Snackbar.vue', '.text'],
  ['ui/Chip.vue', '.label'],
  ['ui/ContextMenu.vue', '.label'],
  ['ui/PickerMenu.vue', '.text'],
  ['components/JobCard.vue', '.titles'],
  ['components/LoadedModelsSheet.vue', '.titles'],
];

function rule(file: string, selector: string): string {
  const css = readFileSync(join(SRC, file), 'utf8');
  const match = new RegExp(String.raw`(?:^|\n)\s*${selector.replace('.', '\\.')}\s*\{([^}]*)\}`).exec(css);
  expect(match, `${file} has no rule for ${selector}`).not.toBeNull();
  return match![1];
}

describe('rows that hold a file name', () => {
  it.each(ROWS)('%s %s can shrink below the name', (file, selector) => {
    expect(rule(file, selector)).toContain('min-width: 0');
  });
});

/**
 * Inspect is one column of sections, as Hanaikada's Settings: a wider page widens each section,
 * whose controls wrap in grids, and never sets the sections side by side. Its run button sits in
 * the sticky PageFooter, so it stays in view however long the column.
 */
const PAGES = ['views/InspectView.vue'];

describe('one-column pages', () => {
  it.each(PAGES)('%s stacks its sections and keeps its actions in the footer', (file) => {
    expect(rule(file, '.sections')).toContain('flex-direction: column');
    expect(readFileSync(join(SRC, file), 'utf8')).toContain('<PageFooter>');
  });
});

describe('field rows', () => {
  // A field with supporting text: its buttons centre on the field's box, not on the box and the text under it.
  it('FieldRow centres its end on the field box alone', () => {
    expect(rule('ui/FieldRow.vue', '.field-row')).toContain('align-items: flex-start');
    const end = rule('ui/FieldRow.vue', '.end');
    expect(end).toContain('align-items: center');
    expect(end).toContain('min-height: var(--app-field-height)');
  });
  // Fields side by side in a stretching grid keep their own boxes.
  it.each([['ui/TextField.vue', '.text-field'], ['ui/SelectField.vue', '.select']] as const)('%s keeps its own height', (file, selector) => {
    expect(rule(file, selector)).toContain('height: fit-content');
  });
});

/** Pages of sections never set them side by side. */
describe('one column of sections', () => {
  it('no page grid fits sections side by side', () => {
    for (const file of ['views/InspectView.vue', 'views/ModelsView.vue']) expect(readFileSync(join(SRC, file), 'utf8')).not.toMatch(/auto-fit, minmax\((320|340)px/);
  });
});
