// A timeline uses seconds relative to the audio clip, with half-open intervals.
// It is independent of the playback mechanism so callers can use its real clock.
export const VISEMES = Object.freeze(["closed", "small", "open", "round"]);

export function createVisemeTimeline(cues) {
  if (!Array.isArray(cues)) throw new TypeError("Viseme cues must be an array");
  let end = 0;
  const timeline = cues.map((cue) => {
    if (!cue || !Number.isFinite(cue.start) || !Number.isFinite(cue.end)
        || cue.start < end || cue.end <= cue.start || !VISEMES.includes(cue.shape)) {
      throw new TypeError("Invalid or overlapping viseme cue");
    }
    end = cue.end;
    return Object.freeze({ start: cue.start, end: cue.end, shape: cue.shape });
  });
  return Object.freeze(timeline);
}

export function visemeAt(timeline, playbackSeconds) {
  if (!Number.isFinite(playbackSeconds) || playbackSeconds < 0) return "closed";
  let low = 0;
  let high = timeline.length;
  while (low < high) {
    const mid = Math.floor((low + high) / 2);
    if (timeline[mid].start <= playbackSeconds) low = mid + 1;
    else high = mid;
  }
  const cue = timeline[low - 1];
  return cue && playbackSeconds < cue.end ? cue.shape : "closed";
}
