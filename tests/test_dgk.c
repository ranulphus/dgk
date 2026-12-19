/* test_dgk.c - the kit's own checks (make test): the main loop driven by a
 * fake platform (no SDL, no GL), so its input handling is checked tick by
 * tick, the vector helpers, the music (GLOS's FM driver on ymfm) and the network (loopback). */
#include "dgk/app.h"
#include "dgk/cfg.h"
#include "dgk/midi.h"
#include "dgk/tune.h"
#include "dgk/mix.h"
#include "dgk/net.h"
#include "dgk/path.h"
#include "dgk/log.h"
#include "dgk/vec.h"
#include "dgk/model.h"
#include "dgk/modelrender.h"
#include <math.h>
#include <stdlib.h>
#include "plat.h"
#include <stdio.h>
#include <string.h>

static int checks, failures;

#define CHECK(cond, ...)                                                                                  \
    do {                                                                                                  \
        checks++;                                                                                         \
        if (!(cond)) {                                                                                    \
            failures++;                                                                                   \
            printf("FAIL %s:%d: ", __FILE__, __LINE__);                                                   \
            printf(__VA_ARGS__);                                                                          \
            printf("\n");                                                                                 \
        }                                                                                                 \
    } while (0)

/* ---- The fake platform: events queued for given frames ------------------ */

#define W 320
#define H 240

static struct fake_ev { uint32_t frame; plat_event e; } script[64];
static int nscript, next_ev, relative_calls, last_relative = -1, text_on;
static uint32_t frame_no;
static uint64_t now_us;

static void at(uint32_t frame, plat_event e)
{
    script[nscript].frame = frame;
    script[nscript].e = e;
    nscript++;
}
static plat_event move(int x, int y, int dx, int dy)
{
    plat_event e = { PLAT_EV_MOUSE_MOVE, 0, 0, x, y, dx, dy, NULL };
    return e;
}
static plat_event ev(int type, int key, int value, const char *name)
{
    plat_event e = { type, key, value, 0, 0, 0, 0, name };
    return e;
}

static int asked_colour, asked_stencil, asked_samples;   /* plat_config's at the last open */
int plat_open(const plat_config *c, int *width, int *height)
{
    asked_colour = c->colour_bits;
    asked_stencil = c->stencil_bits;
    asked_samples = c->samples;
    *width = W;
    *height = H;
    return 0;
}
void plat_close(void) {}
void plat_pump(void) {}
int plat_next_event(plat_event *e)
{
    while (next_ev < nscript && script[next_ev].frame <= frame_no) {
        const struct fake_ev *f = &script[next_ev++];
        if (f->e.type == PLAT_EV_TEXT && !text_on)
            continue;                                /* as SDL: text only while it is on */
        *e = f->e;
        return 1;
    }
    return 0;
}
void plat_swap(void)
{
    frame_no++;
    now_us += 1000000 / 60;
}
/* A clock read low through one frame (glitch_frame, by glitch_us): DJGPP's uclock does, a few times a minute
 * (its PIT and the BIOS's tick count read out of step). */
static uint32_t glitch_frame = 0xFFFFFFFFu;
static uint64_t glitch_us;
uint64_t plat_now_us(void) { return frame_no == glitch_frame ? now_us - glitch_us : now_us; }
int plat_snapshot(const char *name) { DGK_UNUSED(name); return 0; }
void plat_audio_open(void) {}
void plat_audio_close(void) {}
int plat_audio_underruns(int *u, int *c) { *u = *c = 0; return 0; }
void plat_audio_lock(void) {}
void plat_audio_unlock(void) {}
const char *plat_describe(void) { return "fake"; }
int plat_modes(int (*wh)[2], int max) { DGK_UNUSED(wh); DGK_UNUSED(max); return 0; }
int plat_mode_colours(int width, int height) { return width == W && height == H ? DGK_COLOUR_16 | DGK_COLOUR_32 : 0; }
void plat_screen_bits(int *colour, int *depth, int *stencil)
{
    *colour = asked_colour == 32 ? 32 : 16;
    *depth = asked_colour == 32 ? 24 : 16;
    *stencil = asked_colour == 32 ? asked_stencil : 0;   /* (as DOS-GL's cards: a stencil at 32-bit only) */
}
int plat_screen_samples(void) { return asked_colour == 32 ? asked_samples : 0; }   /* (as the X1650: 32-bit only) */
void *plat_gl_proc(const char *name) { DGK_UNUSED(name); return NULL; }
void plat_vsync(int on) { DGK_UNUSED(on); }
int plat_mouse_present(void) { return 0; }
void plat_mouse_relative(int on) { relative_calls++; last_relative = on; }
void plat_mouse_cursor(int show) { DGK_UNUSED(show); }
void plat_text_input(int on) { text_on = on; }

/* What app.c needs from modules that draw or time (gfx.c, bench.c). */
uint32_t dgk_gfx_tris, dgk_gfx_draws;
void dgk_bench_begin(const char *test, int warmup) { DGK_UNUSED(test); DGK_UNUSED(warmup); }
void dgk_bench_end(const char *status, const char *notes) { DGK_UNUSED(status); DGK_UNUSED(notes); }
void dgk_bench_frame(uint32_t us, uint32_t tris) { DGK_UNUSED(us); DGK_UNUSED(tris); }

/* ---- A game that keeps what each tick saw ------------------------------- */

#define TICKS 12
static dgk_app_state seen[TICKS];

static void tick(void *u)
{
    DGK_UNUSED(u);
    if (dgk_app.ticks < TICKS)
        seen[dgk_app.ticks] = dgk_app;
    if (dgk_app.ticks == 5)
        dgk_text_input(1);                           /* text from frame 6 on */
    if (dgk_app.ticks == 8) {
        dgk_mouse_relative(1);
        dgk_text_input(0);
    }
}

