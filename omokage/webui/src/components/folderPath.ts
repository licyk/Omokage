/**
 * Where a folder listing's "up" leads. The server answers with the folder above the one shown, and
 * with nothing at the top of what it lists (a drive's root is its own parent). From there the only
 * way back is the listing of the drives itself, which is what an empty path asks for.
 */
export function upFrom(listing: { path: string; parent: string } | undefined): string {
  if (!listing?.path) return '';
  return listing.parent || '';
}

/** Whether the listing has somewhere above it to go: a folder, or the drive list under a drive's root. */
export function canGoUp(listing: { path: string; parent: string } | undefined): boolean {
  return !!listing?.path;
}
