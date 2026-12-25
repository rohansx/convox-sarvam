// Turns the microphone into 16 kHz, 16-bit mono and posts it 0.1 s at a time.
class Mic extends AudioWorkletProcessor {
  constructor() {
    super();
    this.step = sampleRate / 16000;
    this.sum = 0;
    this.count = 0;
    this.next = this.step;
    this.seen = 0;
    this.out = new Int16Array(1600);
    this.filled = 0;
  }

  process([input]) {
    const samples = input[0];
    if (!samples) return true;
    for (const s of samples) {
      this.sum += s;
      this.count++;
      if (++this.seen < this.next) continue;
      const v = Math.max(-1, Math.min(1, this.sum / this.count)); // averaging is the low-pass
      this.out[this.filled++] = v * 32767;
      this.sum = this.count = 0;
      this.seen -= this.next;
      this.next = this.step;
      if (this.filled === this.out.length) {
        this.port.postMessage(this.out.slice().buffer);
        this.filled = 0;
      }
    }
    return true;
  }
}
registerProcessor("mic", Mic);
