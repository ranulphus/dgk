/* plat_sdl.c - the platform on SDL3: DOS (the DOS-GL bridge, DOSGL's
 * tools/sdl/patches) and Linux (desktop OpenGL). */
#include "plat.h"
#include "dgk/app.h"
#include "dgk/log.h"
#include "dgk/path.h"
#include "dgk/mix.h"
#include <SDL3/SDL.h>
#include <GL/gl.h>
#include <stdio.h>
#include <stdlib.h>
#ifdef DGK_DOS
#include <GL/dosgl.h>
#endif

static SDL_Window *window;
static SDL_GLContext context;
static SDL_AudioStream *audio;
static SDL_Joystick *joystick;
static int joystick_announced;          /* PLAT_EV_JOY_ADDED sent for it */
static float mouse_scale = 1.0f;        /* window coordinates to pixels */
static float rem_dx, rem_dy, rem_wheel; /* fractions of a pixel or a notch not yet reported */

/* The first joystick present: SDL's DOS gameport driver finds its stick at
 * start-up without an "added" event; on Linux one may come later. */
static void open_joystick(SDL_JoystickID id)
{
    if (joystick)
        return;
    joystick = SDL_OpenJoystick(id);
    joystick_announced = 0;
}
static uint32_t audio_rate;
static int underruns = -1, underrun_chunks;
static char describe[160];

/* SDL's own log through ours; the Sound Blaster driver's underrun count
 * (DOSGL's SDL patch 0005, debug priority) is picked out of it. */
static void SDLCALL sdl_log(void *u, int category, SDL_LogPriority priority, const char *msg)
{
    DGK_UNUSED(u);
    DGK_UNUSED(category);
    DGK_UNUSED(priority);
    dgk_log("FW-SDL %s", msg);
    sscanf(msg, "SoundBlaster: %d of %d chunks underran", &underruns, &underrun_chunks);
}

/* SDL asks for more samples: mix them (the mixer's lock is the stream's). */
static void SDLCALL audio_more(void *u, SDL_AudioStream *s, int additional, int total)
{
    static int16_t buf[1024];
    DGK_UNUSED(u);
    DGK_UNUSED(total);
    while (additional > 0) {
        int frames = DGK_MIN(additional / 2, (int)DGK_ARRAY_LEN(buf));
        if (frames <= 0)
            break;
        dgk_mix_render(buf, frames);
        SDL_PutAudioStreamData(s, buf, frames * 2);
        additional -= frames * 2;
    }
}

