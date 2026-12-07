/** A page of a later build step: its place in the navigation, nothing on it yet. */
export function Placeholder({ title }: { title: string }) {
  return (
    <div className="page-head">
      <h1>{title}</h1>
    </div>
  );
}