static void loop_input(void)
{
    static const char long_text[] = "this piece is far too long to fit in one tick";
    char *argv[] = { (char *)"test", (char *)"-fixed", (char *)"-frames", (char *)"12", NULL };
    dgk_app_desc d;
    memset(&d, 0, sizeof d);
    d.title = "test_dgk";
    d.tick = tick;

    at(0, move(100, 50, 10, 0));
    at(0, move(105, 50, 5, 0));
    at(1, ev(PLAT_EV_KEY_DOWN, DGK_KEY_SPACE, 0, NULL));
    at(2, ev(PLAT_EV_MOUSE_DOWN, DGK_MOUSE_LEFT, 0, NULL));
    at(4, ev(PLAT_EV_MOUSE_UP, DGK_MOUSE_LEFT, 0, NULL));
    at(4, ev(PLAT_EV_MOUSE_DOWN, 7, 0, NULL));        /* a button the kit doesn't keep */
    at(5, ev(PLAT_EV_WHEEL, 0, 1, NULL));
    at(5, ev(PLAT_EV_WHEEL, 0, 1, NULL));
    at(5, ev(PLAT_EV_TEXT, 0, 0, "lost"));            /* text input still off */
    at(6, ev(PLAT_EV_TEXT, 0, 0, "ab"));
    at(6, ev(PLAT_EV_TEXT, 0, 0, "c"));
    at(7, ev(PLAT_EV_TEXT, 0, 0, long_text));
    at(7, ev(PLAT_EV_TEXT, 0, 0, "d"));
    at(9, move(-5, 9999, -3, 4));
    at(10, ev(PLAT_EV_TEXT, 0, 0, "off"));            /* text input off again at tick 8 */

    CHECK(dgk_app_run(&d, NULL, 4, argv) == 0, "dgk_app_run failed");
    CHECK(dgk_app.ticks == 12, "%lu ticks", (unsigned long)dgk_app.ticks);
    CHECK(asked_colour == 0 && dgk_app.colour_bits == 16 && dgk_app.depth_bits == 16,
          "unasked, the platform's own depth: asked %d, got %d/%d", asked_colour, dgk_app.colour_bits,
          dgk_app.depth_bits);
    CHECK(dgk_app_mode_colours(W, H) == (DGK_COLOUR_16 | DGK_COLOUR_32) && dgk_app_mode_colours(1, 1) == 0,
          "the depths on offer at a size");

    CHECK(seen[0].mouse_present && seen[0].mouse_x == 105 && seen[0].mouse_y == 50,
          "tick 0: present %d at %d,%d", seen[0].mouse_present, seen[0].mouse_x, seen[0].mouse_y);
    CHECK(seen[0].mouse_dx == 15 && seen[0].mouse_dy == 0, "tick 0: motion %d,%d", seen[0].mouse_dx,
          seen[0].mouse_dy);
    CHECK(seen[1].mouse_dx == 0 && seen[1].mouse_x == 105, "tick 1: motion %d, x %d", seen[1].mouse_dx,
          seen[1].mouse_x);
    CHECK(seen[1].key_pressed[DGK_KEY_SPACE] && seen[1].key_down[DGK_KEY_SPACE], "tick 1: Space");
    CHECK(seen[2].mouse_pressed[DGK_MOUSE_LEFT] && seen[2].mouse_down[DGK_MOUSE_LEFT], "tick 2: left pressed");
    CHECK(!seen[3].mouse_pressed[DGK_MOUSE_LEFT] && seen[3].mouse_down[DGK_MOUSE_LEFT], "tick 3: left held");
    CHECK(!seen[4].mouse_down[DGK_MOUSE_LEFT], "tick 4: left up");
    CHECK(seen[5].mouse_wheel == 2 && seen[6].mouse_wheel == 0, "wheel %d then %d", seen[5].mouse_wheel,
          seen[6].mouse_wheel);
    CHECK(seen[5].text[0] == 0, "tick 5: text '%s' before text input", seen[5].text);
    CHECK(!strcmp(seen[6].text, "abc"), "tick 6: text '%s'", seen[6].text);
    CHECK(!strcmp(seen[7].text, "d"), "tick 7: text '%s' (the long piece dropped)", seen[7].text);
    CHECK(seen[8].text[0] == 0, "tick 8: text '%s'", seen[8].text);
    CHECK(seen[9].mouse_relative && relative_calls == 1 && last_relative == 1, "relative mode");
    CHECK(seen[9].mouse_x == 0 && seen[9].mouse_y == H - 1 && seen[9].mouse_dx == -3 && seen[9].mouse_dy == 4,
          "tick 9: clamped to %d,%d, motion %d,%d", seen[9].mouse_x, seen[9].mouse_y, seen[9].mouse_dx,
          seen[9].mouse_dy);
    CHECK(seen[10].text[0] == 0, "tick 10: text '%s' after text input ended", seen[10].text);
}

/* -colour 32: the platform is asked for it, and dgk_app says what the screen got. */
static void colour(void)
{
    char *argv[] = { (char *)"test", (char *)"-fixed", (char *)"-frames", (char *)"1", (char *)"-colour",
                     (char *)"32", NULL };
    dgk_app_desc d;
    memset(&d, 0, sizeof d);
    d.title = "test_dgk";
    d.tick = tick;
    CHECK(dgk_app_run(&d, NULL, 6, argv) == 0, "dgk_app_run -colour 32 failed");
    CHECK(asked_colour == 32 && dgk_app.colour_bits == 32 && dgk_app.depth_bits == 24,
          "-colour 32: asked %d, got %d/%d", asked_colour, dgk_app.colour_bits, dgk_app.depth_bits);
    CHECK(asked_stencil == 0 && dgk_app.stencil_bits == 0, "no stencil unasked: %d", dgk_app.stencil_bits);
    {
        char *argv2[] = { (char *)"test", (char *)"-fixed", (char *)"-frames", (char *)"1", (char *)"-colour",
                          (char *)"32", (char *)"-stencil", (char *)"8", NULL };
        CHECK(dgk_app_run(&d, NULL, 8, argv2) == 0, "dgk_app_run -stencil 8 failed");
        CHECK(asked_stencil == 8 && dgk_app.stencil_bits == 8, "-stencil 8: asked %d, got %d", asked_stencil,
              dgk_app.stencil_bits);
        CHECK(asked_samples == 0 && dgk_app.samples == 0, "no multisampling unasked: %d", dgk_app.samples);
    }
    {
        char *argv3[] = { (char *)"test", (char *)"-fixed", (char *)"-frames", (char *)"1", (char *)"-colour",
                          (char *)"32", (char *)"-samples", (char *)"4", NULL };
        char *argv4[] = { (char *)"test", (char *)"-fixed", (char *)"-frames", (char *)"1", (char *)"-samples",
                          (char *)"4", NULL };
        CHECK(dgk_app_run(&d, NULL, 8, argv3) == 0, "dgk_app_run -samples 4 failed");
        CHECK(asked_samples == 4 && dgk_app.samples == 4, "-samples 4 at 32-bit: asked %d, got %d", asked_samples,
              dgk_app.samples);
        CHECK(dgk_app_run(&d, NULL, 6, argv4) == 0, "dgk_app_run -samples 4 at 16-bit failed");
        CHECK(asked_samples == 4 && dgk_app.samples == 0, "-samples 4 at 16-bit: the closest, none: %d",
              dgk_app.samples);
    }
}

/* The clock read back (not fixed ticks: the real loop): the same ticks as without, no frame time wrapped. */
static uint32_t clock_ticks, clock_worst;

static void clock_tick(void *u)
{
    DGK_UNUSED(u);
    clock_ticks++;
    clock_worst = DGK_MAX(clock_worst, dgk_app.frame_us);
}

static void clock_back(void)
{
    char *argv[] = { (char *)"test", (char *)"-frames", (char *)"60", NULL };
    dgk_app_desc d;
    uint32_t plain;
    memset(&d, 0, sizeof d);
    d.title = "test_dgk";
    d.tick = clock_tick;
    memset(&dgk_app, 0, sizeof dgk_app);             /* (as a program starts: the runs before ended it) */
    frame_no = 0;
    clock_ticks = clock_worst = 0;
    CHECK(dgk_app_run(&d, NULL, 3, argv) == 0, "dgk_app_run, the clock steady, failed");
    plain = clock_ticks;
    CHECK(plain >= 58 && clock_worst <= 1000000 / 60 + 1, "steady: %lu ticks in 60 frames, the worst %lu us",
          (unsigned long)plain, (unsigned long)clock_worst);
    memset(&dgk_app, 0, sizeof dgk_app);
    frame_no = 0;
    clock_ticks = clock_worst = 0;
    glitch_frame = 20;
    glitch_us = 55000;                               /* (a PIT tick's worth: 54.9 ms) */
    CHECK(dgk_app_run(&d, NULL, 3, argv) == 0, "dgk_app_run, the clock read back, failed");
    glitch_frame = 0xFFFFFFFFu;
    CHECK(clock_ticks == plain, "read back: %lu ticks, steady %lu", (unsigned long)clock_ticks,
          (unsigned long)plain);
    CHECK(clock_worst <= 2 * (1000000 / 60) + 1 && dgk_app.frame_us <= 2 * (1000000 / 60) + 1,
          "read back: the worst frame %lu us, the last %lu", (unsigned long)clock_worst,
          (unsigned long)dgk_app.frame_us);
    CHECK(dgk_now_us() >= now_us - 1, "dgk_now_us %llu behind the clock %llu", (unsigned long long)dgk_now_us(),
          (unsigned long long)now_us);
}

