import type { Shape } from "../lib/geo";

/** A municipality's own outline in its map colour, shown next to its name. */
export function Outline({
  shape,
  colour,
  size,
}: {
  shape: Shape | undefined;
  colour: string | undefined;
  size: number;
}) {
  // The empty svg keeps the space while the geometry loads.
  if (!shape) return <svg className="outline" width={size} height={size} aria-hidden="true" />;
  const { x, y, width, height } = shape.box;
  return (
    <svg
      className="outline"
      width={size}
      height={size}
      viewBox={`${x} ${y} ${width} ${height}`}
      aria-hidden="true"
    >
      <path d={shape.d} fillRule="evenodd" style={{ fill: colour ?? "var(--none)" }} />
    </svg>
  );
}
