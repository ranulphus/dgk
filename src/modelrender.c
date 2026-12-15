/* modelrender.c - dgk models lit and drawn with every material (dgk/modelrender.h); the colours and the fill
 * are modelshade.c's (no GL). */
#include "dgk/modelrender.h"
#include "dgk/gfx.h"
#include <GL/gl.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

/* ---- buffers ----------------------------------------------------------------------------------------------------- */

static float (*vb)[3], (*tb)[2];
static uint8_t (*cb)[4];
static uint16_t *ib;
static uint32_t cap, icap, ncorners;

static int room(uint32_t n)
{
    void *a, *b, *c;
    if (n <= cap)
        return 1;
    n = n < 2048 ? 2048 : n;
    if (n < cap * 2)
        n = cap * 2;
    a = realloc(vb, n * sizeof *vb);
    if (a)
        vb = (float (*)[3])a;
    b = realloc(tb, n * sizeof *tb);
    if (b)
        tb = (float (*)[2])b;
    c = realloc(cb, n * sizeof *cb);
    if (c)
        cb = (uint8_t (*)[4])c;
    if (!a || !b || !c)
        return 0;
    cap = n;
    return 1;
}

static int iroom(uint32_t n)
{
    void *a;
    if (n <= icap)
        return 1;
    n = n < 4096 ? 4096 : n < icap * 2 ? icap * 2 : n;
    if (!(a = realloc(ib, n * sizeof *ib)))
        return 0;
    ib = (uint16_t *)a;
    icap = n;
    return 1;
}

const float (*dgk_model_render_corners(uint32_t *n))[3]
{
    *n = ncorners;
    return (const float (*)[3])vb;
}

/* ---- GL's state, as found ---------------------------------------------------------------------------------------- */

typedef struct gl_state {
    GLboolean tex, blend, cull, offset, va, ca, ta, na, depth_mask;
    GLint bind, env, src, dst;
    GLfloat factor, units;
    int touched_blend, touched_offset, touched_env;
} gl_state;

static void save(gl_state *s)
{
    memset(s, 0, sizeof *s);
    s->tex = glIsEnabled(GL_TEXTURE_2D);
    s->blend = glIsEnabled(GL_BLEND);
    s->cull = glIsEnabled(GL_CULL_FACE);
    s->offset = glIsEnabled(GL_POLYGON_OFFSET_FILL);
    s->va = glIsEnabled(GL_VERTEX_ARRAY);
    s->ca = glIsEnabled(GL_COLOR_ARRAY);
    s->ta = glIsEnabled(GL_TEXTURE_COORD_ARRAY);
    s->na = glIsEnabled(GL_NORMAL_ARRAY);
    glGetBooleanv(GL_DEPTH_WRITEMASK, &s->depth_mask);
    glGetIntegerv(GL_TEXTURE_BINDING_2D, &s->bind);
}

static void set(GLenum cap, GLboolean on)
{
    if (on)
        glEnable(cap);
    else
        glDisable(cap);
}

static void set_client(GLenum cap, GLboolean on)
{
    if (on)
        glEnableClientState(cap);
    else
        glDisableClientState(cap);
}

static void restore(const gl_state *s)
{
    set(GL_TEXTURE_2D, s->tex);
    glBindTexture(GL_TEXTURE_2D, (GLuint)s->bind);
    if (s->touched_env)
        glTexEnvi(GL_TEXTURE_ENV, GL_TEXTURE_ENV_MODE, s->env);
    if (s->touched_blend)
        glBlendFunc((GLenum)s->src, (GLenum)s->dst);
    set(GL_BLEND, s->blend);
    set(GL_CULL_FACE, s->cull);
    if (s->touched_offset)
        glPolygonOffset(s->factor, s->units);
    set(GL_POLYGON_OFFSET_FILL, s->offset);
    set_client(GL_VERTEX_ARRAY, s->va);
    set_client(GL_COLOR_ARRAY, s->ca);
    set_client(GL_TEXTURE_COORD_ARRAY, s->ta);
    set_client(GL_NORMAL_ARRAY, s->na);
    glDepthMask(s->depth_mask);
}