static void vectors(void)
{
    dgk_d3 far = dgk_d3_make(1.0e12 + 1.5, -2.0e11, 3.25), eye = dgk_d3_make(1.0e12, -2.0e11 - 0.5, 0.0);
    dgk_v3 r = dgk_d3_rel(far, eye);
    dgk_v3 z = dgk_v3_cross(dgk_v3_make(1, 0, 0), dgk_v3_make(0, 1, 0));
    dgk_d3 zd = dgk_d3_cross(dgk_d3_make(1, 0, 0), dgk_d3_make(0, 1, 0));
    dgk_d3 n = dgk_d3_norm(dgk_d3_make(3, 0, 4)), zero = dgk_d3_norm(dgk_d3_make(0, 0, 0));
    dgk_d3 mid = dgk_d3_lerp(dgk_d3_make(0, 0, 0), dgk_d3_make(2, 4, 6), 0.5);
    CHECK(r.x == 1.5f && r.y == 0.5f && r.z == 3.25f, "relative %g %g %g", r.x, r.y, r.z);
    CHECK(z.x == 0 && z.y == 0 && z.z == 1 && zd.z == 1.0, "cross");
    CHECK(fabs(n.x - 0.6) < 1e-15 && fabs(n.z - 0.8) < 1e-15 && fabs(dgk_d3_len(n) - 1.0) < 1e-15, "norm %g %g",
          n.x, n.z);
    CHECK(zero.x == 0 && zero.y == 0 && zero.z == 0, "the zero vector normalised");
    CHECK(mid.x == 1 && mid.y == 2 && mid.z == 3, "lerp");
    CHECK(dgk_d3_dist(dgk_d3_make(1, 2, 3), dgk_d3_make(4, 6, 3)) == 5.0, "dist");
    CHECK(dgk_v3_len(dgk_v3_norm(dgk_v3_make(0, 3, 4))) > 0.9999f, "v3 norm");
    CHECK(DGK_KEY_LETTER('W') == 26 && DGK_KEY_DIGIT(0) == DGK_KEY_0 && DGK_KEY_DIGIT(1) == DGK_KEY_1 &&
              DGK_KEY_FN(12) == DGK_KEY_F12,
          "key names");
}

/* The music: a General MIDI flute's A (440 Hz) through GLOS's FM driver and instruments on the emulated OPL3,
 * out of the mixer. */
static double tone(const int16_t *pcm, int n, double hz, uint32_t rate)   /* its power at hz, Goertzel's */
{
    double k = 2.0 * cos(2.0 * 3.14159265358979 * hz / rate), s1 = 0, s2 = 0, s0;
    int i;
    for (i = 0; i < n; i++) {
        s0 = pcm[i] + k * s1 - s2;
        s2 = s1;
        s1 = s0;
    }
    return (s1 * s1 + s2 * s2 - k * s1 * s2) / ((double)n * n);
}

static double rms(const int16_t *pcm, int n)
{
    double e = 0;
    int i;
    for (i = 0; i < n; i++)
        e += (double)pcm[i] * pcm[i];
    return sqrt(e / n);
}

static void music(void)
{
    static int16_t pcm[22050];
    uint32_t h1, n1;
    double on, a4, a5, below, quiet;
    dgk_mix_init(22050);
    CHECK(dgk_midi_open(DGK_MIDI_OFF) == DGK_MIDI_OFF, "OFF opened something");
    CHECK(dgk_midi_open(DGK_MIDI_MPU) == DGK_MIDI_OFF, "an MPU-401 off DOS");
    CHECK(dgk_midi_open(DGK_MIDI_AUTO) == DGK_MIDI_FM, "no FM chip: %s", dgk_midi_name());
    dgk_midi_send(0, 0xC0, 73, 0);                   /* the flute */
    dgk_midi_send(10, 0x90, 69, 110);                /* A, 440 Hz */
    dgk_midi_send(600, 0x80, 69, 0);
    dgk_midi_service(0);
    dgk_mix_render(pcm, 2205);                       /* 100 ms: not yet due */
    quiet = rms(pcm, 2205);
    dgk_midi_service(100);
    dgk_mix_render(pcm, 2205);                       /* the attack */
    dgk_mix_render(pcm, 8820);                       /* 400 ms of it */
    on = rms(pcm, 8820);
    a4 = tone(pcm, 8820, 440, 22050);
    a5 = tone(pcm, 8820, 880, 22050);
    below = tone(pcm, 8820, 415.3, 22050);
    CHECK(quiet < 1.0, "sound before the note: rms %.1f", quiet);
    CHECK(on > 300, "the note too quiet: rms %.1f", on);
    CHECK(a4 > 20 * below && a4 > a5, "not an A: 440 Hz %.0f, 415 Hz %.0f, 880 Hz %.0f", a4, below, a5);
    dgk_midi_service(700);
    dgk_mix_render(pcm, 22050);                      /* off: the release, then silence */
    CHECK(rms(pcm + 17640, 4410) < 2.0, "still sounding after its release: rms %.1f", rms(pcm + 17640, 4410));
    h1 = dgk_midi_hash(), n1 = dgk_midi_count();
    CHECK(n1 == 3, "%u messages counted", (unsigned)n1);
    dgk_midi_send(800, 0x90, 60, 100);               /* a note at half volume: quieter by 6 dB or so */
    dgk_midi_volume(50);
    dgk_midi_service(800);
    dgk_mix_render(pcm, 4410);
    dgk_mix_render(pcm, 8820);
    on = rms(pcm, 8820);
    dgk_midi_panic();
    dgk_mix_render(pcm, 22050);
    CHECK(rms(pcm + 17640, 4410) < 2.0, "sounding after a panic: rms %.1f", rms(pcm + 17640, 4410));
    CHECK(on > 50, "half volume silent: rms %.1f", on);
    CHECK(dgk_midi_hash() != h1 && dgk_midi_count() == 4, "the hash or count did not move");
    dgk_midi_close();
    CHECK(!strcmp(dgk_midi_name(), "none"), "closed, yet %s", dgk_midi_name());
}

static void paths(void)
{
    CHECK(!strcmp(dgk_path(DGK_DATA, "WORLD.PAK"), "WORLD.PAK"), "data here: %s", dgk_path(DGK_DATA, "WORLD.PAK"));
    CHECK(!strcmp(dgk_path(DGK_USER, "GAME.CFG"), "game.cfg"), "user here: %s", dgk_path(DGK_USER, "GAME.CFG"));
    dgk_path_dir(DGK_DATA, "build/data");
    dgk_path_dir(DGK_USER, "/tmp/x");
    CHECK(!strcmp(dgk_path(DGK_DATA, "WORLD.PAK"), "build/data/WORLD.PAK"), "data: %s",
          dgk_path(DGK_DATA, "WORLD.PAK"));
    CHECK(!strcmp(dgk_path(DGK_USER, "CAREER.DAT"), "/tmp/x/career.dat"), "user: %s", dgk_path(DGK_USER, "CAREER.DAT"));
    dgk_path_dir(DGK_DATA, NULL);
    dgk_path_dir(DGK_USER, NULL);
    CHECK(!strcmp(dgk_out_dir(), "out"), "the host's out directory: %s", dgk_out_dir());
}

