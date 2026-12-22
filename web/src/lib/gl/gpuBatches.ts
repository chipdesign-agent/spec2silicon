import type { SolidBatch } from "./scene";

type Channel = Float32Array | Uint16Array | Uint32Array;

// The previous immutable scene is the cache key. No retained packed copy,
// hash collisions or comparisons against GPU memory.
function equal(a: Channel, b: Channel): boolean {
  if (a === b) return true;
  if (a.length !== b.length || a.constructor !== b.constructor) return false;
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false;
  return true;
}

export function solidGroups(batches: SolidBatch[], merge: boolean): SolidBatch[][] {
  const groups: SolidBatch[][] = [];
  for (const batch of batches) {
    const last = groups[groups.length - 1];
    const first = last?.[0];
    // Preserve draw order, highlight depth state, and WebGL1's 16-bit splits.
    if (merge && last && first && !!first.boxes === !!batch.boxes && batch.role !== "highlight" && first.role !== "highlight"
      && batch.indices instanceof Uint32Array && first.indices instanceof Uint32Array) {
      last.push(batch);
    } else {
      groups.push([batch]);
    }
  }
  return groups;
}

/** null means that the existing GL buffer still contains this channel. */
export function floats<T>(next: T[], old: T[] | undefined, channel: (part: T) => Float32Array) {
  if (old?.length === next.length && next.every((part, i) => equal(channel(part), channel(old[i]!)))) return null;
  if (next.length === 1) return channel(next[0]!);
  const packed = new Float32Array(next.reduce((size, part) => size + channel(part).length, 0));
  let offset = 0;
  for (const part of next) {
    const values = channel(part);
    packed.set(values, offset);
    offset += values.length;
  }
  return packed;
}

export function indices(next: SolidBatch[], old?: SolidBatch[]) {
  if (old?.length === next.length && next.every((part, i) =>
    part.vertexCount === old[i]!.vertexCount && equal(part.indices, old[i]!.indices))) return null;
  if (next.length === 1) return next[0]!.indices;
  const packed = new Uint32Array(next.reduce((size, part) => size + part.indices.length, 0));
  let offset = 0, base = 0;
  for (const part of next) {
    for (const index of part.indices) packed[offset++] = index + base;
    base += part.vertexCount;
  }
  return packed;
}