static void touch_blend(gl_state *s)
{
    if (!s->touched_blend) {
        glGetIntegerv(GL_BLEND_SRC, &s->src);
        glGetIntegerv(GL_BLEND_DST, &s->dst);
        s->touched_blend = 1;
    }
}

static void touch_offset(gl_state *s)
{
    if (!s->touched_offset) {
        glGetFloatv(GL_POLYGON_OFFSET_FACTOR, &s->factor);
        glGetFloatv(GL_POLYGON_OFFSET_UNITS, &s->units);
        s->touched_offset = 1;
    }
}

/* ---- passes ------------------------------------------------------------------------------------------------------ */

enum { PASS_OPAQUE, PASS_GLOW, PASS_ALPHA };

static int pass_of(const dgk_model_material *mat)
{
    return (mat->flags & DGK_MAT_GLOW) ? PASS_GLOW : mat->rgba[3] < 255 ? PASS_ALPHA : PASS_OPAQUE;
}

/* A run's group within its pass: its texture, two-sidedness and decal offset (runs of a group drawn together). */
typedef struct group {
    GLuint tex;
    int two_sided, decal;
} group;

static group group_of(const dgk_model_light *l, const dgk_model_material *mat)
{
    group g;
    g.tex = mat->texture[0] && l->texture ? l->texture(l, mat->texture) : 0;
    g.two_sided = (mat->flags & DGK_MAT_TWO_SIDED) != 0;
    g.decal = (mat->flags & DGK_MAT_DECAL) != 0;
    return g;
}

static int same(group a, group b)
{
    return a.tex == b.tex && a.two_sided == b.two_sided && a.decal == b.decal;
}

/* GL's state for a group of a pass. */
static void enter(gl_state *s, int pass, group g, int textured_arrays)
{
    if (g.tex && pass != PASS_GLOW) {
        if (!s->touched_env) {
            glGetTexEnviv(GL_TEXTURE_ENV, GL_TEXTURE_ENV_MODE, &s->env);
            s->touched_env = 1;
        }
        glEnable(GL_TEXTURE_2D);
        glBindTexture(GL_TEXTURE_2D, g.tex);
        glTexEnvi(GL_TEXTURE_ENV, GL_TEXTURE_ENV_MODE, GL_MODULATE);
        if (textured_arrays)
            glEnableClientState(GL_TEXTURE_COORD_ARRAY);
    } else {
        glDisable(GL_TEXTURE_2D);
        glDisableClientState(GL_TEXTURE_COORD_ARRAY);
    }
    if (g.two_sided)
        glDisable(GL_CULL_FACE);
    else
        set(GL_CULL_FACE, s->cull);
    if (g.decal) {
        touch_offset(s);
        glEnable(GL_POLYGON_OFFSET_FILL);
        glPolygonOffset(-1.0f, -2.0f);
    } else
        set(GL_POLYGON_OFFSET_FILL, s->offset);
    if (pass == PASS_GLOW) {
        touch_blend(s);
        glEnable(GL_BLEND);
        glBlendFunc(GL_ONE, GL_ONE);
        glDepthMask(GL_FALSE);
    } else if (pass == PASS_ALPHA) {
        touch_blend(s);
        glEnable(GL_BLEND);
        glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA);
        glDepthMask(GL_FALSE);
    }
}

static float glow_of(const dgk_model_light *l, const dgk_model_material *mat)
{
    return l->glow ? l->glow(l, mat->glow) : 1.0f;
}

/* ---- on the CPU (Echoes' way) ------------------------------------------------------------------------------------ */

