// The two colour scales of the Positions page, as in the mockup.

/** From "fell" to "rose". */
export const FILLS = ["#8f2f30", "#5c2a2a", "#383838", "#1f5a2a", "#2a7a34"] as const;

/** The colour of a change, against the largest change shown beside it. */
export function fillOf(change: number | null, largest: number): string {
  const ratio = change === null || largest <= 0 ? 0 : change / largest;
  if (ratio < -0.5) return FILLS[0];
  if (ratio < -0.1) return FILLS[1];
  if (ratio <= 0.1) return FILLS[2];
  if (ratio <= 0.5) return FILLS[3];
  return FILLS[4];
}

function luminance(r: number, g: number, b: number): number {
  const part = (c: number) => {
    const v = c / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * part(r) + 0.7152 * part(g) + 0.0722 * part(b);
}

/** The cell colour for "moves together" from 0 to 1, and the text colour that reads on it. */
export function shadeOf(value: number): { background: string; color: string } {
  const t = Math.min(1, Math.max(0, value));
  const r = Math.round(26 + 131 * t);
  const g = Math.round(36 + 164 * t);
  const b = Math.round(51 + 196 * t);
  const light = luminance(r, g, b);
  return {
    background: `rgb(${r},${g},${b})`,
    color: 0.91 / (light + 0.05) >= (light + 0.05) / 0.054 ? "#f2efe6" : "#0e0d0b",
  };
}
