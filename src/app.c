/* app.c - the main loop (see dgk/app.h). */
#include "dgk/app.h"
#include "dgk/bench.h"
#include "dgk/gfx.h"
#include "dgk/log.h"
#include "dgk/mix.h"
#include "dgk/test.h"
#include "plat.h"
#include <stdio.h>
#include <unistd.h>
#ifdef DGK_DOS
#include <dpmi.h>
#endif
#include <stdlib.h>
#include <string.h>

#define TICK_US (1000000u / DGK_TICK_HZ)
#define MAX_SHOTS 16

dgk_app_state dgk_app;

static struct {
    int width, height, vsync, frames, test, sound, nodraw, noexit, colour, stencil, samples;
    int nshots;
    struct { uint32_t frame; char name[16]; } shots[MAX_SHOTS];
} opt;
static uint64_t last_service_us, last_swap_us;

/* The platform's clock, never back: DJGPP's uclock stepped back a few times a minute under ibm300pl's GLOS
 * kernel bf895b39 (PilotIslands and DOS-GL, 2026-12-10), and a difference across the step wrapped round (a
 * frame of 4,294,943 ms). A step back counts as no time; the clock goes on from the latest reading. */
static uint64_t now_us(void)
{
    static uint64_t latest;
    uint64_t t = plat_now_us();
    if (t > latest)
        latest = t;
    return latest;
}
static char *heap_base;                       /* sbrk(0) at the start: FW-MEM at the end */
static uint64_t sum_tris, sum_draws;          /* over the frames drawn: FW-STAT at the end */
static uint32_t max_tris, max_draws, counted;
static int bench_on;

void dgk_app_bench_start(const char *test, int warmup_frames)
{
    dgk_bench_begin(test, warmup_frames);
    bench_on = 1;
}

void dgk_app_bench_stop(const char *status, const char *notes)
{
    if (bench_on)
        dgk_bench_end(status, notes);
    bench_on = 0;
}

static void usage(const char *a)
{
    dgk_log("FW-WARN unknown or incomplete option %s", a);
}

static void parse(int argc, char **argv)
{
    int i;
    opt.width = 640;
    opt.height = 480;
    opt.vsync = 1;
    opt.sound = 1;
    opt.colour = 0;
    opt.stencil = 0;
    opt.samples = 0;
    for (i = 1; i < argc; i++) {
        const char *a = argv[i], *v = i + 1 < argc ? argv[i + 1] : NULL;
        if (!strcmp(a, "-mode") && v && sscanf(v, "%dx%d", &opt.width, &opt.height) == 2)
            i++;
        else if (!strcmp(a, "-novsync"))
            opt.vsync = 0;
        else if (!strcmp(a, "-colour") && v && (atoi(v) == 16 || atoi(v) == 32))
            opt.colour = atoi(argv[++i]);
        else if (!strcmp(a, "-stencil") && v && (atoi(v) == 0 || atoi(v) == 8))
            opt.stencil = atoi(argv[++i]);
        else if (!strcmp(a, "-samples") && v && (atoi(v) == 0 || atoi(v) == 2 || atoi(v) == 4))
            opt.samples = atoi(argv[++i]);
        else if (!strcmp(a, "-frames") && v)
            opt.frames = atoi(argv[++i]);
        else if (!strcmp(a, "-fixed"))
            dgk_app.fixed = 1;
        else if (!strcmp(a, "-test"))
            opt.test = 1;
        else if (!strcmp(a, "-nosound"))
            opt.sound = 0;
        else if (!strcmp(a, "-nodraw"))
            opt.nodraw = 1;
        else if (!strcmp(a, "-noexit"))
            opt.noexit = 1;
        else if (!strcmp(a, "-shot") && v && opt.nshots < MAX_SHOTS) {
            const char *colon = strchr(v, ':');
            if (colon && colon[1]) {
                opt.shots[opt.nshots].frame = (uint32_t)atoi(v);
                snprintf(opt.shots[opt.nshots].name, sizeof opt.shots[0].name, "%s", colon + 1);
                opt.nshots++;
            } else
                usage(a);
            i++;
        } else if (a[0] == '-' && strchr("mfs", a[1]) && !v)
            usage(a);
        /* anything else belongs to the game */
    }
}