/* The network (dgk/net.h) on the host, loopback only: no LAN needed, a second or less. */
static void network(void)
{
    char a[20], buf[16];
    uint32_t from = 0;
    int port, s, t, n, from_port = 0, k, server_saw = 0, client_saw = 0;
    ENetAddress addr;
    ENetHost *server, *client;
    ENetEvent ev;
    CHECK(dgk_net_status() == DGK_NET_OK, "the host's network: status %d", dgk_net_status());
    CHECK(dgk_net_start() == 0, "ENet did not start");
    dgk_net_addr(DGK_NET_LOOPBACK, a, sizeof a);
    CHECK(!strcmp(a, "127.0.0.1"), "loopback as %s", a);
    s = dgk_udp_open(DGK_UDP_ANY);      /* (a free port of the system's: two runs at once don't share one) */
    port = dgk_udp_port(s);
    CHECK(s >= 0 && port > 0, "no UDP port bound (%d, port %d)", s, port);
    t = dgk_udp_open(0);
    CHECK(t >= 0, "no UDP sender");
    CHECK(dgk_udp_recv(s, buf, sizeof buf, NULL, NULL, 0) == 0, "a datagram before any was sent");
    CHECK(dgk_udp_send(t, DGK_NET_LOOPBACK, port, "ping", 4) == 4, "send failed");
    n = dgk_udp_recv(s, buf, sizeof buf, &from, &from_port, 500);
    CHECK(n == 4 && !memcmp(buf, "ping", 4) && from == DGK_NET_LOOPBACK && from_port > 0,
          "got %d bytes from %08x:%d", n, (unsigned)from, from_port);
    dgk_udp_close(t);
    dgk_udp_close(s);
    /* ENet over loopback: a server and a client connect, each told by dgk_net_service */
    addr.host = ENET_HOST_ANY;
    addr.port = 0;                      /* (the system's choice: ENet reads it back into the host's address) */
    server = enet_host_create(&addr, 2, 1, 0, 0);
    client = enet_host_create(NULL, 1, 1, 0, 0);
    CHECK(server && client && server->address.port, "ENet hosts not made");
    if (server && client) {
        addr.port = server->address.port;
        enet_address_set_host(&addr, "127.0.0.1");
        CHECK(enet_host_connect(client, &addr, 1, 0) != NULL, "no peer");
        for (k = 0; k < 100 && !(server_saw && client_saw); k++) {
            if (dgk_net_service(server, &ev, 5) > 0 && ev.type == ENET_EVENT_TYPE_CONNECT)
                server_saw = 1;
            if (dgk_net_service(client, &ev, 5) > 0 && ev.type == ENET_EVENT_TYPE_CONNECT)
                client_saw = 1;
        }
        CHECK(server_saw && client_saw, "ENet over loopback: server %d, client %d", server_saw, client_saw);
    }
    if (client)
        enet_host_destroy(client);
    if (server)
        enet_host_destroy(server);
}

/* A tune (dgk/tune.h): a made-up MIDI file's messages sent at their times (the log, DGK_MIDI_LOG), its loop's end
 * told and gone round, a part's volume sent again scaled and its next CC7 scaled too. */
static void tunes(void)
{
    static const unsigned char smf[] = {
        'M', 'T', 'h', 'd', 0, 0, 0, 6, 0, 0, 0, 1, 0, 96,
        'M', 'T', 'r', 'k', 0, 0, 0, 23,
        0x00, 0xFF, 0x51, 0x03, 0x07, 0xA1, 0x20,           /* 120 beats a minute */
        0x00, 0xB0, 7, 100,                                 /* channel 1's volume */
        0x00, 0x90, 60, 100,                                /* middle C */
        0x60, 0x80, 60, 0,                                  /* off a beat on: 0.5 s */
        0x60, 0xFF, 0x2F, 0x00,                             /* the end a beat later: 1 s */
    };
    static const dgk_tune_part parts[] = { { "melody", 0 }, { "drums", 9 } };
    const dgk_tune t = { "test", smf, sizeof smf, parts, 2 };
    const char *path = "build/tune_test.log";
    char line[64];
    unsigned long at;
    unsigned st, d1, d2;
    int n = 0, cc7_50 = 0, last_cc7_at = -1, offs = 0;
    FILE *f;
    remove(path);
    setenv("DGK_MIDI_LOG", path, 1);
    CHECK(dgk_midi_open(DGK_MIDI_AUTO) != DGK_MIDI_OFF, "nothing to play a tune on");
    CHECK(dgk_tune_load(smf, 13) == -1 && !dgk_tune_playing(), "a short file was taken");
    CHECK(dgk_tune_load(smf, sizeof smf) == 0, "the tune did not load");
    CHECK(dgk_tune_events() == 3 && dgk_tune_loop_us() == 1000000, "%d events, %u us a loop", dgk_tune_events(),
          (unsigned)dgk_tune_loop_us());
    dgk_tune_start(0);
    CHECK(dgk_tune_update(0) == 0, "the end told at once");
    CHECK(dgk_tune_update(400000) == 0, "the end told at 0.4 s");
    CHECK(dgk_tune_update(900000) == 1, "the end not told at 0.9 s (it is due by 1.05 s)");
    dgk_tune_again();
    CHECK(dgk_tune_end_us() == 2000000, "the second time round ends at %lu us", (unsigned long)dgk_tune_end_us());
    CHECK(dgk_tune_update(900000) == 0, "the end told again at once");
    dgk_tune_part_volume(0, 50, 950000);
    dgk_tune_update(1400000);
    dgk_tune_update(1900000);
    dgk_tune_again();
    dgk_tune_update(1900000);
    dgk_tune_stop();
    CHECK(dgk_tune_update(5000000) == 0 && !dgk_tune_playing(), "it played on, stopped");
    dgk_tune_part_volume(0, 100, 5000000);
    CHECK(dgk_tune_channel(&t, "drums") == 9 && dgk_tune_channel(&t, "bass") == -1, "the parts' channels");
    dgk_midi_close();
    unsetenv("DGK_MIDI_LOG");
    f = fopen(path, "r");
    CHECK(f != NULL, "no log at %s", path);
    while (f && fgets(line, sizeof line, f))
        if (sscanf(line, "%lu %x %x %x", &at, &st, &d1, &d2) == 4) {
            n++;
            if (st == 0x80) {
                offs++;
                CHECK(at == 500 || at == 1500, "a note off at %lu ms", at);
            }
            if (st == 0xB0 && d1 == 7) {
                last_cc7_at = (int)at;
                cc7_50 += d2 == 50;
            }
        }
    if (f)
        fclose(f);
    /* the resets (32); twice round (3 events each) and the third's first two (its note off not due by 2.05 s);
     * and the part's volume once */
    CHECK(n == 32 + 8 + 1 && offs == 2, "%d messages logged, %d note offs", n, offs);
    CHECK(cc7_50 == 2 && last_cc7_at == 2000, "the part's volume: %d at half, the last at %d ms", cc7_50,
          last_cc7_at);
}

/* The x87's square root rounded to float against the host's sqrtf (correctly rounded): every float's bits in steps
 * of 97 (22 million of them, every exponent) and the awkward ones. The whole range was compared once, 2026-12-11. */
static void x87_sqrt(void)
{
#if defined(__GNUC__) && (defined(__i386__) || defined(__x86_64__))
    static const float odd[] = { 0.0f, 1.0f, 2.0f, 0.25f, 1e-45f, 1.17549435e-38f, 3.40282347e38f, 16777215.0f };
    uint32_t u, diff = 0, n = 0;
    size_t i;
    for (u = 0; u < 0x7F800000u; u += 97, n++) {
        float x, a, b;
        memcpy(&x, &u, 4);
        a = dgk_x87_sqrtf(x);
        b = sqrtf(x);
        diff += memcmp(&a, &b, 4) != 0;
    }
    for (i = 0; i < DGK_ARRAY_LEN(odd); i++) {
        float a = dgk_x87_sqrtf(odd[i]), b = sqrtf(odd[i]);
        diff += memcmp(&a, &b, 4) != 0;
    }
    CHECK(diff == 0, "the x87's sqrt differs from sqrtf for %lu of %lu floats", (unsigned long)diff,
          (unsigned long)n);
#endif
}

/* Which lines are errors, which on DOS go to stderr as well (log.c): the tag up to the first space ending -ERROR or
 * -FAIL, and no other. */
