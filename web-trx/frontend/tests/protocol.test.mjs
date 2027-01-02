// node --test tests/protocol.test.mjs. The frame layouts of backend/web_trx/protocol.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { transformSync } from "esbuild";

const source = readFileSync(new URL("../src/lib/net/protocol.ts", import.meta.url), "utf8");
const { code } = transformSync(source, { loader: "ts", format: "esm" });
const p = await import(`data:text/javascript,${encodeURIComponent(code)}`);

test("spectrum row", () => {
  const buf = new ArrayBuffer(30 + 3);
  const v = new DataView(buf);
  v.setUint8(0, 5);
  v.setUint8(1, 2);
  v.setUint32(2, 7, true);
  v.setFloat64(6, 145.5e6, true);
  v.setFloat64(14, 2.4e6, true);
  v.setFloat32(22, -160, true);
  v.setFloat32(26, 0.75, true);
  new Uint8Array(buf, 30).set([0, 100, 255]);
  const f = p.decodeFrame(buf);
  assert.equal(f.kind, "spectrum");
  assert.deepEqual([f.rx, f.generation, f.centerHz, f.spanHz], [2, 7, 145.5e6, 2.4e6]);
  assert.deepEqual([...f.row], [-160, -85, 31.25]);
});

test("audio, mono and stereo", () => {
  for (const [type, channels] of [[2, 1], [4, 2]]) {
    const buf = new ArrayBuffer(6 + 4);
    const v = new DataView(buf);
    v.setUint8(0, type);
    v.setUint8(1, 1);
    v.setUint32(2, 16000, true);
    v.setInt16(6, -2, true);
    v.setInt16(8, 3, true);
    const f = p.decodeFrame(buf);
    assert.deepEqual([f.kind, f.rx, f.sampleRateHz, f.channels, [...f.pcm16]], ["audio", 1, 16000, channels, [-2, 3]]);
  }
});

test("unknown and short frames are ignored", () => {
  assert.equal(p.decodeFrame(new ArrayBuffer(0)), null);
  assert.equal(p.decodeFrame(new Uint8Array([5, 1, 0]).buffer), null);
  assert.equal(p.decodeFrame(new Uint8Array([99, 0, 0, 0, 0, 0]).buffer), null);
});

test("microphone frame and decimation", () => {
  const frame = p.encodeTxAudio(48000, new Int16Array([1, -1]));
  assert.deepEqual([...frame], [3, 0x80, 0xbb, 0, 0, 1, 0, 0xff, 0xff]);
  assert.deepEqual([...p.decimate(new Int16Array([3, 6, 9, 10, 10, 10, 5]), 3)], [6, 10]);
});
