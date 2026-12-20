import assert from "node:assert/strict";
import test from "node:test";
import { createVisemeTimeline, visemeAt } from "../src/features/avatar/viseme-timeline.js";

test("selects shapes from the actual playback time, including gaps and boundaries", () => {
  const cues = createVisemeTimeline([
    { start: 0.1, end: 0.3, shape: "small" },
    { start: 0.3, end: 0.6, shape: "open" },
    { start: 0.8, end: 1, shape: "round" },
  ]);
  for (const [time, shape] of [[-1, "closed"], [0, "closed"], [0.1, "small"],
    [0.3, "open"], [0.6, "closed"], [0.8, "round"], [1, "closed"], [NaN, "closed"]]) {
    assert.equal(visemeAt(cues, time), shape);
  }
});

test("rejects invalid or overlapping cues and copies the input", () => {
  for (const cues of [null, [{ start: -1, end: 1, shape: "open" }],
    [{ start: 0, end: 0, shape: "open" }], [{ start: 0, end: 1, shape: "unknown" }],
    [{ start: 0, end: 1, shape: "open" }, { start: 0.5, end: 2, shape: "small" }]]) {
    assert.throws(() => createVisemeTimeline(cues), TypeError);
  }
  const input = [{ start: 0, end: 1, shape: "open" }];
  const timeline = createVisemeTimeline(input);
  input[0].shape = "round";
  assert.equal(visemeAt(timeline, 0.5), "open");
});