int plat_open(const plat_config *c, int *width, int *height)
{
    SDL_InitFlags flags = SDL_INIT_VIDEO | SDL_INIT_JOYSTICK;
    SDL_SetLogOutputFunction(sdl_log, NULL);
#ifdef DGK_DOS
    SDL_SetLogPriority(SDL_LOG_CATEGORY_AUDIO, SDL_LOG_PRIORITY_DEBUG);
    /* The Sound Blaster in 1,024-frame chunks: at an SB Pro's 22,050 Hz, 46 ms each (SDL's default would be 23),
     * more room for a long frame on the minimum machine, where the sound is mixed only when the game services
     * SDL; an SB16 at 44,100 Hz has 1,024 already (Echoes of the Void's EV12, moved here 2026-11-26). A hint at
     * the default priority, so the environment's own value wins: a putenv here came too late, SDL having taken
     * its copy of the environment already. */
    SDL_SetHintWithPriority(SDL_HINT_AUDIO_DEVICE_SAMPLE_FRAMES, "1024", SDL_HINT_DEFAULT);
#endif
    audio_rate = c->audio_rate;
    if (c->sound)
        flags |= SDL_INIT_AUDIO;
    if (!SDL_Init(flags)) {
        /* No Sound Blaster (BLASTER unset) fails SDL_Init: carry on silent. */
        if (!(c->sound && SDL_Init(flags & ~SDL_INIT_AUDIO))) {
            dgk_log("FW-ERROR SDL_Init: %s", SDL_GetError());
            return -1;
        }
        dgk_log("FW-WARN no audio: %s", SDL_GetError());
    }
    /* The colour depth as asked (-colour): 32 with a 24-bit depth buffer; 16 as DOS-GL's own (5/6/5, Z16).
     * Unasked, only Z16, the platform's colour: on DOS DOS-GL's 16-bit (RetroGPU 69ff125), as before. */
    if (c->colour_bits == 32) {
        SDL_GL_SetAttribute(SDL_GL_RED_SIZE, 8);
        SDL_GL_SetAttribute(SDL_GL_GREEN_SIZE, 8);
        SDL_GL_SetAttribute(SDL_GL_BLUE_SIZE, 8);
        SDL_GL_SetAttribute(SDL_GL_DEPTH_SIZE, 24);
    } else if (c->colour_bits == 16) {
        SDL_GL_SetAttribute(SDL_GL_RED_SIZE, 5);
        SDL_GL_SetAttribute(SDL_GL_GREEN_SIZE, 6);
        SDL_GL_SetAttribute(SDL_GL_BLUE_SIZE, 5);
        SDL_GL_SetAttribute(SDL_GL_DEPTH_SIZE, 16);
    } else
        SDL_GL_SetAttribute(SDL_GL_DEPTH_SIZE, 16);
    if (c->stencil_bits)                             /* (DOS-GL: Z24 with 8 stencil bits at 32-bit colour) */
        SDL_GL_SetAttribute(SDL_GL_STENCIL_SIZE, c->stencil_bits);
    if (c->samples) {                                /* (DOS-GL gives the closest a card has, and says so) */
        SDL_GL_SetAttribute(SDL_GL_MULTISAMPLEBUFFERS, 1);
        SDL_GL_SetAttribute(SDL_GL_MULTISAMPLESAMPLES, c->samples);
    }
    SDL_GL_SetAttribute(SDL_GL_DOUBLEBUFFER, 1);
    window = SDL_CreateWindow(c->title, c->width, c->height, SDL_WINDOW_OPENGL);
    if (!window) {
        dgk_log("FW-ERROR window %dx%d: %s", c->width, c->height, SDL_GetError());
        return -1;
    }
    context = SDL_GL_CreateContext(window);
    if (!context && c->samples) {
        /* A desktop GL with no such multisampling refuses the context: none, then. */
        dgk_log("FW-WARN %dx multisampling refused (%s): none", c->samples, SDL_GetError());
        SDL_DestroyWindow(window);
        SDL_GL_SetAttribute(SDL_GL_MULTISAMPLEBUFFERS, 0);
        SDL_GL_SetAttribute(SDL_GL_MULTISAMPLESAMPLES, 0);
        window = SDL_CreateWindow(c->title, c->width, c->height, SDL_WINDOW_OPENGL);
        context = window ? SDL_GL_CreateContext(window) : NULL;
    }
    if (!context) {
        dgk_log("FW-ERROR OpenGL: %s", SDL_GetError());
        return -1;
    }
    SDL_GL_SetSwapInterval(c->vsync ? 1 : 0);
    {
        int n = 0;
        SDL_JoystickID *ids = SDL_GetJoysticks(&n);
        if (ids && n > 0)
            open_joystick(ids[0]);
        SDL_free(ids);
    }
    SDL_GetWindowSizeInPixels(window, width, height);
    {
        int ww = 0, wh = 0;
        SDL_GetWindowSize(window, &ww, &wh);
        if (ww > 0)
            mouse_scale = (float)*width / (float)ww;
    }
    snprintf(describe, sizeof describe, "%s; video %s, audio %s", (const char *)glGetString(GL_RENDERER),
             SDL_GetCurrentVideoDriver(), SDL_WasInit(SDL_INIT_AUDIO) ? SDL_GetCurrentAudioDriver() : "none");
    return 0;
}