void dgk_service(void)
{
    plat_pump();
    last_service_us = now_us();
}

void dgk_service_if_due(void)
{
    if (now_us() - last_service_us >= 8000)
        dgk_service();
}

int dgk_app_modes(int (*wh)[2], int max)
{
    return plat_modes(wh, max);
}

int dgk_app_mode_colours(int width, int height)
{
    return plat_mode_colours(width, height);
}

void dgk_app_vsync(int on)
{
    plat_vsync(on);
}

uint64_t dgk_now_us(void)
{
    return now_us();
}

void dgk_mouse_relative(int on)
{
    dgk_app.mouse_relative = on != 0;
    plat_mouse_relative(on != 0);
}

void dgk_mouse_cursor(int show)
{
    plat_mouse_cursor(show != 0);
}

void dgk_text_input(int on)
{
    plat_text_input(on != 0);
}

/* Typed text joins the tick's text; a piece that doesn't fit whole is dropped. */
static void add_text(const char *t)
{
    size_t have = strlen(dgk_app.text), n = t ? strlen(t) : 0;
    if (n && have + n < sizeof dgk_app.text)
        memcpy(dgk_app.text + have, t, n + 1);
}

/* FW-MEM: how much the heap grew (all a DJGPP program's own memory comes
 * through sbrk: the high-water mark), and on DOS what the DPMI host has
 * left; Linux reports its peak resident size instead. */
static void memory_report(void)
{
    unsigned long heap_kb = (unsigned long)(((char *)sbrk(0) - heap_base) / 1024);
#ifdef DGK_DOS
    __dpmi_free_mem_info info;
    unsigned long free_kb = 0;
    if (__dpmi_get_free_memory_information(&info) == 0 && info.total_number_of_free_pages != 0xFFFFFFFFul)
        free_kb = info.total_number_of_free_pages * 4ul;
    dgk_log("FW-MEM heap=%lu KB free=%lu KB", heap_kb, free_kb);
#else
    char line[128];
    unsigned long hwm = 0;
    FILE *f = fopen("/proc/self/status", "r");
    while (f && fgets(line, sizeof line, f))
        if (sscanf(line, "VmHWM: %lu", &hwm) == 1)
            break;
    if (f)
        fclose(f);
    dgk_log("FW-MEM heap=%lu KB peak-resident=%lu KB", heap_kb, hwm);
#endif
}

static void events(void)
{
    plat_event e;
    while (plat_next_event(&e)) {
        if (e.type == PLAT_EV_QUIT)
            dgk_app.quit = 1;
        else if (e.type == PLAT_EV_JOY_ADDED) {
            dgk_app.joy_present = 1;
            snprintf(dgk_app.joy_name, sizeof dgk_app.joy_name, "%s", e.name ? e.name : "joystick");
            dgk_log("FW-JOYSTICK %s: %d axes, %d buttons", dgk_app.joy_name, e.key, e.value);
        } else if (e.type == PLAT_EV_JOY_AXIS) {
            if (e.key >= 0 && e.key < DGK_JOY_AXES)
                dgk_app.joy_axis[e.key] = (int16_t)DGK_CLAMP(e.value, -32768, 32767);
        } else if (e.type == PLAT_EV_JOY_DOWN || e.type == PLAT_EV_JOY_UP) {
            if (e.key >= 0 && e.key < DGK_JOY_BUTTONS) {
                dgk_app.joy_down[e.key] = e.type == PLAT_EV_JOY_DOWN;
                if (e.type == PLAT_EV_JOY_DOWN)
                    dgk_app.joy_pressed[e.key] = 1;
            }
        } else if (e.type == PLAT_EV_MOUSE_MOVE) {
            dgk_app.mouse_present = 1;
            dgk_app.mouse_x = DGK_CLAMP(e.x, 0, dgk_app.width - 1);
            dgk_app.mouse_y = DGK_CLAMP(e.y, 0, dgk_app.height - 1);
            dgk_app.mouse_dx += e.dx;
            dgk_app.mouse_dy += e.dy;
        } else if (e.type == PLAT_EV_MOUSE_DOWN || e.type == PLAT_EV_MOUSE_UP) {
            dgk_app.mouse_present = 1;
            if (e.key >= 0 && e.key < DGK_MOUSE_BUTTONS) {
                dgk_app.mouse_down[e.key] = e.type == PLAT_EV_MOUSE_DOWN;
                if (e.type == PLAT_EV_MOUSE_DOWN)
                    dgk_app.mouse_pressed[e.key] = 1;
            }
        } else if (e.type == PLAT_EV_WHEEL)
            dgk_app.mouse_wheel += e.value;
        else if (e.type == PLAT_EV_TEXT)
            add_text(e.name);
        else if (e.key >= 0 && e.key < DGK_KEY_MAX) {
            if (e.type == PLAT_EV_KEY_DOWN) {
                dgk_app.key_down[e.key] = 1;
                dgk_app.key_pressed[e.key] = 1;
            } else if (e.type == PLAT_EV_KEY_UP)
                dgk_app.key_down[e.key] = 0;
        }
    }
}

