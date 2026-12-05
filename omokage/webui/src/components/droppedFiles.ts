/**
 * What a drop carries, read through the File System Access entries rather than ``dataTransfer.files``.
 *
 * A folder dropped on the page arrives as a directory entry, which ``files`` reports as one empty
 * item at best; the images inside it are reached only by walking the entry. The path each file
 * keeps is the one inside the dropped folder, so the page can show where an image came from.
 */

/** The parts of a File System Entry a drop exposes, which the DOM lib does not name. */
interface FileEntryLike {
  isFile: boolean;
  isDirectory: boolean;
  name: string;
  fullPath?: string;
  file?: (success: (file: File) => void, error?: (error: unknown) => void) => void;
  createReader?: () => { readEntries: (success: (entries: FileEntryLike[]) => void, error?: (error: unknown) => void) => void };
}

/** One image found in a drop: the file itself and where it sat inside what was dropped. */
export interface DroppedImage {
  file: File;
  /** The path inside the dropped folder, e.g. ``photos/a.png``; the bare name for a loose file. */
  path: string;
}

const IMAGE_SUFFIXES = ['.png', '.jpg', '.jpeg', '.bmp', '.webp', '.gif', '.tif', '.tiff'];

/** Whether a file is an image, by its type or, where the browser gives none, by its name. */
export function isImage(file: { name: string; type?: string }): boolean {
  if (file.type?.startsWith('image/')) return true;
  return IMAGE_SUFFIXES.some((suffix) => file.name.toLowerCase().endsWith(suffix));
}

function entriesOf(item: DataTransferItem): FileEntryLike | null {
  const read = (item as DataTransferItem & { webkitGetAsEntry?: () => FileEntryLike | null }).webkitGetAsEntry;
  return read ? read.call(item) : null;
}

/** Whether a drop carries something to read: a file, or a folder that may hold files. */
export function dropHasEntries(transfer: DataTransfer | null): boolean {
  return [...(transfer?.items ?? [])].some((item) => item.kind === 'file' && entriesOf(item));
}

/** Every entry under a directory, depth first. A folder that cannot be read contributes nothing. */
async function walk(entry: FileEntryLike, prefix: string): Promise<{ entry: FileEntryLike; path: string }[]> {
  if (!entry.isDirectory || !entry.createReader) return [{ entry, path: prefix + entry.name }];
  const reader = entry.createReader();
  const found: FileEntryLike[] = [];
  // ``readEntries`` answers a page at a time and an empty one last, so it is asked until it is.
  for (;;) {
    const page = await new Promise<FileEntryLike[]>((resolve) => reader.readEntries(resolve, () => resolve([])));
    if (!page.length) break;
    found.push(...page);
  }
  const nested = await Promise.all(found.map((child) => walk(child, `${prefix}${entry.name}/`)));
  return nested.flat();
}

function fileOf(entry: FileEntryLike): Promise<File | null> {
  if (!entry.isFile || !entry.file) return Promise.resolve(null);
  return new Promise((resolve) => entry.file!(resolve, () => resolve(null)));
}

/**
 * The images a drop carries, loose files and the contents of any folder among them, in name order
 * within each folder. Returns nothing when the browser does not expose entries, and the caller
 * falls back to ``dataTransfer.files``.
 */
export async function imagesInDrop(transfer: DataTransfer | null): Promise<DroppedImage[]> {
  const items = [...(transfer?.items ?? [])].filter((item) => item.kind === 'file');
  const roots = items.map(entriesOf).filter((entry): entry is FileEntryLike => !!entry);
  if (!roots.length) return [];
  // The path is built while walking: an entry's own ``fullPath`` is not relied on, so a browser
  // that reports it relative to what it was read from still yields the place inside the drop.
  const entries = (await Promise.all(roots.map((entry) => walk(entry, '')))).flat();
  const files = await Promise.all(entries.map(({ entry, path }) => fileOf(entry).then((file) => (file ? { file, path } : null))));
  return files
    .filter((row): row is { file: File; path: string } => !!row && isImage(row.file))
    .map(({ file, path }) => ({ file, path }))
    .sort((a, b) => a.path.localeCompare(b.path, undefined, { numeric: true, sensitivity: 'base' }));
}
