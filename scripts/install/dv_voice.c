// SPDX-License-Identifier: GPL-3.0-or-later
/*
 * The vocoders of D-STAR and C4FM (V/D mode 2), part of libplutodv.so (./install.sh digital). Speech in and out as
 * 160 samples of 16 bit at 8 kHz (20 ms), the coded frame as one byte per bit:
 *
 *   PLUTO_DV_DSTAR  72 bits as on the air: AMBE 3600x2400 with its FEC and interleave
 *   PLUTO_DV_YSF    49 bits of AMBE+2 parameters; the protection around them belongs to the C4FM frame
 *                   (pluto_tx/ysf_codec.py)
 *
 * Every encoder and decoder has its own state, unlike the DMR part of the library.
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include <mbelib-neo/mbelib.h>

#define PLUTO_DV_DSTAR 0
#define PLUTO_DV_YSF 1

struct pluto_dv {
	int codec;
	mbe_ambe2400_encoder *encoder_2400;
	mbe_ambe2450_encoder *encoder_2450;
	mbe_parms now, before, enhanced;
};

void pluto_dv_free(struct pluto_dv *v)
{
	if (!v)
		return;
	mbe_ambe2400EncoderFree(v->encoder_2400);
	mbe_ambe2450EncoderFree(v->encoder_2450);
	free(v);
}

static struct pluto_dv *new_state(int codec)
{
	struct pluto_dv *v;

	if (codec != PLUTO_DV_DSTAR && codec != PLUTO_DV_YSF)
		return NULL;
	v = calloc(1, sizeof(*v));
	if (!v)
		return NULL;
	v->codec = codec;
	mbe_initMbeParms(&v->now, &v->before, &v->enhanced);
	return v;
}

struct pluto_dv *pluto_dv_encoder_new(int codec)
{
	struct pluto_dv *v = new_state(codec);

	if (!v)
		return NULL;
	if (codec == PLUTO_DV_DSTAR)
		v->encoder_2400 = mbe_ambe2400EncoderAlloc();
	else
		v->encoder_2450 = mbe_ambe2450EncoderAlloc();
	if (!v->encoder_2400 && !v->encoder_2450) {
		free(v);
		return NULL;
	}
	return v;
}

struct pluto_dv *pluto_dv_decoder_new(int codec)
{
	return new_state(codec);
}

/* Forget the past, before a new transmission. */
void pluto_dv_reset(struct pluto_dv *v)
{
	mbe_ambe2400EncoderReset(v->encoder_2400);
	mbe_ambe2450EncoderReset(v->encoder_2450);
	mbe_initMbeParms(&v->now, &v->before, &v->enhanced);
}

/* @bits: 72 (D-STAR) or 49 (YSF). Return: 0, or -1 if the speech encoder failed. */
int pluto_dv_encode(struct pluto_dv *v, const int16_t *pcm, uint8_t *bits)
{
	char data[49], frame[4][24];
	unsigned char bytes[9];
	int i;

	if (v->codec == PLUTO_DV_DSTAR) {
		if (!v->encoder_2400 || mbe_encodeAmbe2400ParmsShort(v->encoder_2400, pcm, data, &v->now, &v->before) < 0)
			return -1;
		mbe_moveMbeParms(&v->now, &v->before);
		if (mbe_encodeAmbe3600x2400Frame(data, frame) < 0 || mbe_encodeDStarDVData((const char (*)[24])frame, bytes) < 0)
			return -1;
		for (i = 0; i < 72; i++)
			bits[i] = bytes[i / 8] >> (i % 8) & 1; /* in air order: the least significant bit first */
	} else {
		if (!v->encoder_2450 || mbe_encodeAmbe2450ParmsShort(v->encoder_2450, pcm, data, &v->now, &v->before) < 0)
			return -1;
		mbe_moveMbeParms(&v->now, &v->before);
		for (i = 0; i < 49; i++)
			bits[i] = data[i] & 1;
	}
	return 0;
}

/* Return: the number of bit errors the FEC saw (0 for YSF, which has none here), or -1 with silence in @pcm. */
int pluto_dv_decode(struct pluto_dv *v, const uint8_t *bits, int16_t *pcm)
{
	char data[49], frame[4][24];
	unsigned char bytes[9] = { 0 };
	int i, errors;

	if (v->codec == PLUTO_DV_DSTAR) {
		for (i = 0; i < 72; i++)
			bytes[i / 8] |= (bits[i] & 1) << (i % 8);
		errors = mbe_decodeDStarDVData(bytes, frame);
		if (errors >= 0)
			errors = mbe_processAmbe3600x2400Frame(pcm, NULL, (const char (*)[24])frame, data, &v->now, &v->before,
							       &v->enhanced);
	} else {
		for (i = 0; i < 49; i++)
			data[i] = bits[i] & 1;
		errors = mbe_processAmbe2450Data(pcm, NULL, data, &v->now, &v->before, &v->enhanced);
	}
	if (errors < 0)
		memset(pcm, 0, 160 * sizeof(*pcm));
	return errors < 0 ? -1 : errors;
}
