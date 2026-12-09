/* dgk/tune.h - tunes: standard MIDI files (made from text by tools/tune.c) read into their channel messages,
 * timed in microseconds, and sent through dgk/midi.h a little ahead of their time; looped, or followed at their
 * end by another; each part (a MIDI channel) with a volume of its own set while it plays, which scales the tune's
 * own channel volumes (CC7). One tune at a time, in static tables (no heap). The clock is the caller's (a game's,
 * or its ticks in a test: the same messages every run). Moved from Fifth Wheel's music.c and tools/fwtune.c
 * (Pilot Islands' D34), shared by both games. */
#ifndef DGK_TUNE_H
#define DGK_TUNE_H

#include "dgk/base.h"

#define DGK_TUNE_EVENTS   16384         /* a tune's channel messages at most */
#define DGK_TUNE_AHEAD_US 150000        /* messages go this far ahead of their time (a slow frame's worth) */

/* A part: its name in the tune's text, its MIDI channel (0-15). */
typedef struct dgk_tune_part {
    const char *name;
    int channel;
} dgk_tune_part;

/* A tune built into a game (tools/tune.c's C file, with -parts: its parts too). */
typedef struct dgk_tune {
    const char *name;
    const unsigned char *data;          /* a standard MIDI file */
    unsigned int size;
    const dgk_tune_part *parts;
    int nparts;
} dgk_tune;

/* A standard MIDI file (format 0 or 1, ticks a beat) read into the player, its loop the longest track's end:
 * 0, or -1 if it is not one (nothing plays then). */
int      dgk_tune_load(const unsigned char *smf, unsigned int size);
int      dgk_tune_events(void);
uint32_t dgk_tune_loop_us(void);
/* From its start at at_us: every channel's controllers reset and its bend centred there first. */
void     dgk_tune_start(uint64_t at_us);
/* Sends what falls due before now_us + DGK_TUNE_AHEAD_US; 1 if its loop's end is due too (then dgk_tune_again
 * goes round from there, or the caller loads another and starts it at dgk_tune_end_us()), else 0. */
int      dgk_tune_update(uint64_t now_us);
void     dgk_tune_again(void);
uint64_t dgk_tune_end_us(void);
void     dgk_tune_stop(void);           /* nothing more sent (dgk_midi_panic silences what sounds) */
int      dgk_tune_playing(void);
/* A part's volume, 0-100 (100: as written), from now_us: its channel volume (CC7) sent again, scaled, and the
 * tune's later ones scaled likewise; kept across tunes until set again. */
void     dgk_tune_part_volume(int channel, int percent, uint64_t now_us);
int      dgk_tune_channel(const dgk_tune *t, const char *part);   /* its channel, or -1 */

#endif