/* One pass's group's corners, placed and lit, from index n on; returns the new count. */
static uint32_t cpu_fill(const dgk_model *m, int level, const float (*world)[12], const dgk_model_pose *p,
                         const dgk_model_place *at, const dgk_model_light *l, int pass, group g, uint32_t n)
{
    uint32_t i, r, t;
    int k;
    for (i = 0; i < m->nnodes; i++) {
        const dgk_model_mesh *ms = dgk_model_mesh_at(m, (int)i, level);
        const float *w = world[i];
        if (!ms || (p && !p->visible[i]))
            continue;
        for (r = 0; r < ms->nruns; r++) {
            const dgk_model_material *mat = &m->materials[ms->runs[r].material];
            float strength = 0;
            if (pass_of(mat) != pass || !same(group_of(l, mat), g))
                continue;
            if (pass == PASS_GLOW && (strength = glow_of(l, mat)) <= 0)
                continue;
            if (!room(n + ms->runs[r].count))
                return n;
            for (t = 0; t < ms->runs[r].count; t++, n++) {
                const dgk_model_vertex *v = &ms->v[ms->idx[ms->runs[r].first + t]];
                float q[3], vn[3];
                for (k = 0; k < 3; k++) {
                    q[k] = w[k * 3] * v->pos[0] + w[k * 3 + 1] * v->pos[1] + w[k * 3 + 2] * v->pos[2] + w[9 + k];
                    vn[k] = w[k * 3] * v->nrm[0] + w[k * 3 + 1] * v->nrm[1] + w[k * 3 + 2] * v->nrm[2];
                }
                if (pass == PASS_GLOW) {                /* added: the material's colour by its strength */
                    for (k = 0; k < 3; k++)
                        vb[n][k] = (float)(at->origin[k] + (at->right[k] * q[0] + at->up[k] * q[1] +
                                                            at->fwd[k] * (q[2] - l->glow_back)) * at->scale);
                    for (k = 0; k < 3; k++)
                        cb[n][k] = (uint8_t)(mat->rgba[k] * strength);
                    cb[n][3] = 255;
                    continue;
                }
                for (k = 0; k < 3; k++)
                    vb[n][k] = (float)(at->origin[k] + (at->right[k] * q[0] + at->up[k] * q[1] + at->fwd[k] * q[2]) *
                                       at->scale);
                {
                    float nw[3], ve[3], d;
                    for (k = 0; k < 3; k++)
                        nw[k] = (float)(at->right[k] * vn[0] + at->up[k] * vn[1] + at->fwd[k] * vn[2]);
                    d = sqrtf(vb[n][0] * vb[n][0] + vb[n][1] * vb[n][1] + vb[n][2] * vb[n][2]);
                    for (k = 0; k < 3; k++)             /* (toward the eye: the corner is camera-relative) */
                        ve[k] = d > 0 ? -vb[n][k] / d : 0;
                    dgk_model_colour_v(l, mat, nw, ve, ms->ao ? ms->ao[ms->idx[ms->runs[r].first + t]] : 255, cb[n]);
                }
                tb[n][0] = v->uv[0];
                tb[n][1] = v->uv[1];
            }
        }
    }
    return n;
}

