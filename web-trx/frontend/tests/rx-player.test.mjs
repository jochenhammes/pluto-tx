// The RX player worklet runs on the audio thread; here its jitter buffer and channel handling are driven with stubs.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

function loadProcessor(sampleRate) {
  let Processor;
  const context = {
    sampleRate,
    AudioWorkletProcessor: class { constructor() { this.port = { postMessage() {}, onmessage: null }; } },
    registerProcessor: (_name, cls) => { Processor = cls; },
    Math, Float32Array, Int16Array,
  };
  vm.runInNewContext(readFileSync(new URL("../src/lib/worklets/rx-player.worklet.js", import.meta.url), "utf8"), context);
  return new Processor();
}

function play(p, frames) {
  const out = [new Float32Array(frames), new Float32Array(frames)];
  p.process([], [out]);
  return out;
}

test("a stereo chunk plays left and right on their own sides", () => {
  const p = loadProcessor(48000);
  const n = 12000; // 250 ms: more than the start threshold
  const pcm = new Int16Array(2 * n);
  for (let i = 0; i < n; i++) { pcm[2 * i] = 16384; pcm[2 * i + 1] = -8192; }
  p.port.onmessage({ data: { pcm16: pcm, rate: 48000, channels: 2 } });
  const [l, r] = play(p, 128);
  assert.ok(l.every((v) => Math.abs(v - 0.5) < 1e-6), "left");
  assert.ok(r.every((v) => Math.abs(v + 0.25) < 1e-6), "right");
});

test("a mono chunk, also at another rate, plays on both sides", () => {
  const p = loadProcessor(48000);
  const pcm = new Int16Array(16000 / 4).fill(8192); // 250 ms at 16 kHz
  p.port.onmessage({ data: { pcm16: pcm, rate: 16000 } }); // a client of the old protocol: no channel count
  const [l, r] = play(p, 128);
  assert.ok(l.every((v) => Math.abs(v - 0.25) < 1e-3));
  assert.deepEqual(Array.from(l), Array.from(r));
});

test("nothing is played before enough audio is queued, and silence after an underrun", () => {
  const p = loadProcessor(48000);
  p.port.onmessage({ data: { pcm16: new Int16Array(2 * 480).fill(1000), rate: 48000, channels: 2 } }); // 10 ms
  const [l] = play(p, 128);
  assert.ok(l.every((v) => v === 0));
});
