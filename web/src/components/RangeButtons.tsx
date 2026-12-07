// The row of range buttons (1D to All). The line chart carries one; a page whose range
// holds for several parts shows it at the top instead.

type Props<R extends string> = {
  ranges: readonly R[];
  range: R;
  onChange: (range: R) => void;
  /** What the buttons choose, for screen readers. */
  label: string;
};

export function RangeButtons<R extends string>({ ranges, range, onChange, label }: Props<R>) {
  return (
    <fieldset className="button-row ranges" aria-label={label}>
      {ranges.map((r) => (
        <button
          key={r}
          type="button"
          className="btn"
          aria-pressed={r === range}
          onClick={() => onChange(r)}
        >
          {r}
        </button>
      ))}
    </fieldset>
  );
}
