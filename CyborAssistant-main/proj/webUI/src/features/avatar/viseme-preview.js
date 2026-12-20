import { createVisemeTimeline, visemeAt } from './viseme-timeline.js';

// The audio element is the clock; never advance animation from wall time.
export function createVisemePreview(audio, cues, render, frames = globalThis) {
  const timeline = createVisemeTimeline(cues);
  let frame = null;
  let disposed = false;
  const cancel = () => {
    if (frame !== null) frames.cancelAnimationFrame(frame);
    frame = null;
  };
  const draw = () => {
    frame = null;
    if (disposed || audio.paused || audio.ended) return;
    render(visemeAt(timeline, audio.currentTime));
    frame = frames.requestAnimationFrame(draw);
  };
  const play = () => { cancel(); draw(); };
  const pause = () => { cancel(); render('closed'); };
  const seek = () => {
    if (!audio.paused && !audio.ended) render(visemeAt(timeline, audio.currentTime));
  };
  audio.addEventListener('play', play);
  audio.addEventListener('pause', pause);
  audio.addEventListener('ended', pause);
  audio.addEventListener('waiting', pause);
  audio.addEventListener('playing', play);
  audio.addEventListener('seeking', seek);
  render('closed');
  return {
    stop() { audio.pause(); audio.currentTime = 0; pause(); },
    dispose() {
      disposed = true;
      pause();
      audio.removeEventListener('play', play);
      audio.removeEventListener('pause', pause);
      audio.removeEventListener('ended', pause);
      audio.removeEventListener('waiting', pause);
      audio.removeEventListener('playing', play);
      audio.removeEventListener('seeking', seek);
    },
  };
}
