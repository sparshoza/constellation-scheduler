export type LatLon = { lat: number; lon: number };

/**
 * Split a ground track into drawable segments. Two consecutive points whose longitudes differ by
 * more than 180 degrees mean the satellite crossed the antimeridian, and a line between them would
 * streak across the whole map, so the track is cut there.
 */
export function splitAtAntimeridian<T extends LatLon>(points: T[]): T[][] {
  const segments: T[][] = [];
  let current: T[] = [];
  for (const point of points) {
    const last = current[current.length - 1];
    if (last && Math.abs(point.lon - last.lon) > 180) {
      segments.push(current);
      current = [];
    }
    current.push(point);
  }
  if (current.length > 0) segments.push(current);
  return segments;
}