static void tick(const dgk_app_desc *d, void *u)
{
    if (d->tick)
        d->tick(u);
    dgk_app.ticks++;
    memset(dgk_app.key_pressed, 0, sizeof dgk_app.key_pressed);
    memset(dgk_app.joy_pressed, 0, sizeof dgk_app.joy_pressed);
    memset(dgk_app.mouse_pressed, 0, sizeof dgk_app.mouse_pressed);
    dgk_app.mouse_dx = dgk_app.mouse_dy = dgk_app.mouse_wheel = 0;
    dgk_app.text[0] = 0;
}

int dgk_app_run(const dgk_app_desc *d, void *u, int argc, char **argv)
{
    plat_config c;
    uint64_t prev, acc = 0;
    int s, failed = 0;

    heap_base = (char *)sbrk(0);
    parse(argc, argv);
    if (opt.test)
        dgk_test_begin(d->title, opt.noexit);
    c.title = d->title;
    c.width = opt.width;
    c.height = opt.height;
    c.vsync = opt.vsync;
    c.sound = opt.sound;
    c.colour_bits = opt.colour;
    c.stencil_bits = opt.stencil;
    c.samples = opt.samples;
    dgk_app.sound = opt.sound;
    c.audio_rate = 22050;
    dgk_mix_init(c.audio_rate);
    if (plat_open(&c, &dgk_app.width, &dgk_app.height) != 0) {
        dgk_test_check("start", 0, "the platform did not open");
        return opt.test ? dgk_test_end() : 1;
    }
    dgk_log_screen(1);                               /* (from here a DOS error waits for the text screen: log.h) */
    dgk_log("FW-START %dx%d %s", dgk_app.width, dgk_app.height, plat_describe());
    plat_screen_bits(&dgk_app.colour_bits, &dgk_app.depth_bits, &dgk_app.stencil_bits);
    dgk_app.samples = plat_screen_samples();
    {
        /* (on a line of its own: FW-START's shape is read by Echoes' tools) */
        char st[24] = "", ms[32] = "", note[80] = "", want[24] = "";
        if (dgk_app.stencil_bits || opt.stencil)
            snprintf(st, sizeof st, ", %d-bit stencil", dgk_app.stencil_bits);
        if (dgk_app.samples)
            snprintf(ms, sizeof ms, ", %dx multisampling", dgk_app.samples);
        else if (opt.samples)
            snprintf(ms, sizeof ms, ", no multisampling");
        if (opt.samples && opt.samples != dgk_app.samples)
            snprintf(want, sizeof want, ", %dx multisampling", opt.samples);
        if ((opt.colour && opt.colour != dgk_app.colour_bits) || (opt.stencil && !dgk_app.stencil_bits) || want[0])
            snprintf(note, sizeof note, " (%d-bit%s%s asked: the closest the screen has)",
                     opt.colour ? opt.colour : dgk_app.colour_bits, opt.stencil ? ", a stencil" : "", want);
        dgk_log("FW-SCREEN %d-bit colour, %d-bit depth%s%s%s", dgk_app.colour_bits, dgk_app.depth_bits, st, ms,
                note);
    }
    dgk_app.mouse_present = plat_mouse_present();
    dgk_app.mouse_x = dgk_app.width / 2;
    dgk_app.mouse_y = dgk_app.height / 2;
    if (d->init && d->init(u) != 0) {
        dgk_test_check("init", 0, "the game did not start");
        plat_close();
        dgk_log_screen(0);
        return opt.test ? dgk_test_end() : 1;
    }
    if (opt.sound)
        plat_audio_open();                    /* after the load: nothing yields during it */
    prev = now_us();
    while (!dgk_app.quit) {
        dgk_service();
        events();
        if (dgk_app.fixed)
            tick(d, u);
        else {
            uint64_t now = now_us();
            int n = 0;
            acc += now - prev;
            prev = now;
            if (acc > 250000)
                acc = 250000;                 /* after a stall: slow down, don't spiral */
            while (acc >= TICK_US && n < 4) {
                tick(d, u);
                acc -= TICK_US;
                n++;
                dgk_service_if_due();
            }
            if (n == 4 && acc >= TICK_US)
                acc = 0;
        }
        for (s = 0; s < opt.nshots && opt.shots[s].frame != dgk_app.frame; s++)
            continue;
        if (d->draw && (!opt.nodraw || s < opt.nshots))
            d->draw(u, dgk_app.fixed ? 1.0f : (float)acc / TICK_US);
        for (s = 0; s < opt.nshots; s++)
            if (opt.shots[s].frame == dgk_app.frame && dgk_test_snapshot(opt.shots[s].name) != 0)
                failed = 1;
        dgk_service();
        plat_swap();
        {
            uint64_t now = now_us();
            if (bench_on && last_swap_us)
                dgk_bench_frame(now - last_swap_us, dgk_gfx_tris);
            dgk_app.frame_us = last_swap_us ? (uint32_t)(now - last_swap_us) : 0;
            last_swap_us = now;
            if (dgk_gfx_tris || dgk_gfx_draws) {
                sum_tris += dgk_gfx_tris;
                sum_draws += dgk_gfx_draws;
                max_tris = DGK_MAX(max_tris, dgk_gfx_tris);
                max_draws = DGK_MAX(max_draws, dgk_gfx_draws);
                counted++;
            }
            dgk_gfx_tris = 0;
            dgk_gfx_draws = 0;
        }
        dgk_app.frame++;
        if (opt.frames && dgk_app.frame >= (uint32_t)opt.frames)
            dgk_app.quit = 1;
    }
    plat_audio_close();                       /* before the game's own clean-up, which does not yield */
    if (d->quit)
        d->quit(u);
    if (counted)
        dgk_log("FW-STAT frames=%lu tris avg=%lu max=%lu draws avg=%lu max=%lu", (unsigned long)counted,
                (unsigned long)(sum_tris / counted), (unsigned long)max_tris, (unsigned long)(sum_draws / counted),
                (unsigned long)max_draws);
    memory_report();
    dgk_log("FW-EXIT frames=%lu ticks=%lu", (unsigned long)dgk_app.frame, (unsigned long)dgk_app.ticks);
    if (opt.test) {
        int under, chunks;
        if (plat_audio_underruns(&under, &chunks))
            dgk_test_check("audio", under == 0, "%d of %d chunks underran", under, chunks);
        if (opt.frames)
            dgk_test_check("frames", !failed && dgk_app.frame <= (uint32_t)opt.frames, "%lu drawn (at most %d)",
                           (unsigned long)dgk_app.frame, opt.frames);
        else
            dgk_test_check("frames", !failed, "%lu drawn", (unsigned long)dgk_app.frame);
        plat_close();
        dgk_log_screen(0);
        return dgk_test_end();
    }
    plat_close();
    dgk_log_screen(0);
    return 0;
}
