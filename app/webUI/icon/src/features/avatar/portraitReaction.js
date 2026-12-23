// One media element source per element: the same element is reused for every MP3.
export class PortraitReaction {
  constructor({ render, schedule = callback => globalThis.requestAnimationFrame(callback), cancel = id => globalThis.cancelAnimationFrame(id), analyserFor = null }) {
    Object.assign(this, { render, schedule, cancel, analyserFor });
    this.expression = 'neutral'; this.frame = null; this.context = null;
    this.analysers = new WeakMap();
  }
  prepare() {
    try {
      const Context = globalThis.AudioContext || globalThis.webkitAudioContext;
      if (!this.context && Context) this.context = new Context();
      if (this.context?.state === 'suspended') void this.context.resume().catch(() => {});
    } catch { /* Playback still works without analysis. */ }
  }
  getAnalyser(audio) {
    if (this.analyserFor) return this.analyserFor(audio);
    if (!this.context || this.context.state !== 'running') return null;
    if (this.analysers.has(audio)) return this.analysers.get(audio);
    try {
      const analyser = this.context.createAnalyser();
      analyser.fftSize = 1024;
      const source = this.context.createMediaElementSource(audio);
      source.connect(analyser); analyser.connect(this.context.destination);
      this.analysers.set(audio, analyser);
      return analyser;
    } catch { return null; }
  }
  setExpression(value) {
    this.expression = ['neutral', 'happy', 'sad', 'surprised'].includes(value) ? value : 'neutral';
    this.render({ mouth: 0, expression: this.expression });
  }
  play(audio) {
    if (this.frame !== null) this.cancel(this.frame);
    const analyser = this.getAnalyser(audio);
    if (!analyser || audio.paused || audio.ended) { this.stop(); return; }
    const samples = new Float32Array(analyser.fftSize);
    const tick = () => {
      if (audio.paused || audio.ended || (this.context && this.context.state !== 'running')) { this.stop(); return; }
      try {
        analyser.getFloatTimeDomainData(samples);
        let sum = 0;
        for (const sample of samples) sum += sample * sample;
        this.render({ mouth: Math.min(1, Math.sqrt(sum / samples.length) * 4), expression: this.expression });
        this.frame = this.schedule(tick);
      } catch { this.stop(); }
    };
    tick();
  }
  stop() {
    if (this.frame !== null) this.cancel(this.frame);
    this.frame = null; this.expression = 'neutral';
    this.render({ mouth: 0, expression: 'neutral' });
  }
}

export function bindPortraitPointer(element, render) {
  let pointer = null, startX = 0, startY = 0, zone = '';
  const reset = event => {
    if (pointer === null || event.pointerId !== pointer) return;
    const id = pointer; pointer = null;
    if (element.hasPointerCapture(id)) element.releasePointerCapture(id);
    render({ zone: '', dragging: false, x: 0, y: 0 });
  };
  element.addEventListener('pointerdown', event => {
    if (pointer !== null || event.button !== 0) return;
    const rect = element.getBoundingClientRect();
    const x = (event.clientX - rect.left) / rect.width, y = (event.clientY - rect.top) / rect.height;
    if (x < .15 || x > .85 || y < .1 || y > .95) return;
    zone = y < .65 ? 'face' : 'body'; pointer = event.pointerId;
    startX = event.clientX; startY = event.clientY;
    element.setPointerCapture(pointer);
    render({ zone, dragging: false, x: 0, y: 0 });
  });
  element.addEventListener('pointermove', event => {
    if (event.pointerId !== pointer) return;
    const x = Math.max(-16, Math.min(16, (event.clientX - startX) * .15));
    const y = Math.max(-16, Math.min(16, (event.clientY - startY) * .15));
    render({ zone, dragging: Math.hypot(event.clientX - startX, event.clientY - startY) > 5, x, y });
  });
  for (const name of ['pointerup', 'pointercancel', 'lostpointercapture']) element.addEventListener(name, reset);
  return () => { if (pointer !== null) reset({ pointerId: pointer }); };
}
