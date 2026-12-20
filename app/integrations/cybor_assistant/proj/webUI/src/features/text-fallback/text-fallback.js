export class TextFallback {
  constructor({ fetch = globalThis.fetch, createAudio = () => new Audio(), onState, onReply, onExpression = () => {} }) {
    Object.assign(this, { fetch, createAudio, onState, onReply, onExpression });
    this.sequence = 0;
    this.controller = null;
    this.audio = null;
    this.queue = [];
  }

  stop() {
    this.sequence++;
    this.controller?.abort();
    this.controller = null;
    this.queue = [];
    if (this.audio) {
      this.audio.pause();
      this.audio.removeAttribute('src');
      this.audio.load();
      this.audio = null;
    }
    this.onExpression('neutral');
    this.onState('idle');
  }

  async send(text, character = 'xiaoqing') {
    this.stop();
    const sequence = this.sequence;
    const controller = new AbortController();
    this.controller = controller;
    this.onState('thinking');
    try {
      const response = await this.fetch.call(globalThis, 'api/text-reply-stream', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, character }), signal: controller.signal,
      });
      if (response.ok && response.body?.getReader) {
        await this.readStream(response, sequence);
        return;
      }
      const result = await response.json();
      if (sequence !== this.sequence) return;
      if (!response.ok) {
        this.stop();
        this.onState('error', typeof result.detail === 'string' ? result.detail : '服務暫時無法使用，請重試。');
        return;
      }
      if (typeof result.text !== 'string' || !result.text.trim() || typeof result.audio !== 'string' || !result.audio) throw new Error('服務回應不完整，請重試。');
      this.onReply(result.text);
      const audio = this.createAudio();
      this.audio = audio;
      audio.src = `data:audio/mpeg;base64,${result.audio}`;
      audio.addEventListener('playing', () => { if (sequence === this.sequence) this.onState('playing', audio); });
      for (const event of ['pause', 'waiting']) audio.addEventListener(event, () => { if (sequence === this.sequence) this.onState('waiting'); });
      audio.addEventListener('ended', () => { if (sequence === this.sequence) this.stop(); });
      audio.addEventListener('error', () => { if (sequence === this.sequence) { this.stop(); this.onState('error', '語音播放失敗，請重試。'); } });
      await audio.play();
    } catch (error) {
      if (sequence !== this.sequence) return;
      this.stop();
      this.onState('error', '服務或語音播放暫時無法使用，請重試。');
    }
  }

  async readStream(response, sequence) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '', reply = '', done = false, playing = false, hasAudio = false, expression = 'neutral', currentExpression = 'neutral';
    const audio = this.createAudio();
    this.audio = audio;
    const pump = () => {
      if (sequence !== this.sequence || playing) return;
      if (!this.queue.length) {
        if (done) this.stop();
        return;
      }
      playing = true;
      const segment = this.queue.shift();
      currentExpression = segment.expression;
      audio.src = `data:audio/mpeg;base64,${segment.value}`;
      audio.play().catch(() => {
        if (sequence === this.sequence) { this.stop(); this.onState('error', '語音播放失敗，請重試。'); }
      });
    };
    audio.addEventListener('playing', () => { if (sequence === this.sequence) { this.onExpression(currentExpression); this.onState('playing', audio); } });
    for (const event of ['pause', 'waiting']) audio.addEventListener(event, () => { if (sequence === this.sequence) this.onState('waiting'); });
    audio.addEventListener('ended', () => { playing = false; pump(); });
    audio.addEventListener('error', () => { if (sequence === this.sequence) { this.stop(); this.onState('error', '語音播放失敗，請重試。'); } });
    while (true) {
      const part = await reader.read();
      if (sequence !== this.sequence) { await reader.cancel(); return; }
      buffer += decoder.decode(part.value || new Uint8Array(), { stream: !part.done });
      const lines = buffer.split('\n');
      buffer = lines.pop();
      for (const line of lines) {
        if (!line) continue;
        const event = JSON.parse(line);
        if (event.type === 'text') { reply += event.value; this.onReply(reply, true); }
        else if (event.type === 'expression') expression = event.value;
        else if (event.type === 'audio') {
          hasAudio = true;
          const emotion = event.expression ?? expression;
          this.queue.push({ value: event.value, expression: ['neutral', 'happy', 'sad', 'surprised'].includes(emotion) ? emotion : 'neutral' });
          pump();
        }
        else if (event.type === 'error') throw new Error('stream failed');
        else if (event.type === 'done') {
          if (!reply.trim() || !hasAudio) throw new Error('incomplete stream');
          done = true; this.onReply(reply, false); pump();
        }
      }
      if (part.done) break;
    }
    if (!done || !reply.trim()) throw new Error('incomplete stream');
  }
}
