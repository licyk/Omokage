import { describe, expect, it } from 'vitest';
import { imagesInDrop, isImage } from '@/components/droppedFiles';

const fileEntry = (name: string, type = 'image/png'): FileEntryLike => ({
  isFile: true,
  isDirectory: false,
  name,
  fullPath: `/${name}`,
  file: (success) => success(new File(['x'], name, { type })),
});
interface FileEntryLike {
  isFile: boolean;
  isDirectory: boolean;
  name: string;
  fullPath?: string;
  file?: (success: (file: File) => void, error?: (error: unknown) => void) => void;
  createReader?: () => { readEntries: (success: (entries: FileEntryLike[]) => void, error?: (error: unknown) => void) => void };
}

/** A directory whose reader answers one page at a time, as the browser's does, and an empty one last. */
function dirEntry(name: string, pages: FileEntryLike[][]): FileEntryLike {
  return {
    isFile: false,
    isDirectory: true,
    name,
    fullPath: `/${name}`,
    createReader: () => {
      let index = 0;
      return { readEntries: (success) => success(pages[index++] ?? []) };
    },
  };
}

/** A drop carrying ``entries``, as ``DataTransferItem.webkitGetAsEntry`` hands them over. */
function drop(entries: (FileEntryLike | null)[]): DataTransfer {
  return {
    items: entries.map((entry) => ({ kind: 'file', webkitGetAsEntry: () => entry })),
  } as unknown as DataTransfer;
}

describe('the images a drop carries', () => {
  it('finds the images inside a dropped folder, and where each one sat', async () => {
    const transfer = drop([dirEntry('photos', [[fileEntry('a.png'), fileEntry('notes.txt', 'text/plain')]])]);
    const found = await imagesInDrop(transfer);
    expect(found.map((row) => row.path)).toEqual(['photos/a.png']);
  });

  it('reads a folder deep, and a folder inside a folder', async () => {
    const inner = dirEntry('inner', [[fileEntry('deep.jpg', 'image/jpeg')]]);
    const transfer = drop([dirEntry('outer', [[fileEntry('top.png'), inner]])]);
    expect((await imagesInDrop(transfer)).map((row) => row.path)).toEqual(['outer/inner/deep.jpg', 'outer/top.png']);
  });

  it('reads every page of a folder, which the reader hands over a few entries at a time', async () => {
    const transfer = drop([dirEntry('many', [[fileEntry('a.png'), fileEntry('b.png')], [fileEntry('c.png')], []])]);
    expect((await imagesInDrop(transfer)).map((row) => row.path)).toEqual(['many/a.png', 'many/b.png', 'many/c.png']);
  });

  it('takes loose images beside a folder', async () => {
    const transfer = drop([fileEntry('loose.png'), dirEntry('photos', [[fileEntry('a.png')]])]);
    expect((await imagesInDrop(transfer)).map((row) => row.path)).toEqual(['loose.png', 'photos/a.png']);
  });

  it('takes an image by its name where the browser gives it no type', async () => {
    const transfer = drop([fileEntry('shot.WEBP', '')]);
    expect((await imagesInDrop(transfer)).map((row) => row.path)).toEqual(['shot.WEBP']);
  });

  it('has nothing to offer where the browser exposes no entries', async () => {
    expect(await imagesInDrop(drop([]))).toEqual([]);
    expect(await imagesInDrop(drop([null]))).toEqual([]);
    expect(await imagesInDrop(null)).toEqual([]);
  });

  it('says what an image is, by type or by name', () => {
    expect(isImage({ name: 'a.png', type: 'image/png' })).toBe(true);
    expect(isImage({ name: 'a.jpeg', type: '' })).toBe(true);
    expect(isImage({ name: 'a.txt', type: 'text/plain' })).toBe(false);
    expect(isImage({ name: 'a.png', type: 'application/octet-stream' })).toBe(true);
  });
});
