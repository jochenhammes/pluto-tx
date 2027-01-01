// SPDX-License-Identifier: GPL-3.0-only
/*
 * The synthetic signals of upstream's dmr_test.c, written to a buffer instead of the decoder, for tests/test_dmr.py.
 * The voice bits are random: the speech decoder gets something to do, but no speech.
 */
#include <stdint.h>

#include "packets.h"

struct packet_log pluto_capture_log; /* transmit() clears the log: not the decoder's */

#define dmr_feed pluto_capture_feed
#define dmr_reset pluto_capture_reset
#define dmr_test pluto_capture_test
#define packet_log pluto_capture_log
#include "dmr_test.c"

static int16_t *capture;
static int captured, capacity;

void pluto_capture_feed(const int16_t iq[][2], int n, double middle, double dial)
{
	int i;

	for (i = 0; i < n && captured < capacity; i++, captured++) {
		capture[2 * captured] = iq[i][0];
		capture[2 * captured + 1] = iq[i][1];
	}
}

void pluto_capture_reset(void)
{
}

/*
 * A group call from 1234567 to 2407, color code 5, with talker alias and position, as a repeater (slot 1, a text
 * message in slot 2) or in direct mode. @out: max pairs of I and Q at 100 kS/s, amplitude 100, 300 Hz above the
 * channel. Return: number of pairs.
 */
int pluto_dmr_testsignal(int repeater, int16_t *out, int max)
{
	static const uint8_t alias1[9] = { 4, 0, 1 << 6 | 13 << 1, 'R', 'a', 'd', 'i', 'o', ' ' };
	static const uint8_t alias2[9] = { 5, 0, '1', ',', ' ', 'T', 'e', 's', 't' };
	int i;

	capture = out;
	capacity = max;
	captured = 0;
	srand(1);
	if (repeater) {
		tx.repeater = true;
		put_lc(2, DMR_LC_HEADER, call_lc, 0x96);
		for (i = 0; i < 4; i++)
			put_voice(4 + 12 * i, i == 1 ? alias1 : i == 2 ? alias2 : call_lc);
		put_lc(52, DMR_TERMINATOR, call_lc, 0x99);
		put_message(7, "in the other slot");
	} else {
		put_lc(0, DMR_LC_HEADER, call_lc, 0x96);
		put_voice(2, call_lc);
		put_voice(14, alias1);
		put_voice(26, alias2);
		put_voice(38, call_lc);
		put_lc(50, DMR_TERMINATOR, call_lc, 0x99);
	}
	transmit(5);
	return captured;
}