static uint32_t render_cpu(const dgk_model *m, int level, const float (*world)[12], const dgk_model_pose *p,
                           const dgk_model_place *at, const dgk_model_light *l, gl_state *s)
{
    uint32_t opaque = 0, n = 0, i, r;
    int pass;
    glEnableClientState(GL_VERTEX_ARRAY);
    glEnableClientState(GL_COLOR_ARRAY);
    for (pass = PASS_OPAQUE; pass <= PASS_ALPHA; pass++) {
        group seen[16];
        int nseen = 0, gi;
        for (i = 0; i < m->nnodes; i++) {               /* the pass's groups, in the order their runs come */
            const dgk_model_mesh *ms = dgk_model_mesh_at(m, (int)i, level);
            if (!ms || (p && !p->visible[i]))
                continue;
            for (r = 0; r < ms->nruns; r++) {
                const dgk_model_material *mat = &m->materials[ms->runs[r].material];
                group g;
                if (pass_of(mat) != pass)
                    continue;
                g = group_of(l, mat);
                for (gi = 0; gi < nseen && !same(seen[gi], g); gi++)
                    ;
                if (gi == nseen && nseen < 16)
                    seen[nseen++] = g;
            }
        }
        for (gi = 0; gi < nseen; gi++) {
            uint32_t first = n;
            n = cpu_fill(m, level, world, p, at, l, pass, seen[gi], n);
            if (n == first)
                continue;
            enter(s, pass, seen[gi], 1);
            glVertexPointer(3, GL_FLOAT, 0, vb);
            glColorPointer(4, GL_UNSIGNED_BYTE, 0, cb);
            if (seen[gi].tex && pass != PASS_GLOW)
                glTexCoordPointer(2, GL_FLOAT, 0, tb);
            glDrawArrays(GL_TRIANGLES, (GLint)first, (GLsizei)(n - first));
            dgk_gfx_tris += (n - first) / 3;
            dgk_gfx_draws++;
            if (pass == PASS_OPAQUE)
                opaque = n;
        }
        if (pass == PASS_OPAQUE)
            ncorners = n;                               /* the opaque corners: vb[0 .. ncorners) */
    }
    return opaque / 3;
}

/* ---- by GL's matrices (Pilot Islands' way) ----------------------------------------------------------------------- */

