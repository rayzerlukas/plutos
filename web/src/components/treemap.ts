// The layout of "Where the money sits": rectangles whose areas follow the values, kept
// as close to squares as the space allows (the "squarified" treemap of the mockup).

export type Tile<T> = { item: T; x: number; y: number; w: number; h: number };

/**
 * Lays `items` out in a `width` x `height` box, largest first. `sizeOf` gives each
 * item's size; items without a positive size are left out.
 */
export function squarify<T>(
  items: readonly T[],
  sizeOf: (item: T) => number,
  width: number,
  height: number,
): Tile<T>[] {
  const sized = items
    .map((item) => ({ item, value: sizeOf(item) }))
    .filter((entry) => entry.value > 0)
    .sort((a, b) => b.value - a.value);
  const total = sized.reduce((sum, entry) => sum + entry.value, 0);
  if (total <= 0) return [];
  const rest = sized.map((entry) => ({
    item: entry.item,
    area: (entry.value / total) * width * height,
  }));

  const out: Tile<T>[] = [];
  let x = 0;
  let y = 0;
  let w = width;
  let h = height;
  while (rest.length) {
    const side = Math.min(w, h);
    const row: typeof rest = [];
    let sum = 0;
    let best = Number.POSITIVE_INFINITY;
    // add to the row while its worst tile gets no further from a square
    while (rest.length) {
      const next = rest[0];
      if (!next) break;
      const withNext = sum + next.area;
      const largest = row[0]?.area ?? next.area;
      const worst = Math.max(
        (side * side * largest) / (withNext * withNext),
        (withNext * withNext) / (side * side * next.area),
      );
      if (row.length && worst > best) break;
      row.push(next);
      rest.shift();
      sum = withNext;
      best = worst;
    }
    const thick = sum / side;
    let offset = 0;
    for (const entry of row) {
      const length = entry.area / thick;
      out.push(
        w >= h
          ? { item: entry.item, x, y: y + offset, w: thick, h: length }
          : { item: entry.item, x: x + offset, y, w: length, h: thick },
      );
      offset += length;
    }
    if (w >= h) {
      x += thick;
      w -= thick;
    } else {
      y += thick;
      h -= thick;
    }
  }
  return out;
}
