// SPDX-License-Identifier: GPL-3.0-only
/*
 * DMR transmit in direct mode (the sync words of a radio), one 60 ms period at a time: the 27.5 ms burst in the first
 * 30 ms, the other timeslot silent. ETSI TS 102 361-1.
 *
 * Channel coding and symbol filter are those of the decoder this is built with (kbeckmann/esp32-multiband-sdr,
 * dmr_fec.c), the speech is coded by the AMBE+2 encoder of mbelib-neo. pluto_tx/dmr_codec.py decides what is sent;
 * here are only the bits and the modulation.
 */
#include <math.h>
#include <stdint.h>
#include <string.h>

#include <mbelib-neo/mbelib.h>

#include "dmr_fec.h"

double dmr_pulse(double t); /* dmr.c: root raised cosine, roll-off 0.2, t in symbols */

#define RATE 48000
#define SPS 10		/* samples per symbol at RATE */
#define PERIOD 2880	/* samples: 60 ms */
#define BURST 132	/* symbols */
#define RAMP 60		/* samples: 1.25 ms, the maximum of the standard */
#define SPAN 8		/* symbols of the filter to each side */
#define OUTER_HZ 1944.0 /* deviation of the symbols +-3 */

#define SYNC_DATA 0xd5d7f77fd757 /* sourced by a radio */
#define SYNC_VOICE 0x7f7d5dd57dfd
#define SLOT_TYPE_HEADER 1
#define SLOT_TYPE_TERMINATOR 2
#define LC_MASK_HEADER 0x96
#define LC_MASK_TERMINATOR 0x99

#define FRAME_SAMPLES 160 /* 20 ms at 8 kHz */
#define FRAME_BITS 72

static mbe_ambe2450_encoder *encoder;
static mbe_parms now, before, enhanced;

/* Return: 0, or -1 without memory for the speech encoder. */
int pluto_dmr_tx_reset(void)
{
	if (!encoder)
		encoder = mbe_ambe2450EncoderAlloc();
	else
		mbe_ambe2450EncoderReset(encoder);
	mbe_initMbeParms(&now, &before, &enhanced);
	return encoder ? 0 : -1;
}

/* @iq: PERIOD complex samples as pairs of floats, amplitude 1. */
static void modulate(const uint8_t *bit, float *iq)
{
	double symbol[BURST], phase = 0, t, f, a, x;
	int i, n, first, last;

	for (i = 0; i < BURST; i++) {
		symbol[i] = bit[2 * i + 1] ? 3 : 1;
		if (bit[2 * i])
			symbol[i] = -symbol[i];
	}
	memset(iq, 0, 2 * PERIOD * sizeof(*iq));
	for (n = 0; n < 2 * RAMP + BURST * SPS; n++) {
		/* The centers of the symbols are at t = 0, 1, ... */
		t = (n - RAMP + .5) / SPS - .5;
		first = ceil(t - SPAN);
		last = floor(t + SPAN);
		f = 0;
		for (i = first < 0 ? 0 : first; i <= last && i < BURST; i++)
			f += symbol[i] * dmr_pulse(t - i);
		phase += 2 * M_PI * f * OUTER_HZ / 3 / RATE;
		a = 1;
		x = n < RAMP ? (n + .5) / RAMP : (2 * RAMP + BURST * SPS - n - .5) / RAMP;
		if (x < 1)
			a = sin(M_PI / 2 * x) * sin(M_PI / 2 * x);
		iq[2 * n] = a * cos(phase);
		iq[2 * n + 1] = a * sin(phase);
	}
}

static void put_sync(uint8_t *bit, uint64_t sync)
{
	bits_put(bit + 108, sync >> 24, 24);
	bits_put(bit + 132, sync & 0xffffff, 24);
}

/*
 * Voice LC header (@terminator 0) or terminator with LC (1).
 * @color: color code, 0 to 15. @lc: 9 bytes of link control.
 */
void pluto_dmr_tx_lc(int terminator, int color, const uint8_t *lc, float *iq)
{
	const uint32_t word = dmr_slot_type_word(color, terminator ? SLOT_TYPE_TERMINATOR : SLOT_TYPE_HEADER);
	uint8_t block[12], info[DMR_INFO], bit[2 * BURST];
	int i;

	memcpy(block, lc, 9);
	dmr_lc_parity(lc, block + 9);
	for (i = 9; i < 12; i++)
		block[i] ^= terminator ? LC_MASK_TERMINATOR : LC_MASK_HEADER;
	dmr_bptc_encode(block, info);

	memcpy(bit, info, 98);
	bits_put(bit + 98, word >> 10, 10);
	put_sync(bit, SYNC_DATA);
	bits_put(bit + 156, word & 0x3ff, 10);
	memcpy(bit + 166, info + 98, 98);
	modulate(bit, iq);
}

/* Interleave the four codewords of a voice frame, the inverse of unpack_frame() in voice.c. */
static void pack_frame(char frame[4][24], uint8_t *bit)
{
	static const int row_bits[4] = { 24, 23, 11, 14 };
	int i, place, row;

	for (i = 0; i < FRAME_BITS; i++) {
		place = i / 4 + (i / 2 % 2) * 36 + (i % 2) * 18;
		for (row = 0; place >= row_bits[row]; row++)
			place -= row_bits[row];
		bit[i] = frame[row][row_bits[row] - 1 - place];
	}
}

/*
 * One voice burst of a superframe.
 * @n: 0 to 5, burst A to F. @lc: the embedded link control, the same for all six.
 * @pcm: 480 samples of speech at 8 kHz, three vocoder frames.
 * Return: 0, or -1 if the speech encoder failed.
 */
int pluto_dmr_tx_voice(int n, int color, const uint8_t *lc, const int16_t *pcm, float *iq)
{
	static const int lcss[6] = { 0, 1, 3, 3, 2, 0 }; /* single, first, continuation, continuation, last, single */
	uint8_t voice[3 * FRAME_BITS], bit[2 * BURST] = { 0 }, raw[128];
	char data[49], frame[4][24];
	uint32_t word;
	int i;

	if (!encoder && pluto_dmr_tx_reset())
		return -1;
	for (i = 0; i < 3; i++) {
		if (mbe_encodeAmbe2450ParmsShort(encoder, pcm + i * FRAME_SAMPLES, data, &now, &before) < 0)
			return -1;
		mbe_moveMbeParms(&now, &before);
		if (mbe_encodeAmbe3600x2450Frame(data, frame) < 0)
			return -1;
		pack_frame(frame, voice + i * FRAME_BITS);
	}
	/* 108 bits of speech on each side, the second frame is split by the middle part. */
	memcpy(bit, voice, 108);
	memcpy(bit + 156, voice + 108, 108);
	if (n == 0) {
		put_sync(bit, SYNC_VOICE);
	} else {
		word = dmr_emb_word(color, lcss[n]);
		bits_put(bit + 108, word >> 8, 8);
		bits_put(bit + 148, word & 0xff, 8);
		if (n < 5) {
			dmr_embedded_lc_encode(lc, raw);
			memcpy(bit + 116, raw + 32 * (n - 1), 32);
		}
	}
	modulate(bit, iq);
	return 0;
}