static uint32_t render_gl(const dgk_model *m, int level, const float (*world)[12], const dgk_model_pose *p,
                          const dgk_model_place *at, const dgk_model_light *l, gl_state *s)
{
    static uint8_t *lit;
    static uint32_t litcap;
    uint32_t i, r, j, opaque = 0;
    int pass;
    glEnableClientState(GL_VERTEX_ARRAY);
    glEnableClientState(GL_COLOR_ARRAY);
    ncorners = 0;
    for (pass = PASS_OPAQUE; pass <= PASS_ALPHA; pass++)
        for (i = 0; i < m->nnodes; i++) {
            const dgk_model_mesh *ms = dgk_model_mesh_at(m, (int)i, level);
            const float *w = world[i];
            float nt[9], gl[16];
            int rr, c, any = 0;
            if (!ms || (p && !p->visible[i]))
                continue;
            for (r = 0; r < ms->nruns && !any; r++)
                any = pass_of(&m->materials[ms->runs[r].material]) == pass;
            if (!any)
                continue;
            if (ms->nv > litcap) {
                void *a = realloc(lit, ms->nv * 4);
                if (!a)
                    continue;
                lit = (uint8_t *)a;
                litcap = ms->nv;
            }
            for (rr = 0; rr < 3; rr++)                  /* the node's turn into the world (craft.c's) */
                for (c = 0; c < 3; c++)
                    nt[rr * 3 + c] = at->rot ? at->rot[rr] * w[c] + at->rot[3 + rr] * w[3 + c] +
                                               at->rot[6 + rr] * w[6 + c]
                                             : w[rr * 3 + c];
            for (r = 0; r < ms->nruns; r++) {           /* each vertex lit once, by its run's material */
                const dgk_model_material *mat = &m->materials[ms->runs[r].material];
                float strength = pass == PASS_GLOW ? glow_of(l, mat) : 0;
                if (pass_of(mat) != pass)
                    continue;
                for (j = 0; j < ms->runs[r].count; j++) {
                    uint32_t v = ms->idx[ms->runs[r].first + j];
                    const float *n = ms->v[v].nrm;
                    float wn[3];
                    int k;
                    if (pass == PASS_GLOW) {
                        for (k = 0; k < 3; k++)
                            lit[v * 4 + k] = (uint8_t)(mat->rgba[k] * strength);
                        lit[v * 4 + 3] = 255;
                        continue;
                    }
                    wn[0] = nt[0] * n[0] + nt[1] * n[1] + nt[2] * n[2];
                    wn[1] = nt[3] * n[0] + nt[4] * n[1] + nt[5] * n[2];
                    wn[2] = nt[6] * n[0] + nt[7] * n[1] + nt[8] * n[2];
                    dgk_model_colour_ao(l, mat, wn, ms->ao ? ms->ao[v] : 255, lit + v * 4);
                }
            }
            gl[0] = w[0]; gl[1] = w[3]; gl[2] = w[6]; gl[3] = 0;
            gl[4] = w[1]; gl[5] = w[4]; gl[6] = w[7]; gl[7] = 0;
            gl[8] = w[2]; gl[9] = w[5]; gl[10] = w[8]; gl[11] = 0;
            gl[12] = w[9]; gl[13] = w[10]; gl[14] = w[11]; gl[15] = 1;
            glPushMatrix();
            glMultMatrixf(gl);
            glVertexPointer(3, GL_FLOAT, sizeof(dgk_model_vertex), ms->v->pos);
            glColorPointer(4, GL_UNSIGNED_BYTE, 0, lit);
            glTexCoordPointer(2, GL_FLOAT, sizeof(dgk_model_vertex), ms->v->uv);
            {
                group seen[16];
                int nseen = 0, gi;
                for (r = 0; r < ms->nruns; r++) {
                    const dgk_model_material *mat = &m->materials[ms->runs[r].material];
                    group g;
                    if (pass_of(mat) != pass || (pass == PASS_GLOW && glow_of(l, mat) <= 0))
                        continue;
                    g = group_of(l, mat);
                    for (gi = 0; gi < nseen && !same(seen[gi], g); gi++)
                        ;
                    if (gi == nseen && nseen < 16)
                        seen[nseen++] = g;
                }
                for (gi = 0; gi < nseen; gi++) {
                    uint32_t ni = 0, whole = 1;
                    const uint16_t *idx;
                    for (r = 0; r < ms->nruns; r++) {   /* one group the whole mesh: its own indices (craft.c's) */
                        const dgk_model_material *mat = &m->materials[ms->runs[r].material];
                        if (pass_of(mat) != pass || !same(group_of(l, mat), seen[gi]) ||
                            (pass == PASS_GLOW && glow_of(l, mat) <= 0))
                            whole = 0;
                    }
                    if (whole) {
                        idx = ms->idx;
                        ni = ms->nidx;
                    } else {
                        for (r = 0; r < ms->nruns; r++) {
                            const dgk_model_material *mat = &m->materials[ms->runs[r].material];
                            if (pass_of(mat) != pass || !same(group_of(l, mat), seen[gi]) ||
                                (pass == PASS_GLOW && glow_of(l, mat) <= 0) || !iroom(ni + ms->runs[r].count))
                                continue;
                            memcpy(ib + ni, ms->idx + ms->runs[r].first, ms->runs[r].count * sizeof *ib);
                            ni += ms->runs[r].count;
                        }
                        idx = ib;
                    }
                    if (!ni)
                        continue;
                    enter(s, pass, seen[gi], 1);
                    glDrawElements(GL_TRIANGLES, (GLsizei)ni, GL_UNSIGNED_SHORT, idx);
                    dgk_gfx_tris += ni / 3;
                    dgk_gfx_draws++;
                    if (pass == PASS_OPAQUE)
                        opaque += ni / 3;
                }
            }
            glPopMatrix();
        }
    return opaque;
}

uint32_t dgk_model_render(const dgk_model *m, int level, const float (*world)[12], const dgk_model_pose *p,
                          const dgk_model_place *at, const dgk_model_light *l)
{
    gl_state s;
    uint32_t n;
    save(&s);
    n = at->cpu ? render_cpu(m, level, world, p, at, l, &s) : render_gl(m, level, world, p, at, l, &s);
    restore(&s);
    return n;
}