static void error_lines(void)
{
    CHECK(dgk_log_is_error("FW-ERROR OpenGL: no full screen") && dgk_log_is_error("FW-FAIL start the platform"),
          "FW-ERROR and FW-FAIL lines are errors");
    CHECK(dgk_log_is_error("EV-ERROR x") && dgk_log_is_error("FW-FAIL"), "any game's tag; a tag alone");
    CHECK(!dgk_log_is_error("FW-WARN no audio: FW-ERROR") && !dgk_log_is_error("FW-START 640x480") &&
              !dgk_log_is_error("FW-ERRORS x") && !dgk_log_is_error("ERROR") && !dgk_log_is_error(""),
          "warnings, other tags and an -ERROR past the tag are not");
}

/* ---- Models (dgk/model.h; the pack made by tools/mdl from tests/models/test.mdl) --------------------------- */

static float wheel_roll(const dgk_models *lib, const char *wheel, float fwd_out[3])
{
    const dgk_model *m = dgk_model_find(lib, "cart");
    dgk_model_pose p;
    float world[DGK_MODEL_NODES_MAX][12], top[3] = { 0, 0.3f, 0 }, model_fwd[3] = { 0, 0, 1 }, at[3], d = 0;
    int w = dgk_model_node_index(m, wheel), k;
    dgk_model_pose_rest(m, &p);
    p.hint[w] = 90;                     /* a quarter turn, rolling forward */
    dgk_model_pose_world(m, &p, world);
    /* the wheel's top (in the model's terms, turned into the game's), after the turn: where it went from the hub */
    for (k = 0; k < 3; k++)
        at[k] = lib->basis[k * 3 + 1] * top[1];
    for (k = 0; k < 3; k++)
        fwd_out[k] = world[w][k * 3] * at[0] + world[w][k * 3 + 1] * at[1] + world[w][k * 3 + 2] * at[2];
    /* it should point forward: the game's forward is the basis' third column */
    for (k = 0; k < 3; k++) {
        float want = lib->basis[k * 3 + 2] * model_fwd[2] * 0.3f;
        d = fabsf(fwd_out[k] - want) > d ? fabsf(fwd_out[k] - want) : d;
    }
    return d;
}

/* Two libs' meshes the same: vertices (positions and normals equal as numbers: a turned -0 is 0), indices */
static int same_geometry(const dgk_models *a, const dgk_models *b)
{
    uint32_t i, j;
    int k;
    if (a->nmeshes != b->nmeshes)
        return 0;
    for (i = 0; i < a->nmeshes; i++) {
        const dgk_model_mesh *p = &a->meshes[i], *q = &b->meshes[i];
        if (p->nv != q->nv || p->nidx != q->nidx || memcmp(p->idx, q->idx, p->nidx * sizeof *p->idx))
            return 0;
        for (j = 0; j < p->nv; j++) {
            for (k = 0; k < 3; k++)
                if (p->v[j].pos[k] != q->v[j].pos[k] || p->v[j].nrm[k] != q->v[j].nrm[k])
                    return 0;
            if (memcmp(p->v[j].uv, q->v[j].uv, sizeof p->v[j].uv) || memcmp(p->v[j].rgba, q->v[j].rgba, 4))
                return 0;
        }
    }
    return 1;
}

static int inside(const void *p, const void *buf, size_t n)
{
    return (const uint8_t *)p >= (const uint8_t *)buf && (const uint8_t *)p < (const uint8_t *)buf + n;
}

static size_t slurp(const char *path, uint8_t *buf, size_t cap)
{
    FILE *f = fopen(path, "rb");
    size_t n = f ? fread(buf, 1, cap, f) : 0;
    if (f)
        fclose(f);
    return n;
}

