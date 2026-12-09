/* tune.c - the tune player (dgk/tune.h): a tune's MIDI file read into its messages, timed in microseconds, which go
 * to dgk's music (dgk/midi.h) a little ahead of their time. From Fifth Wheel's music.c (its playlist stays there). */
#include "dgk/tune.h"
#include "dgk/midi.h"
#include <stdlib.h>
#include <string.h>

/* ---- the tune ---------------------------------------------------------------- */

typedef struct mev {
    uint32_t us;                     /* from the tune's start */
    uint8_t st, d1, d2;
} mev;

static mev evs[DGK_TUNE_EVENTS];
static int nev, pos, playing;
static uint32_t loop_us;
static uint64_t t0;                  /* the tune's start, this time round, on the caller's clock */
static int part_vol[16] = { 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100 };
static uint8_t tune_cc7[16] = { 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100, 100 };

typedef struct tev {
    uint32_t tick;
    int order;
    uint8_t st, d1, d2;
    uint32_t tempo;                  /* st 0xFF: a tempo, microseconds a beat */
} tev;

static int cmp_tev(const void *a, const void *b)
{
    const tev *x = a, *y = b;
    if (x->tick != y->tick)
        return x->tick < y->tick ? -1 : 1;
    return x->order - y->order;
}

static uint32_t rd32(const unsigned char *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

int dgk_tune_load(const unsigned char *d, unsigned int size)
{
    static tev t[DGK_TUNE_EVENTS];
    unsigned int at = 14, i;
    int nt = 0, tracks, division, k;
    uint32_t end = 0, tempo = 500000, last_tick = 0;
    double us = 0;
    playing = 0;
    nev = 0;
    loop_us = 0;
    if (size < 14 || memcmp(d, "MThd", 4) || rd32(d + 4) != 6)
        return -1;
    tracks = d[10] << 8 | d[11];
    division = d[12] << 8 | d[13];
    if (division <= 0 || division >= 0x8000)
        return -1;
    for (k = 0; k < tracks && at + 8 <= size; k++) {
        uint32_t len = rd32(d + at + 4), p = at + 8, stop = at + 8 + len, tick = 0;
        uint8_t run = 0;
        if (memcmp(d + at, "MTrk", 4) || stop > size)
            return -1;
        while (p < stop) {
            uint32_t delta = 0;
            uint8_t st;
            do
                delta = delta << 7 | (d[p] & 0x7F);
            while ((d[p++] & 0x80) && p < stop);
            tick += delta;
            st = d[p];
            if (st & 0x80)
                p++;
            else
                st = run;
            if (st == 0xFF) {                        /* a meta event: the tempo kept, the rest passed over */
                uint8_t type = d[p++];
                uint32_t mlen = 0;
                do
                    mlen = mlen << 7 | (d[p] & 0x7F);
                while ((d[p++] & 0x80) && p < stop);
                if (type == 0x51 && mlen == 3 && nt < DGK_TUNE_EVENTS) {
                    t[nt].tick = tick;
                    t[nt].order = nt;
                    t[nt].st = 0xFF;
                    t[nt].tempo = (uint32_t)d[p] << 16 | (uint32_t)d[p + 1] << 8 | d[p + 2];
                    nt++;
                }
                if (type == 0x2F && tick > end)
                    end = tick;
                p += mlen;
            } else if (st == 0xF0 || st == 0xF7) {   /* sysex: passed over */
                uint32_t slen = 0;
                do
                    slen = slen << 7 | (d[p] & 0x7F);
                while ((d[p++] & 0x80) && p < stop);
                p += slen;
            } else {
                int n = (st & 0xF0) == 0xC0 || (st & 0xF0) == 0xD0 ? 1 : 2;
                run = st;
                if (nt < DGK_TUNE_EVENTS) {
                    t[nt].tick = tick;
                    t[nt].order = nt;
                    t[nt].st = st;
                    t[nt].d1 = d[p];
                    t[nt].d2 = n == 2 ? d[p + 1] : 0;
                    nt++;
                }
                p += (uint32_t)n;
            }
        }
        if (tick > end)
            end = tick;
        at = stop;
    }
    qsort(t, (size_t)nt, sizeof t[0], cmp_tev);
    for (i = 0; i < (unsigned int)nt; i++) {
        us += (double)(t[i].tick - last_tick) * tempo / division;
        last_tick = t[i].tick;
        if (t[i].st == 0xFF) {
            tempo = t[i].tempo;
            continue;
        }
        evs[nev].us = (uint32_t)us;
        evs[nev].st = t[i].st;
        evs[nev].d1 = t[i].d1;
        evs[nev].d2 = t[i].d2;
        nev++;
    }
    us += (double)(end - last_tick) * tempo / division;
    loop_us = (uint32_t)us;
    return nev > 0 && loop_us > 0 ? 0 : -1;
}

int dgk_tune_events(void)
{
    return nev;
}

uint32_t dgk_tune_loop_us(void)
{
    return loop_us;
}

/* ---- playing -------------------------------------------------------------- */

static uint32_t ms(uint64_t us)
{
    return (uint32_t)(us / 1000u);
}

/* A channel volume as the part's volume has it (exactly as written at 100). */
static uint8_t part_scaled(int c, uint8_t v)
{
    return part_vol[c] == 100 ? v : (uint8_t)(v * part_vol[c] / 100);
}

void dgk_tune_start(uint64_t at)
{
    int c;
    if (nev <= 0 || loop_us == 0)
        return;
    /* Every channel as General MIDI starts it (each tune sets its programs and volumes at its start). */
    for (c = 0; c < 16; c++) {
        dgk_midi_send(ms(at), (uint8_t)(0xB0 | c), 121, 0);   /* the controllers reset */
        dgk_midi_send(ms(at), (uint8_t)(0xE0 | c), 0, 64);    /* no bend */
        tune_cc7[c] = 100;
    }
    pos = 0;
    t0 = at;
    playing = 1;
}

int dgk_tune_update(uint64_t now)
{
    if (!playing)
        return 0;
    while (pos < nev) {
        const mev *e = &evs[pos];
        uint8_t d2 = e->d2;
        if (t0 + e->us > now + DGK_TUNE_AHEAD_US)
            return 0;
        if ((e->st & 0xF0) == 0xB0 && e->d1 == 7) {
            tune_cc7[e->st & 15] = e->d2;
            d2 = part_scaled(e->st & 15, e->d2);
        }
        dgk_midi_send(ms(t0 + e->us), e->st, e->d1, d2);
        pos++;
    }
    return t0 + loop_us <= now + DGK_TUNE_AHEAD_US;
}

void dgk_tune_again(void)
{
    t0 += loop_us;
    pos = 0;
}

uint64_t dgk_tune_end_us(void)
{
    return t0 + loop_us;
}

void dgk_tune_stop(void)
{
    playing = 0;
}

int dgk_tune_playing(void)
{
    return playing;
}

void dgk_tune_part_volume(int channel, int percent, uint64_t now)
{
    if (channel < 0 || channel > 15)
        return;
    part_vol[channel] = DGK_CLAMP(percent, 0, 100);
    if (playing)
        dgk_midi_send(ms(now), (uint8_t)(0xB0 | channel), 7, part_scaled(channel, tune_cc7[channel]));
}

int dgk_tune_channel(const dgk_tune *t, const char *part)
{
    int i;
    for (i = 0; t && i < t->nparts; i++)
        if (!strcmp(t->parts[i].name, part))
            return t->parts[i].channel;
    return -1;
}
