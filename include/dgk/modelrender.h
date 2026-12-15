/* modelrender.h - dgk models drawn with every material they say, or handed to a game's own drawing.
 *
 * Two layers (docs/models.md, "Drawing"):
 * - dgk_model_fill: a node's triangles, in run order, through its rest transform, with base colours (paint applied)
 *   into the caller's arrays by callbacks: for a game that lights and batches models itself (Fifth Wheel).
 * - dgk_model_render: lit (a curve, or the game's own shade callback), fogged on the CPU, textured, glowing, decals
 *   offset, see-through only by alpha, then drawn; for games that light as the curve (Pilot Islands) or by their
 *   callback (Echoes). It leaves GL's state as it found it (client arrays, texture, blending, depth mask, culling,
 *   polygon offset).
 *
 * Colours are rounded as the games round them: c >= 1 is 255, else truncated (c * 255). */
#ifndef DGK_MODELRENDER_H
#define DGK_MODELRENDER_H

#include "dgk/model.h"

/* ---- fill ---------------------------------------------------------------------------------------------------------- */

typedef struct dgk_model_sink {
    void *ctx;
    /* A corner's vertex, in the frame w places the node in; base: 0xRRGGBB, the paint slot's for painted parts.
     * Returns the caller's index for it (fill makes each mesh vertex once per colour, as Fifth Wheel's builder). */
    int (*vertex)(void *ctx, const float p[3], const float n[3], const float uv[2], uint32_t base,
                  const dgk_model_material *mat);
    void (*tri)(void *ctx, int a, int b, int c);
} dgk_model_sink;

/* A node's mesh at a level: w its rotation (row-major) then its place (dgk_model_pose_world's), paint 0xRRGGBB a
 * slot (or NULL: the model's own colours), the baked shading (format 1.1) multiplied into the base colours.
 * Returns the triangles given, -1 if the mesh has over 4096 vertices. */
int dgk_model_fill(const dgk_model *m, int node, int level, const float w[12], const uint32_t *paint,
                   const dgk_model_sink *s);

/* ---- render -------------------------------------------------------------------------------------------------------- */

typedef struct dgk_model_light dgk_model_light;

typedef struct dgk_model_light {
    /* The curve: lit = base * (ambient_rgb + sun_rgb * max(n.sun * (1 - wrap) + wrap, 0)) + a white highlight,
     * max(n.spec_h, 0)^(2^spec_squares) * (spec_k * spec_k2) (spec_k 0: none). n and sun in the game's world.
     * (Two factors, as a game writes them: on the x87 an expression rounds only where it is stored, so
     * bit-equal colours need the same expressions.) */
    float sun[3], ambient_rgb[3], sun_rgb[3], wrap;
    float spec_h[3], spec_k, spec_k2;
    int spec_squares;
    /* Or the game's own: a shade factor for the world normal and the material (and base, which it may replace),
     * v toward the eye (NULL where unknown), *add a white highlight (left 0: none): lit = base * shade + add, so
     * colour = (base * shade * (1 - fog) + fog_rgb * fog) * 255 as one expression where add is 0. */
    float (*shade)(const dgk_model_light *l, const dgk_model_material *mat, const float n[3], const float v[3],
                   float base[3], float *add);
    void *ctx;                          /* the game's, for its callbacks */
    float fog_rgb[3], fog;              /* this instance's fog (0..1), mixed into each vertex's colour */
    const float (*paint)[3];            /* the paint slots (0..1), or NULL: the model's own colours */
    float (*glow)(const dgk_model_light *l, const char *channel);  /* a glow channel's strength (0: not drawn) */
    float glow_back;                    /* glow parts drawn this far behind (the model's -z, metres): off the faces
                                         * they lie on (Echoes' engine mouths: 0.05) */
    unsigned (*texture)(const dgk_model_light *l, const char *name);  /* the game's texture by name (0: untextured) */
} dgk_model_light;

/* Where an instance is drawn. cpu: corners placed on the CPU (double: origin camera-relative, axes the model's
 * right, up and forward in the world, times scale), as Echoes does; else by GL (the game's modelview places the
 * instance; rot, column-major, turns its normals into the world, each node's matrix multiplied on), as Pilot
 * Islands does. */
typedef struct dgk_model_place {
    int cpu;
    double origin[3], right[3], up[3], fwd[3];
    float scale;
    const float *rot;                   /* (GL) the instance's turn, column-major 3x3 (NULL: none) */
} dgk_model_place;

/* A corner's colour (RGBA) for its material and world normal: the curve, or the light's shade; fogged; rounded as
 * the games round. What dgk_model_render gives each corner. */
void dgk_model_colour(const dgk_model_light *l, const dgk_model_material *mat, const float n[3], uint8_t out[4]);
/* The same with the corner's baked shading (dgk_model_mesh's ao, 255 open): the light it keeps (255: exactly
 * dgk_model_colour). */
void dgk_model_colour_ao(const dgk_model_light *l, const dgk_model_material *mat, const float n[3], int ao,
                         uint8_t out[4]);
/* ... and v, the way to the eye in the world (unit; NULL where unknown), for the shade's highlights. */
void dgk_model_colour_v(const dgk_model_light *l, const dgk_model_material *mat, const float n[3], const float v[3],
                        int ao, uint8_t out[4]);

/* The model at a level, posed (world: dgk_model_pose_world's; p: its visibility), lit, drawn. Returns the opaque
 * triangles drawn; glow and see-through ones are drawn after them. */
uint32_t dgk_model_render(const dgk_model *m, int level, const float (*world)[12], const dgk_model_pose *p,
                          const dgk_model_place *at, const dgk_model_light *l);

/* (cpu) The last render's opaque corners, camera-relative, three a triangle: for shadows cast from them. */
const float (*dgk_model_render_corners(uint32_t *n))[3];

#endif