static void models(void)
{
    static const float fw_basis[9] = { 0, 0, 1, 0, 1, 0, 1, 0, 0 };     /* right -> +z, up -> +y, forward -> +x */
    const char *path = "build/test_models.pak";
    dgk_models lib, fw, mem;
    const dgk_model *cart, *walker;
    const dgk_model_mesh *ms;
    float out[3];
    int crate, k;
    CHECK(dgk_models_load(&lib, path, NULL) == 0, "%s didn't load (make test makes it)", path);
    if (!lib.nmodels)
        return;
    cart = dgk_model_find(&lib, "cart");
    walker = dgk_model_find(&lib, "walker");
    CHECK(cart && walker && dgk_model_find(&lib, "shapes") && !dgk_model_find(&lib, "nothing"), "models by name");
    if (!cart || !walker)
        return;
    CHECK(cart->nnodes == 6 && cart->npoints == 3 && cart->nmaterials == 4, "cart: %u nodes, %u points, %u materials",
          (unsigned)cart->nnodes, (unsigned)cart->npoints, (unsigned)cart->nmaterials);
    CHECK(dgk_model_node_index(cart, "wheel_fl") > 0 && dgk_model_node_index(cart, "wheel_br") > 0, "mirrored nodes");
    CHECK(cart->budget[0] == 300 && cart->budget[3] == 900, "budgets %u %u", (unsigned)cart->budget[0],
          (unsigned)cart->budget[3]);
    crate = dgk_model_node_index(cart, "crate");
    CHECK(crate > 0 && cart->nodes[crate].hidden, "the crate hidden");
    CHECK(dgk_model_mesh_at(cart, crate, 0) == NULL && dgk_model_mesh_at(cart, crate, 1) != NULL,
          "the crate from Medium up only");
    ms = dgk_model_mesh_at(cart, 0, 3);
    CHECK(ms && ms->nidx % 3 == 0 && ms->nruns >= 2, "the body's mesh");
    if (ms) {                           /* every triangle wound outward: its winding's normal along its corners' */
        uint32_t t, bad = 0;
        for (t = 0; t < ms->nidx; t += 3) {
            const float *a = ms->v[ms->idx[t]].pos, *b = ms->v[ms->idx[t + 1]].pos, *c = ms->v[ms->idx[t + 2]].pos;
            const float *vn = ms->v[ms->idx[t]].nrm;
            float u[3], w[3], n[3];
            for (k = 0; k < 3; k++) {
                u[k] = b[k] - a[k];
                w[k] = c[k] - a[k];
            }
            n[0] = u[1] * w[2] - u[2] * w[1];
            n[1] = u[2] * w[0] - u[0] * w[2];
            n[2] = u[0] * w[1] - u[1] * w[0];
            if (n[0] * vn[0] + n[1] * vn[1] + n[2] * vn[2] <= 0)
                bad++;
        }
        CHECK(bad == 0, "%u of %u triangles wound inward", (unsigned)bad, (unsigned)(ms->nidx / 3));
    }
    {
        float hitch[3] = { 0, 0.5f, -1.6f }, wrong[3] = { 0, 0.5f, 1.6f };
        CHECK(dgk_model_check_point(cart, "hitch", hitch, 0.001f) == 0, "the hitch where the game has it");
        CHECK(dgk_model_check_point(cart, "hitch", wrong, 0.001f) == -1, "a hitch elsewhere reported");
        CHECK(dgk_model_point_find(cart, "lamp_l") && dgk_model_point_find(cart, "lamp_l")->pos[0] < 0, "lamp_l left");
    }
    CHECK(wheel_roll(&lib, "wheel_fr", out) < 1e-4f && wheel_roll(&lib, "wheel_fl", out) < 1e-4f,
          "a wheel spun +90 rolls forward (the models' frame): top now at %.3f %.3f %.3f", out[0], out[1], out[2]);
    {                                   /* a clip: symmetric, smooth, blended */
        dgk_model_pose p;
        int walk = dgk_model_clip_index(walker, "walk"), tl = dgk_model_node_index(walker, "thigh_l"),
            tr = dgk_model_node_index(walker, "thigh_r");
        CHECK(walk >= 0 && tl > 0 && tr > 0, "the walk and its thighs");
        dgk_model_pose_rest(walker, &p);
        dgk_model_pose_clip(walker, &p, walk, 0, 1);
        CHECK(fabsf(p.ang[tl][1] - 25) < 1e-4f && fabsf(p.ang[tr][1] + 25) < 1e-4f,
              "at 0: left thigh %.2f, right %.2f (half a cycle behind)", p.ang[tl][1], p.ang[tr][1]);
        dgk_model_pose_rest(walker, &p);
        dgk_model_pose_clip(walker, &p, walk, 1.125f, 1);
        CHECK(fabsf(p.ang[tl][1] - 12.5f) < 1e-3f, "at 1.125 (looped, smooth): %.3f", p.ang[tl][1]);
        dgk_model_pose_rest(walker, &p);
        dgk_model_pose_clip(walker, &p, walk, 0, 0.5f);
        CHECK(fabsf(p.ang[tl][1] - 12.5f) < 1e-4f, "half blended: %.3f", p.ang[tl][1]);
        dgk_model_pose_rest(walker, &p);
        dgk_model_pose_clip(walker, &p, walk, 0.5f, 1);
        CHECK(fabsf(p.root[1] - 0.02f) < 1e-4f, "the root's bob %.4f", p.root[1]);
    }
    /* the same pack in a right-handed game's frame (Fifth Wheel's: +x forward, +z right): a mirror at load */
    CHECK(dgk_models_load(&fw, path, fw_basis) == 0 && fw.mirror, "loaded in Fifth Wheel's frame (a mirror)");
    if (fw.nmodels) {
        const dgk_model *fc = dgk_model_find(&fw, "cart");
        const dgk_model_mesh *fm = dgk_model_mesh_at(fc, 0, 3);
        const dgk_model_point *lamp = dgk_model_point_find(fc, "lamp_l");
        CHECK(wheel_roll(&fw, "wheel_fr", out) < 1e-4f && wheel_roll(&fw, "wheel_fl", out) < 1e-4f,
              "a wheel spun +90 rolls forward in the game's frame too: top at %.3f %.3f %.3f", out[0], out[1], out[2]);
        CHECK(lamp && lamp->pos[2] < 0 && lamp->pos[0] > 1.4f, "lamp_l on the game's left (-z), forward (+x)");
        if (fm && ms) {
            uint32_t t, bad = 0;
            for (t = 0; t < fm->nidx; t += 3) {
                const float *a = fm->v[fm->idx[t]].pos, *b = fm->v[fm->idx[t + 1]].pos, *c = fm->v[fm->idx[t + 2]].pos;
                float u[3], w[3], n[3];
                for (k = 0; k < 3; k++) {
                    u[k] = b[k] - a[k];
                    w[k] = c[k] - a[k];
                }
                n[0] = u[1] * w[2] - u[2] * w[1];
                n[1] = u[2] * w[0] - u[0] * w[2];
                n[2] = u[0] * w[1] - u[1] * w[0];
                if (n[0] * fm->v[fm->idx[t]].nrm[0] + n[1] * fm->v[fm->idx[t]].nrm[1] +
                    n[2] * fm->v[fm->idx[t]].nrm[2] <= 0)
                    bad++;
            }
            CHECK(bad == 0, "mirrored: %u triangles wound inward", (unsigned)bad);
        }
        dgk_models_free(&fw);
    }
    {                                   /* the same from memory (a pack linked in) */
        static uint8_t buf[1 << 20], fwbuf[1 << 20];
        const char *fwpath = "build/test_models_fw.pak";
        size_t n = slurp(path, buf, sizeof buf), fn = slurp(fwpath, fwbuf, sizeof fwbuf);
        dgk_models fb;
        CHECK(n > 0 && dgk_models_load_mem(&mem, buf, (uint32_t)n, NULL) == 0 && mem.nmodels == lib.nmodels &&
              !memcmp(mem.verts, lib.verts, sizeof(dgk_model_vertex)), "loaded from memory");
        if (mem.nmodels)
            dgk_models_free(&mem);
        /* used where it is (dgk_models_open_mem): no copy of the pack, nor of its vertices in the models' frame */
        CHECK(dgk_models_open_mem(&mem, buf, (uint32_t)n, NULL) == 0 && !mem.own_geometry &&
              inside(mem.verts, buf, n) && inside(mem.idx, buf, n) && same_geometry(&mem, &lib), "used in place");
        if (mem.nmodels)
            dgk_models_free(&mem);
        /* turned into Fifth Wheel's frame: in a pack of the lib's own, there; in one linked in, into copies */
        CHECK(dgk_models_load(&fw, path, fw_basis) == 0 && !fw.own_geometry && inside(fw.verts, fw.pak.data,
              fw.pak.size), "a loaded pack's vertices turned where they are");
        CHECK(dgk_models_open_mem(&mem, buf, (uint32_t)n, fw_basis) == 0 && mem.own_geometry &&
              same_geometry(&mem, &fw), "a linked pack's vertices turned into copies, the pack not written");
        if (mem.nmodels)
            dgk_models_free(&mem);
        /* made in Fifth Wheel's frame (mdl.py build --basis, MBAS): used where they are, the same vertices */
        CHECK(fn > 0 && dgk_models_open_mem(&fb, fwbuf, (uint32_t)fn, fw_basis) == 0 && fb.mirror &&
              !fb.own_geometry && inside(fb.verts, fwbuf, fn) && same_geometry(&fb, &fw),
              "%s made in the game's frame, used in place", fwpath);
        if (fb.nmodels)
            dgk_models_free(&fb);
        CHECK(dgk_models_open_mem(&fb, fwbuf, (uint32_t)fn, NULL) == 0 && same_geometry(&fb, &lib),
              "%s turned back into the models' frame", fwpath);
        if (fb.nmodels)
            dgk_models_free(&fb);
        if (fw.nmodels)
            dgk_models_free(&fw);
        buf[100] ^= 1;
        CHECK(dgk_models_load_mem(&mem, buf, (uint32_t)n, NULL) == -1 &&
              dgk_models_open_mem(&mem, buf, (uint32_t)n, NULL) == -1, "a damaged pack refused");
    }
    dgk_models_free(&lib);
}

/* ---- the renderer's colours, bit for bit the games' own (2026-12-15) -------------------------------------------- */

static uint32_t rng = 12345;
static float frand(void)                    /* -1 .. 1 */
{
    rng = rng * 1103515245u + 12345u;
    return (float)((rng >> 8) & 0xffff) / 32767.5f - 1.0f;
}

static void unit3(float v[3])
{
    float l = sqrtf(v[0] * v[0] + v[1] * v[1] + v[2] * v[2]);
    v[0] /= l, v[1] /= l, v[2] /= l;
}

/* Pilot Islands' craft.c model_draw, a vertex (as it was, 2026-12-15). */
static void pi_vertex(const float sun[3], const float amb_rgb[3], const float sun_rgb[3], const float n[3],
                      const uint8_t rgba[4], int painted, int unlit, const float *livery, uint8_t out[4])
{
    float hx = sun[0], hy = sun[1] + 1, hz = sun[2], hl, sun_k, wx = n[0], wy = n[1], wz = n[2], d, h;
    int k;
    hl = sqrtf(hx * hx + hy * hy + hz * hz);
    hx /= hl;
    hy /= hl;
    hz /= hl;
    sun_k = (sun_rgb[0] + sun_rgb[1] + sun_rgb[2]) / 1.35f;
    if (unlit) {
        memcpy(out, rgba, 4);
        return;
    }
    d = wx * sun[0] + wy * sun[1] + wz * sun[2];
    h = wx * hx + wy * hy + wz * hz;
    d = d > 0 ? d : 0;
    h = h > 0 ? h : 0;
    h *= h; h *= h; h *= h; h *= h;
    h *= 0.35f * sun_k;
    for (k = 0; k < 3; k++) {
        float base = livery && painted ? livery[k] : rgba[k] * (1.0f / 255);
        float cc = base * (amb_rgb[k] + sun_rgb[k] * d) + h;
        out[k] = (uint8_t)(cc >= 1 ? 255 : cc * 255);
    }
    out[3] = 255;
}

