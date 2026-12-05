import { describe, expect, it } from 'vitest';
import { covers, dragSelect, normalize } from '@/components/folderChoice';

describe('choosing folders', () => {
  it('reads a box drawn in any direction the same way', () => {
    expect(normalize({ x0: 30, y0: 40, x1: 10, y1: 20 })).toEqual({ left: 10, right: 30, top: 20, bottom: 40 });
    expect(normalize({ x0: 10, y0: 20, x1: 30, y1: 40 })).toEqual({ left: 10, right: 30, top: 20, bottom: 40 });
  });

  it('takes a row the box passes over, and leaves one it only brushes past', () => {
    const row = { left: 0, right: 100, top: 50, bottom: 80 };
    expect(covers({ x0: 10, y0: 60, x1: 60, y1: 70 }, row)).toBe(true);
    // A box that ends where the row begins does not touch it.
    expect(covers({ x0: 10, y0: 20, x1: 60, y1: 50 }, row)).toBe(false);
    expect(covers({ x0: 100, y0: 60, x1: 160, y1: 70 }, row)).toBe(false);
  });

  it('takes the rows a straight drag down the list runs through', () => {
    // The reported case: dragging straight down draws a box with no width, which chose nothing.
    const row = { left: 0, right: 100, top: 50, bottom: 80 };
    expect(covers({ x0: 90, y0: 55, x1: 90, y1: 75 }, row)).toBe(true);
    // A line beside the row, or above it, still does not.
    expect(covers({ x0: 150, y0: 55, x1: 150, y1: 75 }, row)).toBe(false);
    expect(covers({ x0: 90, y0: 10, x1: 90, y1: 20 }, row)).toBe(false);
  });

  it('adds what a drag passes over to what was already chosen', () => {
    expect(dragSelect(['a'], ['b', 'c'], true).sort()).toEqual(['a', 'b', 'c']);
  });

  it('takes away what a drag passes over when it started on a chosen row', () => {
    expect(dragSelect(['a', 'b', 'c'], ['b', 'c'], false)).toEqual(['a']);
  });

  it('never returns the same path twice', () => {
    expect(dragSelect(['a'], ['a', 'b'], true).sort()).toEqual(['a', 'b']);
  });
});