void plat_audio_open(void)
{
    SDL_AudioSpec spec = { SDL_AUDIO_S16, 1, (int)audio_rate };
    if (audio || !SDL_WasInit(SDL_INIT_AUDIO))
        return;
    audio = SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &spec, audio_more, NULL);
    if (audio)
        SDL_ResumeAudioStreamDevice(audio);
    else
        dgk_log("FW-WARN audio device: %s", SDL_GetError());
}

void plat_audio_close(void)
{
    if (audio)
        SDL_DestroyAudioStream(audio);
    audio = NULL;
}

int plat_audio_underruns(int *u, int *chunks)
{
    *u = underruns;
    *chunks = underrun_chunks;
    return underruns >= 0;
}

void plat_close(void)
{
    plat_audio_close();
    if (joystick)
        SDL_CloseJoystick(joystick);
    joystick = NULL;
    if (context)
        SDL_GL_DestroyContext(context);
    context = NULL;
    if (window)
        SDL_DestroyWindow(window);
    window = NULL;
    SDL_Quit();
}

void plat_pump(void)
{
    SDL_PumpEvents();
}

int plat_next_event(plat_event *e)
{
    SDL_Event ev;
    if (joystick && !joystick_announced) {
        joystick_announced = 1;
        e->type = PLAT_EV_JOY_ADDED;
        e->name = SDL_GetJoystickName(joystick);
        e->key = SDL_GetNumJoystickAxes(joystick);
        e->value = SDL_GetNumJoystickButtons(joystick);
        return 1;
    }
    while (SDL_PollEvent(&ev)) {
        switch (ev.type) {
        case SDL_EVENT_QUIT:
            e->type = PLAT_EV_QUIT;
            return 1;
        case SDL_EVENT_KEY_DOWN:
            if (ev.key.repeat)
                continue;
            e->type = PLAT_EV_KEY_DOWN;
            e->key = (int)ev.key.scancode;
            return 1;
        case SDL_EVENT_KEY_UP:
            e->type = PLAT_EV_KEY_UP;
            e->key = (int)ev.key.scancode;
            return 1;
        case SDL_EVENT_JOYSTICK_ADDED:              /* the first one only */
            open_joystick(ev.jdevice.which);
            if (!joystick || joystick_announced)
                continue;
            joystick_announced = 1;
            e->type = PLAT_EV_JOY_ADDED;
            e->name = SDL_GetJoystickName(joystick);
            e->key = SDL_GetNumJoystickAxes(joystick);
            e->value = SDL_GetNumJoystickButtons(joystick);
            return 1;
        case SDL_EVENT_JOYSTICK_AXIS_MOTION:
            if (!joystick || ev.jaxis.which != SDL_GetJoystickID(joystick))
                continue;
            e->type = PLAT_EV_JOY_AXIS;
            e->key = ev.jaxis.axis;
            e->value = ev.jaxis.value;
            return 1;
        case SDL_EVENT_JOYSTICK_BUTTON_DOWN:
        case SDL_EVENT_JOYSTICK_BUTTON_UP:
            if (!joystick || ev.jbutton.which != SDL_GetJoystickID(joystick))
                continue;
            e->type = ev.type == SDL_EVENT_JOYSTICK_BUTTON_DOWN ? PLAT_EV_JOY_DOWN : PLAT_EV_JOY_UP;
            e->key = ev.jbutton.button;
            return 1;
        case SDL_EVENT_MOUSE_MOTION:
            rem_dx += ev.motion.xrel * mouse_scale;
            rem_dy += ev.motion.yrel * mouse_scale;
            e->type = PLAT_EV_MOUSE_MOVE;
            e->x = (int)(ev.motion.x * mouse_scale);
            e->y = (int)(ev.motion.y * mouse_scale);
            e->dx = (int)rem_dx;                    /* towards zero: the rest waits */
            e->dy = (int)rem_dy;
            rem_dx -= (float)e->dx;
            rem_dy -= (float)e->dy;
            return 1;
        case SDL_EVENT_MOUSE_BUTTON_DOWN:
        case SDL_EVENT_MOUSE_BUTTON_UP:
            if (ev.button.button == SDL_BUTTON_LEFT)
                e->key = DGK_MOUSE_LEFT;
            else if (ev.button.button == SDL_BUTTON_RIGHT)
                e->key = DGK_MOUSE_RIGHT;
            else if (ev.button.button == SDL_BUTTON_MIDDLE)
                e->key = DGK_MOUSE_MIDDLE;
            else
                continue;
            e->type = ev.type == SDL_EVENT_MOUSE_BUTTON_DOWN ? PLAT_EV_MOUSE_DOWN : PLAT_EV_MOUSE_UP;
            return 1;
        case SDL_EVENT_MOUSE_WHEEL:
            rem_wheel += ev.wheel.direction == SDL_MOUSEWHEEL_FLIPPED ? -ev.wheel.y : ev.wheel.y;
            if ((int)rem_wheel == 0)
                continue;
            e->type = PLAT_EV_WHEEL;
            e->value = (int)rem_wheel;
            rem_wheel -= (float)e->value;
            return 1;
        case SDL_EVENT_TEXT_INPUT:                  /* the text lasts until the next poll */
            e->type = PLAT_EV_TEXT;
            e->name = ev.text.text;
            return 1;
        default:
            continue;
        }
    }
    return 0;
}

