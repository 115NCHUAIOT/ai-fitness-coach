/**
 * Split streaming mono PCM16 into lip-sync windows at nearby low-energy points.
 * MuseTalk sees more natural context when an inference window does not cut a
 * speech sound in half. The short lookahead is intentionally bounded.
 */
const DEFAULT_OPTIONS = Object.freeze({
  sampleRate: 24_000,
  targetMs: 1_000,
  searchMs: 150,
  windowMs: 20,
  hopMs: 10,
});

/**
 * @param {Uint8Array | ArrayBuffer} input
 * @param {{sampleRate?: number, targetMs?: number, searchMs?: number, windowMs?: number, hopMs?: number}} [options]
 * @returns {{chunks: Uint8Array[], remainder: Uint8Array}}
 */
export function splitPcmAtLowEnergy(input, options = {}) {
  const pcm = input instanceof Uint8Array ? input : new Uint8Array(input);
  const settings = { ...DEFAULT_OPTIONS, ...options };
  const { sampleRate, targetMs, searchMs, windowMs, hopMs } = settings;
  const bytesPerMs = sampleRate * 2 / 1_000;

  if (
    !Number.isInteger(sampleRate) || sampleRate <= 0 || !Number.isInteger(bytesPerMs)
    || !Number.isFinite(targetMs) || !Number.isFinite(searchMs) || searchMs < 0
    || targetMs <= searchMs || !Number.isFinite(windowMs) || windowMs <= 0
    || !Number.isFinite(hopMs) || hopMs <= 0
  ) {
    throw new RangeError("Invalid PCM chunking options");
  }

  const minBoundaryBytes = Math.round((targetMs - searchMs) * bytesPerMs) & ~1;
  const maxBoundaryBytes = Math.round((targetMs + searchMs) * bytesPerMs) & ~1;
  const hopBytes = Math.max(2, Math.round(hopMs * bytesPerMs) & ~1);
  const windowSamples = Math.max(1, Math.round(sampleRate * windowMs / 1_000));
  const halfWindowSamples = Math.floor(windowSamples / 2);
  const maxSampleIndex = Math.floor(pcm.byteLength / 2);
  const view = new DataView(pcm.buffer, pcm.byteOffset, pcm.byteLength);
  const chunks = [];
  let offsetBytes = 0;

  while (true) {
    const availableBytes = pcm.byteLength - offsetBytes;
    if (availableBytes < maxBoundaryBytes + halfWindowSamples * 2) break;

    let bestBoundaryBytes = 0;
    let bestEnergy = Number.POSITIVE_INFINITY;
    let bestDistance = Number.POSITIVE_INFINITY;
    for (
      let boundaryBytes = minBoundaryBytes;
      boundaryBytes <= maxBoundaryBytes;
      boundaryBytes += hopBytes
    ) {
      const boundarySample = boundaryBytes / 2;
      const firstSample = Math.max(0, boundarySample - halfWindowSamples);
      const lastSample = Math.min(maxSampleIndex - offsetBytes / 2, firstSample + windowSamples);
      if (lastSample - firstSample < windowSamples) continue;

      let energy = 0;
      for (let sample = firstSample; sample < lastSample; sample += 1) {
        const value = view.getInt16(offsetBytes + sample * 2, true) / 32_768;
        energy += value * value;
      }
      energy /= windowSamples;
      const distance = Math.abs(boundaryBytes - Math.round(targetMs * bytesPerMs));
      if (
        energy < bestEnergy - 1e-12
        || (Math.abs(energy - bestEnergy) <= 1e-12 && distance < bestDistance)
      ) {
        bestEnergy = energy;
        bestDistance = distance;
        bestBoundaryBytes = boundaryBytes;
      }
    }

    if (bestBoundaryBytes === 0) break;
    const endBytes = offsetBytes + bestBoundaryBytes;
    chunks.push(pcm.slice(offsetBytes, endBytes));
    offsetBytes = endBytes;
  }

  return { chunks, remainder: pcm.slice(offsetBytes) };
}
