/* plat.h - what the kit needs from a platform (plat_sdl.c: DOS and Linux;
 * plat_headless.c: OSMesa for tests). Not part of the kit's API. */
#ifndef DGK_PLAT_H
#define DGK_PLAT_H

#include "dgk/base.h"

typedef struct plat_config {
    const char *title;
    int width, height, vsync, sound;
    int colour_bits;                        /* 16 or 32 (-colour); 0: the platform's own */
    int stencil_bits;                       /* 8 (-stencil 8); 0: none asked */
    int samples;                            /* 2 or 4 (-samples); 0: no multisampling asked */
    uint32_t audio_rate;
} plat_config;

enum { PLAT_EV_NONE, PLAT_EV_QUIT, PLAT_EV_KEY_DOWN, PLAT_EV_KEY_UP, PLAT_EV_JOY_ADDED, PLAT_EV_JOY_AXIS,
       PLAT_EV_JOY_DOWN, PLAT_EV_JOY_UP, PLAT_EV_MOUSE_MOVE, PLAT_EV_MOUSE_DOWN, PLAT_EV_MOUSE_UP,
       PLAT_EV_WHEEL, PLAT_EV_TEXT };

typedef struct plat_event {
    int type;
    int key;                                /* SDL scancode; a joystick's axis or button; DGK_MOUSE_* */
    int value;                              /* an axis: -32768..32767; wheel notches */
    int x, y, dx, dy;                       /* PLAT_EV_MOUSE_MOVE: the pointer (pixels), the motion */
    const char *name;                       /* PLAT_EV_JOY_ADDED; PLAT_EV_TEXT: the text (UTF-8) */
} plat_event;

int      plat_open(const plat_config *c, int *width, int *height);   /* 0 on success */
void     plat_close(void);
void     plat_pump(void);                   /* platform events and threads get a turn */
int      plat_next_event(plat_event *e);    /* 0 when none are left */
void     plat_swap(void);
uint64_t plat_now_us(void);
int      plat_snapshot(const char *name);   /* the frame being drawn (before the swap) */
/* The audio device: opened once the game has loaded (a long load would
 * leave the Sound Blaster's ring to run dry), closed before it quits. */
void     plat_audio_open(void);
void     plat_audio_close(void);
/* The Sound Blaster driver's count of chunks played as silence because the
 * ring was empty (DOSGL's SDL patch 0005), once the device has closed: 1 if
 * it reported, 0 if not (no SB, not DOS). */
int      plat_audio_underruns(int *underruns, int *chunks);
void     plat_audio_lock(void);
void     plat_audio_unlock(void);
const char *plat_describe(void);            /* renderer and drivers, for the log */
int      plat_modes(int (*wh)[2], int max);  /* the screen sizes on offer, smallest first */
int      plat_mode_colours(int width, int height);   /* DGK_COLOUR_* on offer at that size; 0: not the game's */
/* What the open screen got: colour 16 or 32, the depth buffer's and the stencil buffer's bits. */
void     plat_screen_bits(int *colour, int *depth, int *stencil);
int      plat_screen_samples(void);         /* multisampling's samples a pixel the screen got (0: none) */
void    *plat_gl_proc(const char *name);    /* a GL function by name (dgk_gl_proc); NULL if none */
void     plat_vsync(int on);
int      plat_mouse_present(void);
void     plat_mouse_relative(int on);
void     plat_mouse_cursor(int show);
void     plat_text_input(int on);

#endif