/* Echoes' shipmesh.c, a corner (as it was, 2026-12-15): its roles' colours, glass's glint, the fog. */
static const float ev_role_rgb[5][3] = { { 0.56f, 0.62f, 0.70f }, { 0.86f, 0.52f, 0.18f }, { 0.10f, 0.16f, 0.26f },
                                         { 0.30f, 0.30f, 0.32f }, { 1.0f, 0.7f, 0.35f } };
static void ev_corner(const float sun[3], const float nw[3], int role, const float *paint, const float fog_rgb[3],
                      float fog, uint8_t out[4])
{
    float nd, shade, rgb[3], w;
    int k;
    nd = nw[0] * sun[0] + nw[1] * sun[1] + nw[2] * sun[2];
    w = nd * 0.65f + 0.35f;
    shade = 0.46f + 0.54f * (w > 1 ? 1 : w > 0 ? w : 0) + (role == 2 && nd > 0.6f ? 0.3f : 0);
    for (k = 0; k < 3; k++)
        rgb[k] = ((role == 0 && paint ? paint[k] : ev_role_rgb[role][k]) * shade * (1 - fog) + fog_rgb[k] * fog) *
                 255.0f;
    for (k = 0; k < 3; k++)
        out[k] = (uint8_t)(rgb[k] > 255 ? 255 : rgb[k] < 0 ? 0 : rgb[k]);
    out[3] = 255;
}

typedef struct ev_ctx {
    const float *sun, *paint;
    int role;
} ev_ctx;

static float ev_shade(const dgk_model_light *l, const dgk_model_material *mat, const float n[3], const float v[3],
                      float base[3], float *add)
{
    const ev_ctx *c = (const ev_ctx *)l->ctx;
    float nd, w, shade;
    int k;
    (void)mat, (void)v, (void)add;
    nd = n[0] * c->sun[0] + n[1] * c->sun[1] + n[2] * c->sun[2];
    w = nd * 0.65f + 0.35f;
    shade = 0.46f + 0.54f * (w > 1 ? 1 : w > 0 ? w : 0) + (c->role == 2 && nd > 0.6f ? 0.3f : 0);
    for (k = 0; k < 3; k++)
        base[k] = c->role == 0 && c->paint ? c->paint[k] : ev_role_rgb[c->role][k];
    return shade;
}

static void shading(void)
{
    int i, bad_pi = 0, bad_ev = 0, k;
    for (i = 0; i < 20000; i++) {
        float sun[3], n[3], amb[3], srgb[3], livery[3], hx, hy, hz, hl, fog_rgb[3], fog;
        uint8_t rgba[4], want[4], got[4];
        dgk_model_material mat;
        dgk_model_light l;
        int painted = i % 3 == 0, unlit = i % 17 == 0;
        for (k = 0; k < 3; k++) {
            sun[k] = frand();
            n[k] = frand();
            amb[k] = 0.3f + 0.2f * frand();
            srgb[k] = 0.8f + 0.2f * frand();
            livery[k] = 0.5f + 0.5f * frand();
            fog_rgb[k] = 0.5f + 0.5f * frand();
            rgba[k] = (uint8_t)(128 + 127 * frand());
        }
        rgba[3] = 255;
        unit3(sun);
        unit3(n);
        memset(&mat, 0, sizeof mat);
        memcpy(mat.rgba, rgba, 4);
        mat.name = mat.glow = mat.texture = "";
        mat.flags = (painted ? DGK_MAT_PAINT : 0) | (unlit ? DGK_MAT_UNLIT : 0);
        /* Pilot Islands: the curve */
        memset(&l, 0, sizeof l);
        memcpy(l.sun, sun, sizeof sun);
        memcpy(l.ambient_rgb, amb, sizeof amb);
        memcpy(l.sun_rgb, srgb, sizeof srgb);
        hx = sun[0], hy = sun[1] + 1, hz = sun[2];
        hl = sqrtf(hx * hx + hy * hy + hz * hz);
        l.spec_h[0] = hx / hl, l.spec_h[1] = hy / hl, l.spec_h[2] = hz / hl;
        l.spec_k = 0.35f;
        l.spec_k2 = (srgb[0] + srgb[1] + srgb[2]) / 1.35f;
        l.spec_squares = 4;
        l.paint = (const float (*)[3])livery;
        pi_vertex(sun, amb, srgb, n, rgba, painted, unlit, livery, want);
        dgk_model_colour(&l, &mat, n, got);
        bad_pi += memcmp(want, got, 4) != 0;
        /* Echoes: its shade, fogged */
        {
            ev_ctx c;
            int role = i % 4;
            fog = i % 5 == 0 ? 0 : 0.5f + 0.5f * frand();
            mat.flags = 0;
            c.sun = sun, c.paint = i % 2 ? livery : NULL, c.role = role;
            memset(&l, 0, sizeof l);
            memcpy(l.sun, sun, sizeof sun);
            memcpy(l.fog_rgb, fog_rgb, sizeof fog_rgb);
            l.fog = fog;
            l.ctx = &c;
            l.shade = ev_shade;
            ev_corner(sun, n, role, c.paint, fog_rgb, fog, want);
            dgk_model_colour(&l, &mat, n, got);
            bad_ev += memcmp(want, got, 4) != 0;
        }
    }
    CHECK(bad_pi == 0, "the curve as Pilot Islands' craft.c: %d of 20000 differ", bad_pi);
    CHECK(bad_ev == 0, "a shade as Echoes' shipmesh.c: %d of 20000 differ", bad_ev);
}

/* dgk_model_fill as Fifth Wheel's vehmodel.c add_node (as it was): its corners, normals and colours in order. */
typedef struct fw_sink {
    float p[8192][3], n[8192][3];
    uint32_t rgb[8192];
    int nv, tri[8192][3], nt;
} fw_sink;

static int fw_vertex(void *ctx, const float p[3], const float n[3], const float uv[2], uint32_t base,
                     const dgk_model_material *mat)
{
    fw_sink *s = (fw_sink *)ctx;
    (void)uv, (void)mat;
    memcpy(s->p[s->nv], p, 12);
    memcpy(s->n[s->nv], n, 12);
    s->rgb[s->nv] = base;
    return s->nv++;
}

static void fw_tri(void *ctx, int a, int b, int c)
{
    fw_sink *s = (fw_sink *)ctx;
    s->tri[s->nt][0] = a, s->tri[s->nt][1] = b, s->tri[s->nt][2] = c;
    s->nt++;
}

