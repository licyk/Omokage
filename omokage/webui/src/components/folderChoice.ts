/** A box drawn by dragging, in the coordinates of the element it was drawn on. */
export interface Box {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

/** A row's rectangle in the same coordinates, as the browser reports it. */
export interface Rect {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

/** The box as its edges, whatever direction it was drawn in. */
export function normalize(box: Box): Rect {
  return {
    left: Math.min(box.x0, box.x1),
    right: Math.max(box.x0, box.x1),
    top: Math.min(box.y0, box.y1),
    bottom: Math.max(box.y0, box.y1),
  };
}

/**
 * Whether a drawn box covers a row at all. A box that only brushes past it does not, and neither
 * does one with no width or height of its own: a straight drag down the list is a line, and it
 * still chooses the rows it runs through.
 */
export function covers(box: Box, rect: Rect): boolean {
  const b = normalize(box);
  const x = b.left === b.right ? rect.left <= b.left && b.left <= rect.right : rect.left < b.right && rect.right > b.left;
  const y = b.top === b.bottom ? rect.top <= b.top && b.top <= rect.bottom : rect.top < b.bottom && rect.bottom > b.top;
  return x && y;
}

/**
 * The paths a drag over the list selects. Dragging from a row that was already chosen takes the
 * selection with it, so dragging across a chosen row un-chooses the ones it passes; dragging from
 * an unchosen one adds what it passes to what was already chosen.
 */
export function dragSelect(chosen: string[], hit: string[], adding: boolean): string[] {
  const next = new Set(chosen);
  for (const path of hit) {
    if (adding) next.add(path);
    else next.delete(path);
  }
  return [...next];
}
