// SPDX-License-Identifier: GPL-3.0-only
/*
 * C interface of libplutodmr.so, the DMR receiver of pluto_advanced_rx (see pluto_advanced_rx/dmr_ctypes.py).
 * Built by ./install.sh dmr together with the decoder of kbeckmann/esp32-multiband-sdr (pinned in
 * packaging/components.lock). dmr.c is included rather than linked, for the state of the two timeslots, which
 * upstream keeps static.
 *
 * The decoder has global state: one instance per process, called from one thread.
 */
#include "dmr.c"

#include <locale.h>

/* Copied from demod.c of the same project, which brings all its other modes with it. */
static double bessel_i0(double x)
{
	double sum = 1, t = 1;
	int k;

	for (k = 1; k < 30; k++) {
		t *= x / 2 / k;
		sum += t * t;
	}
	return sum;
}

double kaiser(double u)
{
	if (u * u >= 1)
		return 0;
	return bessel_i0(7 * sqrt(1 - u * u)) / bessel_i0(7);
}

static unsigned int read_at; /* log entries already handed out */

void pluto_dmr_reset(void)
{
	dmr_reset();
	read_at = packet_log.n;
}

/*
 * @iq: n pairs of I and Q, any scale, 100 kS/s, the channel at 0 Hz. @khz_: tuned frequency, for the log.
 * The loop of dmr_feed() with float samples: its int16 input would quantize weak signals.
 */
void pluto_dmr_feed(const float *iq, int n, double khz_)
{
	unsigned int k;
	int i;

	khz = khz_;
	for (i = 0; i < n; i++, now++) {
		raw[now % RING] = channel_sample(&channel, iq[2 * i] + I * iq[2 * i + 1], 0);
		level[now % RING] = matched_filter(now);
	}
	for (; looked + LAG < now; looked++) {
		search(looked);
		for (k = 0; k < ARRAY_SIZE(slots); k++)
			follow_slot(&slots[k], looked);
	}
}

/* n samples of speech at 48 kHz, silence where there is none. Return: number of speech samples. */
int pluto_dmr_audio(float *out, int n)
{
	int i, have = 0;

	for (i = 0; i < n; i++) {
		if (voice_sample(&out[i]))
			have++;
		else
			out[i] = 0;
	}
	return have;
}

/*
 * JSON wants a decimal point. Qt sets the process locale from the environment, and printf() then writes "0,5" in
 * German for one: format numbers in the C locale, for this thread only.
 */
static locale_t c_numbers(void)
{
	static locale_t c;

	if (!c)
		c = newlocale(LC_NUMERIC_MASK, "C", (locale_t)0);
	return c;
}

/* The next log entry as a JSON object. Return: 0 if there is none. */
int pluto_dmr_next(char *buf, int size)
{
	const struct packet_entry *p;
	struct text out = { .buf = buf, .size = size };
	locale_t before;

	if (read_at > packet_log.n || packet_log.n - read_at > PACKETS)
		read_at = packet_log.n > PACKETS ? packet_log.n - PACKETS : 0;
	if (read_at == packet_log.n)
		return 0;
	p = &packet_log.list[read_at++ % PACKETS];
	before = uselocale(c_numbers());
	text_add(&out, "{\"at\":%.3f,\"khz\":%.3f,\"info\":\"", p->at, p->khz);
	text_add_quoted(&out, p->info);
	text_add(&out, "\",\"text\":\"");
	text_add_quoted(&out, p->text);
	text_add(&out, "\",\"crc_ok\":%s", p->crc == CRC_RIGHT ? "true" : "false");
	if (p->has_place)
		text_add(&out, ",\"lat\":%.5f,\"lon\":%.5f", p->lat, p->lon);
	text_add(&out, "}");
	uselocale(before);
	return 1;
}

/* The active timeslots as a JSON array. */
void pluto_dmr_status(char *buf, int size)
{
	struct text out = { .buf = buf, .size = size };
	const struct slot *s;
	int count = 0;

	text_add(&out, "[");
	for (s = slots; s < slots + ARRAY_SIZE(slots); s++) {
		/* Speech data can look like a sync word once; that slot never shows a color code or a call. */
		if (!s->used || (s->color < 0 && !s->call.on))
			continue;
		text_add(&out, "%s{\"slot\":%d,\"color_code\":%d,\"offset_hz\":%ld,\"repeater\":%s", count++ ? "," : "",
			 s->number, s->color, lrintf(s->sync.mid), json_bool(s->sync.sync && s->sync.sync->repeater));
		if (s->call.on)
			text_add(&out, ",\"from\":%d,\"to\":%d,\"group\":%s,\"encrypted\":%s", s->call.from,
				 s->call.to, json_bool(s->call.group), json_bool(s->secret));
		text_add(&out, "}");
	}
	text_add(&out, "]");
}

int pluto_dmr_has_voice(void)
{
#ifdef HAVE_MBELIB
	return 1;
#else
	return 0;
#endif
}

/* Upstream's self-test with synthetic signals, results on stdout. Return: number of failed tests. */
int pluto_dmr_selftest(void)
{
	const int bad = dmr_test() + voice_test();

	fflush(stdout);
	read_at = packet_log.n;
	return bad;
}