void plat_swap(void)
{
    SDL_GL_SwapWindow(window);
}

uint64_t plat_now_us(void)
{
    return SDL_GetTicksNS() / 1000;
}

int plat_snapshot(const char *name)
{
    char path[80];
#ifdef DGK_DOS
    snprintf(path, sizeof path, "%s\\%s.PPM", dgk_out_dir(), name);   /* (HX_OUT, else C:\\OUT: dgk/path.h) */
    return dglSnapshot(path);
#else
    int w = 0, h = 0, y;
    unsigned char *px;
    FILE *f;
    SDL_GetWindowSizeInPixels(window, &w, &h);
    snprintf(path, sizeof path, "out/%s.ppm", name);
    px = (unsigned char *)malloc((size_t)w * h * 3);
    f = fopen(path, "wb");
    if (!px || !f) {
        free(px);
        if (f)
            fclose(f);
        return -1;
    }
    glPixelStorei(GL_PACK_ALIGNMENT, 1);
    glReadBuffer(GL_BACK);
    glReadPixels(0, 0, w, h, GL_RGB, GL_UNSIGNED_BYTE, px);
    fprintf(f, "P6\n%d %d\n255\n", w, h);
    for (y = h - 1; y >= 0; y--)
        fwrite(px + (size_t)y * w * 3, 3, (size_t)w, f);
    free(px);
    return fclose(f) == 0 ? 0 : -1;
#endif
}

void plat_audio_lock(void)
{
    if (audio)
        SDL_LockAudioStream(audio);
}

void plat_audio_unlock(void)
{
    if (audio)
        SDL_UnlockAudioStream(audio);
}

const char *plat_describe(void)
{
    return describe;
}

/* The screen sizes on offer. On DOS, DOS-GL's own list, those with room
 * for a Z buffer and a back buffer: SDL's also has the VESA modes only its
 * software renderer can use (640x400, say), and an OpenGL window asked for
 * one of those gets another size. */
