class ReceiverAudio extends AudioWorkletProcessor {
  constructor() {
    super();
    // Fixed storage avoids growing/slicing arrays on the audio render thread.
    this.samples = new Float32Array(65536); this.mask = this.samples.length - 1;
    this.rate = 24000; this.head = 0; this.tail = 0; this.position = 0;
    this.started = false; this.target = .16; this.underruns = 0;
    this.port.onmessage = ({data}) => {
      if (data.reset) { this.head = this.tail = 0; this.position = 0; this.started = false; this.target = .16; return; }
      if (Number.isFinite(data.rate) && data.rate >= 8000 && data.rate <= 96000) this.rate = data.rate;
      if (data.pcm) {
        const view = new DataView(data.pcm);
        for (let i = 0; i + 1 < view.byteLength; i += 2) {
          this.samples[this.tail & this.mask] = view.getInt16(i, true) / 32768;
          this.tail++;
          if (this.tail - this.head >= this.samples.length) { this.head++; this.position = 0; }
        }
        // Keep the original latency bounds while reusing fixed storage.
        if (this.tail - this.head > this.rate * .35) {
          this.head = this.tail - Math.floor(this.rate * this.target); this.position = 0;
        }
      }
    };
  }
  process(inputs, outputs) {
    const out = outputs[0][0]; if (!out) return true;
    if (!this.started && this.tail - this.head > this.rate * this.target) this.started = true;
    const step = this.rate / sampleRate;
    for (let i = 0; i < out.length; i++) {
      if (!this.started) { out[i] = 0; continue; }
      if (this.head + 1 >= this.tail) {
        out[i] = 0; this.started = false; this.position = 0;
        this.underruns++;
        continue;
      }
      const first = this.samples[this.head & this.mask], second = this.samples[(this.head + 1) & this.mask];
      out[i] = first * (1 - this.position) + second * this.position;
      this.position += step;
      const advance = Math.floor(this.position); this.head += advance; this.position -= advance;
    }
    return true;
  }
}
registerProcessor('receiver-audio', ReceiverAudio);