static void fill_as_fw(void)
{
    static const float basis[9] = { 0, 0, 1, 0, 1, 0, 1, 0, 0 };
    static fw_sink got, want;
    static float world[DGK_MODEL_NODES_MAX][12];
    static const uint32_t paint[4] = { 0x123456, 0xabcdef, 0x123456, 0xabcdef };
    dgk_models lib;
    const dgk_model *m;
    dgk_model_pose pose;
    dgk_model_sink s;
    uint32_t i;
    int bad = 0, level;
    if (dgk_models_load(&lib, "build/test_models.pak", basis) || !(m = dgk_model_find(&lib, "cart"))) {
        CHECK(0, "fill: the test pack");
        return;
    }
    dgk_model_pose_rest(m, &pose);
    dgk_model_pose_world(m, &pose, world);
    s.vertex = fw_vertex;
    s.tri = fw_tri;
    for (level = 0; level < DGK_MODEL_LEVELS; level++)
        for (i = 0; i < m->nnodes; i++) {
            const dgk_model_mesh *mesh = dgk_model_mesh_at(m, (int)i, level);
            const float *w = world[i];
            static int made[4096];
            static uint32_t made_rgb[4096];
            uint32_t r, k;
            memset(&got, 0, sizeof got);
            memset(&want, 0, sizeof want);
            s.ctx = &got;
            dgk_model_fill(m, (int)i, level, w, paint, &s);
            if (mesh) {                                 /* add_node, as Fifth Wheel had it */
                for (k = 0; k < mesh->nv; k++)
                    made[k] = -1;
                for (r = 0; r < mesh->nruns; r++) {
                    const dgk_model_material *mat = &m->materials[mesh->runs[r].material];
                    uint32_t rgb = (uint32_t)mat->rgba[0] << 16 | (uint32_t)mat->rgba[1] << 8 | mat->rgba[2];
                    int t[3];
                    if ((mat->flags & DGK_MAT_PAINT))
                        rgb = paint[mat->paint & 1];
                    for (k = 0; k < mesh->runs[r].count; k++) {
                        uint32_t v = mesh->idx[mesh->runs[r].first + k];
                        if (made[v] < 0 || made_rgb[v] != rgb) {
                            const dgk_model_vertex *mv = &mesh->v[v];
                            float p[3], n[3];
                            int j;
                            for (j = 0; j < 3; j++) {
                                p[j] = w[j * 3] * mv->pos[0] + w[j * 3 + 1] * mv->pos[1] + w[j * 3 + 2] * mv->pos[2] +
                                       w[9 + j];
                                n[j] = w[j * 3] * mv->nrm[0] + w[j * 3 + 1] * mv->nrm[1] + w[j * 3 + 2] * mv->nrm[2];
                            }
                            made[v] = fw_vertex(&want, p, n, mv->uv, rgb, mat);
                            made_rgb[v] = rgb;
                        }
                        t[k % 3] = made[v];
                        if (k % 3 == 2)
                            fw_tri(&want, t[0], t[1], t[2]);
                    }
                }
            }
            bad += got.nv != want.nv || got.nt != want.nt || memcmp(got.p, want.p, sizeof got.p) ||
                   memcmp(got.n, want.n, sizeof got.n) || memcmp(got.rgb, want.rgb, sizeof got.rgb) ||
                   memcmp(got.tri, want.tri, sizeof got.tri);
        }
    CHECK(bad == 0, "fill as Fifth Wheel's add_node: %d nodes at levels differ", bad);
    dgk_models_free(&lib);
}

/* (format 1.1) MVAO read: the plate under the block darker than its open corners. */
static void baked_shading(void)
{
    dgk_models lib;
    const dgk_model *m;
    const dgk_model_mesh *ms;
    uint32_t i, dark = 0, open = 0;
    if (dgk_models_load(&lib, "build/test_models.pak", NULL) || !(m = dgk_model_find(&lib, "shaded")) ||
        !(ms = dgk_model_mesh_at(m, 0, 0))) {
        CHECK(0, "baked shading: the test pack");
        return;
    }
    CHECK(ms->ao != NULL, "baked shading: MVAO read");
    for (i = 0; ms->ao && i < ms->nv; i++) {
        dark += ms->ao[i] < 200;
        open += ms->ao[i] == 255;
    }
    CHECK(dark > 0 && open > 0, "baked shading: %u dark corners, %u open", (unsigned)dark, (unsigned)open);
    m = dgk_model_find(&lib, "cart");
    CHECK(m && dgk_model_mesh_at(m, 0, 0)->ao && dgk_model_mesh_at(m, 0, 0)->ao[0] == 255,
          "baked shading: a model without it all open");
    dgk_models_free(&lib);
}

static void put32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)v, p[1] = (uint8_t)(v >> 8), p[2] = (uint8_t)(v >> 16), p[3] = (uint8_t)(v >> 24);
}

/* Packs whose sizes would wrap 32 bits past the checks: refused before anything outside them is read. */
/* Settings files: well past 48 settings (Fifth Wheel's BUDGET.CFG has 70) set, saved and read back; one past
 * DGK_CFG_MAX refused. */
static void settings(void)
{
    static dgk_cfg c, back;
    const char *path = "build/test_settings.cfg";
    char key[32], want[16];
    int i, bad = 0;
    dgk_cfg_load(&c, "build/no such file.cfg");
    for (i = 0; i < 100; i++) {
        snprintf(key, sizeof key, "preset%d.key%d", i / 10, i);
        dgk_cfg_set_int(&c, key, i * 7);
    }
    CHECK(c.n == 100 && dgk_cfg_int(&c, "preset9.key99", -1) == 693, "100 settings held: %d", c.n);
    CHECK(dgk_cfg_save(&c, path) == 0 && dgk_cfg_load(&back, path) == 0 && back.n == 100, "saved and read back: %d",
          back.n);
    for (i = 0; i < 100; i++) {
        snprintf(key, sizeof key, "preset%d.key%d", i / 10, i);
        snprintf(want, sizeof want, "%d", i * 7);
        bad += !dgk_cfg_get(&back, key) || strcmp(dgk_cfg_get(&back, key), want) != 0;
    }
    CHECK(bad == 0, "each read back as written: %d wrong", bad);
    for (i = 100; i < DGK_CFG_MAX + 1; i++) {
        snprintf(key, sizeof key, "more%d", i);
        dgk_cfg_set(&c, key, "1");
    }
    CHECK(c.n == DGK_CFG_MAX && !dgk_cfg_get(&c, key), "one past %d refused", DGK_CFG_MAX);
    remove(path);
}

static void pak_wrap(void)
{
    static uint8_t b[64];
    dgk_pak p;
    memcpy(b, "DGKP", 4);
    b[4] = DGK_PAK_MAJOR;
    put32(b + 16, sizeof b);
    /* a table of 0x10000000 sections at 32: 16 bytes each wrap to 0 (its CRC of nothing, 0, matches) */
    put32(b + 8, 0x10000000u);
    put32(b + 12, 32);
    put32(b + 20, 0);
    CHECK(dgk_pak_load_mem(&p, b, sizeof b) == -1, "a section table whose size wraps refused");
    /* one section at 0xfffffff0 of 0x20 bytes: their sum wraps to 0x10, inside the pack */
    memset(b + 32, 0, 32);
    put32(b + 8, 1);
    memcpy(b + 32, "TEST", 4);
    put32(b + 36, 0xfffffff0u);
    put32(b + 40, 0x20);
    put32(b + 20, dgk_crc32(0, b + 32, 16));
    CHECK(dgk_pak_load_mem(&p, b, sizeof b) == -1, "a section whose end wraps refused");
    /* the same pack with the section where it belongs: loaded */
    put32(b + 36, 48);
    put32(b + 40, 16);
    put32(b + 44, dgk_crc32(0, b + 48, 16));
    put32(b + 20, dgk_crc32(0, b + 32, 16));
    CHECK(dgk_pak_load_mem(&p, b, sizeof b) == 0 &&
          dgk_pak_section(&p, DGK_FOURCC('T', 'E', 'S', 'T'), NULL) == p.data + 48, "the pack mended: loaded");
    dgk_pak_free(&p);
}

int main(void)
{
    loop_input();
    colour();
    clock_back();
    x87_sqrt();
    error_lines();
    vectors();
    music();
    tunes();
    paths();
    network();
    models();
    pak_wrap();
    settings();
    shading();
    fill_as_fw();
    baked_shading();
    printf("test_dgk: %d checks, %d failures\n", checks, failures);
    return failures != 0;
}