int plat_modes(int (*wh)[2], int max)
{
    int n = 0, i, j, count = 0;
#ifdef DGK_DOS
    DGLMode modes[64];                               /* (each size once at each colour depth since RetroGPU 69ff125) */
    count = dglEnumModes(modes, (int)DGK_ARRAY_LEN(modes));
    for (i = 0; i < count && n < max; i++) {
        if (modes[i].max_depth_bits < 16 || !modes[i].can_double_buffer)
            continue;                                /* the game needs both: not in this VRAM */
        for (j = 0; j < n && !(wh[j][0] == modes[i].width && wh[j][1] == modes[i].height); j++)
            continue;
        if (j == n) {
            wh[n][0] = modes[i].width;
            wh[n][1] = modes[i].height;
            n++;
        }
    }
#else
    SDL_DisplayMode **modes = SDL_GetFullscreenDisplayModes(SDL_GetPrimaryDisplay(), &count);
    for (i = 0; modes && i < count && n < max; i++) {
        for (j = 0; j < n && !(wh[j][0] == modes[i]->w && wh[j][1] == modes[i]->h); j++)
            continue;
        if (j == n) {
            wh[n][0] = modes[i]->w;
            wh[n][1] = modes[i]->h;
            n++;
        }
    }
    SDL_free(modes);
#endif
    for (i = 1; i < n; i++)                          /* smallest first */
        for (j = i; j > 0 && wh[j][0] * wh[j][1] < wh[j - 1][0] * wh[j - 1][1]; j--) {
            int t0 = wh[j][0], t1 = wh[j][1];
            wh[j][0] = wh[j - 1][0];
            wh[j][1] = wh[j - 1][1];
            wh[j - 1][0] = t0;
            wh[j - 1][1] = t1;
        }
    return n;
}

void plat_vsync(int on)
{
    SDL_GL_SetSwapInterval(on ? 1 : 0);
}

/* On DOS the depths DOS-GL lists at the size, with a Z buffer and a back buffer as plat_modes keeps them; off
 * DOS none: the desktop's depth is the desktop's. */
int plat_mode_colours(int width, int height)
{
    int mask = 0;
#ifdef DGK_DOS
    DGLMode modes[64];
    int i, count = dglEnumModes(modes, (int)DGK_ARRAY_LEN(modes));
    for (i = 0; i < count; i++)
        if (modes[i].width == width && modes[i].height == height && modes[i].max_depth_bits >= 16 &&
            modes[i].can_double_buffer)
            mask |= modes[i].color_bits == 32 ? DGK_COLOUR_32 : modes[i].color_bits <= 16 ? DGK_COLOUR_16 : 0;
#else
    DGK_UNUSED(width);
    DGK_UNUSED(height);
#endif
    return mask;
}

/* What the context got, as GL reports it (DOS-GL gives the closest a card has). */
void plat_screen_bits(int *colour, int *depth, int *stencil)
{
    GLint r = 0, g = 0, b = 0, z = 0, s = 0;
    glGetIntegerv(GL_RED_BITS, &r);
    glGetIntegerv(GL_GREEN_BITS, &g);
    glGetIntegerv(GL_BLUE_BITS, &b);
    glGetIntegerv(GL_DEPTH_BITS, &z);
    glGetIntegerv(GL_STENCIL_BITS, &s);
    *colour = r + g + b > 16 ? 32 : 16;
    *depth = (int)z;
    *stencil = (int)s;
}

#ifndef GL_SAMPLES
#define GL_SAMPLES 0x80A9                            /* (GL 1.3 / ARB_multisample) */
#endif
void *plat_gl_proc(const char *name)
{
    return (void *)SDL_GL_GetProcAddress(name);      /* (DOS: SDL's patch 0001 asks dglGetProcAddress) */
}

int plat_screen_samples(void)
{
    GLint n = 0;
    glGetIntegerv(GL_SAMPLES, &n);
    return n > 1 ? (int)n : 0;
}

int plat_mouse_present(void)
{
    return SDL_HasMouse();
}

void plat_mouse_relative(int on)
{
    if (window && !SDL_SetWindowRelativeMouseMode(window, on != 0))
        dgk_log("FW-WARN relative mouse: %s", SDL_GetError());
    rem_dx = rem_dy = 0.0f;
}

void plat_mouse_cursor(int show)
{
    if (show)
        SDL_ShowCursor();
    else
        SDL_HideCursor();
}

void plat_text_input(int on)
{
    if (!window)
        return;
    if (on)
        SDL_StartTextInput(window);
    else
        SDL_StopTextInput(window);
}
