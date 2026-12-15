/* model.c - models (see dgk/model.h; the sections in docs/models.md). */
#include "dgk/model.h"
#include "dgk/log.h"
#include <math.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>

#define FOURCC(s) DGK_FOURCC((s)[0], (s)[1], (s)[2], (s)[3])

static uint32_t rd32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static float rdf(const uint8_t *p)
{
    uint32_t u = rd32(p);
    float f;
    memcpy(&f, &u, 4);
    return f;
}

static void mat_vec(const float *m, const float *v, float *out)
{
    float r[3];
    int k;
    for (k = 0; k < 3; k++)
        r[k] = m[k * 3] * v[0] + m[k * 3 + 1] * v[1] + m[k * 3 + 2] * v[2];
    memcpy(out, r, sizeof r);
}

static void mat_mul(const float *a, const float *b, float *out)
{
    float r[9];
    int i, j;
    for (i = 0; i < 3; i++)
        for (j = 0; j < 3; j++)
            r[i * 3 + j] = a[i * 3] * b[j] + a[i * 3 + 1] * b[3 + j] + a[i * 3 + 2] * b[6 + j];
    memcpy(out, r, sizeof r);
}

static float mat_det(const float *P)
{
    return P[0] * (P[4] * P[8] - P[5] * P[7]) - P[1] * (P[3] * P[8] - P[5] * P[6]) + P[2] * (P[3] * P[7] - P[4] * P[6]);
}

/* Whether a pack's vertices (MVTX) and indices (MIDX) can be used where they are: a little-endian machine whose
 * dgk_model_vertex is the record's 36 bytes, and the sections aligned for floats */
static int usable_in_place(const uint8_t *vtx, const uint8_t *idx)
{
    static const uint32_t one = 1;
    return *(const uint8_t *)&one == 1 && sizeof(dgk_model_vertex) == 36 && offsetof(dgk_model_vertex, nrm) == 12 &&
           offsetof(dgk_model_vertex, uv) == 24 && offsetof(dgk_model_vertex, rgba) == 32 && vtx && idx &&
           !((uintptr_t)vtx & 3) && !((uintptr_t)idx & 1);
}

/* P m P^T: a rotation in the models' frame, turned into the game's */
static void mat_conj(const float *p, const float *m, float *out)
{
    float pt[9], t[9];
    int i, j;
    for (i = 0; i < 3; i++)
        for (j = 0; j < 3; j++)
            pt[i * 3 + j] = p[j * 3 + i];
    mat_mul(p, m, t);
    mat_mul(t, pt, out);
}

static void rot_yaw(float deg, float *m)
{
    float a = deg * 3.14159265f / 180.0f, c = cosf(a), s = sinf(a);
    float r[9] = { c, 0, s, 0, 1, 0, -s, 0, c };
    memcpy(m, r, sizeof r);
}

static void rot_pitch(float deg, float *m)
{
    float a = deg * 3.14159265f / 180.0f, c = cosf(a), s = sinf(a);
    float r[9] = { 1, 0, 0, 0, c, s, 0, -s, c };
    memcpy(m, r, sizeof r);
}

static void rot_roll(float deg, float *m)
{
    float a = deg * 3.14159265f / 180.0f, c = cosf(a), s = sinf(a);
    float r[9] = { c, s, 0, -s, c, 0, 0, 0, 1 };
    memcpy(m, r, sizeof r);
}

/* ---- loading ---------------------------------------------------------------------------------------------------- */

typedef struct sect {
    const uint8_t *p;
    uint32_t size;
} sect;

static int section(const dgk_pak *pak, const char *name, uint32_t rec, sect *s, const char *what)
{
    s->p = (const uint8_t *)dgk_pak_section(pak, FOURCC(name), &s->size);
    if (!s->p || (rec && s->size % rec)) {
        dgk_log("FW-ERROR models %s: section %s %s", what, name, s->p ? "not whole records" : "missing");
        return -1;
    }
    return 0;
}

static const char *str_at(const sect *strs, uint32_t off)
{
    if (off >= strs->size || !memchr(strs->p + off, 0, strs->size - off))
        return NULL;
    return (const char *)strs->p + off;
}

void dgk_models_free(dgk_models *lib)
{
    free(lib->models);
    free(lib->nodes);
    free(lib->meshes);
    if (lib->own_geometry) {
        free(lib->verts);
        free(lib->idx);
    }
    free(lib->runs);
    free(lib->materials);
    free(lib->points);
    free(lib->boxes);
    free(lib->clips);
    free(lib->tracks);
    free(lib->keys);
    free(lib->textures);
    free(lib->node_axis);
    dgk_pak_free(&lib->pak);
    memset(lib, 0, sizeof *lib);
}

#define FAIL(...) do { dgk_log(__VA_ARGS__); dgk_models_free(lib); return -1; } while (0)
#define NEED(cond, ...) do { if (!(cond)) FAIL(__VA_ARGS__); } while (0)
#define ALLOC(ptr, n) ((ptr) = calloc((n) ? (n) : 1, sizeof *(ptr)))

static int decode(dgk_models *lib, const char *what, const float basis[9])
{
    static const float ident[9] = { 1, 0, 0, 0, 1, 0, 0, 0, 1 };
    sect mdls, nod, msh, run, vtx, idx, mat, pnt, shd, clp, trk, key, tex, txd, strs;
    const float *P = basis ? basis : ident;
    uint32_t i, k, nmodels, nnodes, nmeshes, nverts, nidx, nruns, nmats, npts, nboxes, nclips, ntracks, nkeys, ntex;
    float det;
    if (section(&lib->pak, "MDLS", 0, &mdls, what) || section(&lib->pak, "MNOD", 108, &nod, what) ||
        section(&lib->pak, "MMSH", 24, &msh, what) || section(&lib->pak, "MRUN", 12, &run, what) ||
        section(&lib->pak, "MVTX", 36, &vtx, what) || section(&lib->pak, "MIDX", 2, &idx, what) ||
        section(&lib->pak, "MMAT", 28, &mat, what) || section(&lib->pak, "MPNT", 36, &pnt, what) ||
        section(&lib->pak, "MSHD", 32, &shd, what) || section(&lib->pak, "MCLP", 20, &clp, what) ||
        section(&lib->pak, "MTRK", 12, &trk, what) || section(&lib->pak, "MKEY", 16, &key, what) ||
        section(&lib->pak, "MTEX", 20, &tex, what) || section(&lib->pak, "MTXD", 0, &txd, what) ||
        section(&lib->pak, "MSTR", 0, &strs, what)) {
        dgk_models_free(lib);
        return -1;
    }
    NEED(mdls.size >= 16 && rd32(mdls.p) == DGK_MODEL_FORMAT && (mdls.size - 16) % 100 == 0 &&
         (mdls.size - 16) / 100 == rd32(mdls.p + 8),
         "FW-ERROR models %s: not version %d models", what, DGK_MODEL_FORMAT);
    memcpy(lib->basis, P, sizeof lib->basis);
    det = mat_det(P);
    lib->mirror = det < 0;
    nmodels = rd32(mdls.p + 8);
    nnodes = nod.size / 108;
    nmeshes = msh.size / 24;
    nverts = vtx.size / 36;
    nidx = idx.size / 2;
    nruns = run.size / 12;
    nmats = mat.size / 28;
    npts = pnt.size / 36;
    nboxes = shd.size / 32;
    nclips = clp.size / 20;
    ntracks = trk.size / 12;
    nkeys = key.size / 16;
    ntex = tex.size / 20;
    NEED(ALLOC(lib->models, nmodels) && ALLOC(lib->nodes, nnodes) && ALLOC(lib->meshes, nmeshes) &&
         ALLOC(lib->runs, nruns) && ALLOC(lib->materials, nmats) && ALLOC(lib->points, npts) &&
         ALLOC(lib->boxes, nboxes) && ALLOC(lib->clips, nclips) && ALLOC(lib->tracks, ntracks) &&
         ALLOC(lib->keys, nkeys) && ALLOC(lib->textures, ntex) && ALLOC(lib->node_axis, nnodes),
         "FW-ERROR models %s: out of memory", what);
    lib->nmodels = nmodels;
    lib->nmeshes = nmeshes;
    {                                   /* (format 1.1) the baked shading, if the pack has it */
        uint32_t aosize = 0;
        const uint8_t *ao = (const uint8_t *)dgk_pak_section(&lib->pak, DGK_FOURCC('M', 'V', 'A', 'O'), &aosize);
        NEED(!ao || aosize == nverts, "FW-ERROR models %s: MVAO of %u bytes for %u vertices", what,
             (unsigned)aosize, (unsigned)nverts);
        lib->ao = ao;
    }
    /* Vertices into the game's frame; triangles turned when one of the two frames mirrors. B: the frame the pack's
     * vertices are in (MBAS, mdl.py build --basis; else the models' own); Q = P B^T turns them into the game's.
     * They stay in the pack where nothing needs turning, or where the pack is the lib's own (turned there). */
    {
        uint32_t bsize = 0;
        const uint8_t *bas = (const uint8_t *)dgk_pak_section(&lib->pak, DGK_FOURCC('M', 'B', 'A', 'S'), &bsize);
        float B[9], Bt[9], Q[9];
        int same = 1, flip;
        NEED(!bas || bsize == 36, "FW-ERROR models %s: MBAS of %u bytes", what, (unsigned)bsize);
        for (k = 0; k < 9; k++)
            B[k] = bas ? rdf(bas + k * 4) : ident[k];
        NEED(fabsf(fabsf(mat_det(B)) - 1) < 1e-4f, "FW-ERROR models %s: MBAS not a basis", what);
        for (k = 0; k < 9; k++) {
            same &= P[k] == B[k];
            Bt[k] = B[(k % 3) * 3 + k / 3];
        }
        if (bas)
            mat_mul(P, Bt, Q);
        else
            memcpy(Q, P, sizeof Q);
        flip = (det < 0) != (mat_det(B) < 0);
        if (usable_in_place(vtx.p, idx.p) && (same || lib->pak.owned)) {
            lib->verts = (dgk_model_vertex *)(uintptr_t)vtx.p;      /* (written only when the pack is the lib's) */
            lib->idx = (uint16_t *)(uintptr_t)idx.p;
        } else {
            NEED(ALLOC(lib->verts, nverts) && ALLOC(lib->idx, nidx), "FW-ERROR models %s: out of memory", what);
            lib->own_geometry = 1;
            for (i = 0; i < nverts; i++) {
                const uint8_t *r = vtx.p + i * 36;
                dgk_model_vertex *v = &lib->verts[i];
                for (k = 0; k < 3; k++) {
                    v->pos[k] = rdf(r + k * 4);
                    v->nrm[k] = rdf(r + 12 + k * 4);
                }
                v->uv[0] = rdf(r + 24);
                v->uv[1] = rdf(r + 28);
                memcpy(v->rgba, r + 32, 4);
            }
            for (i = 0; i < nidx; i++)
                lib->idx[i] = (uint16_t)(idx.p[i * 2] | idx.p[i * 2 + 1] << 8);
        }
        if (!same)
            for (i = 0; i < nverts; i++) {
                mat_vec(Q, lib->verts[i].pos, lib->verts[i].pos);
                mat_vec(Q, lib->verts[i].nrm, lib->verts[i].nrm);
            }
        if (flip)
            for (i = 0; i + 2 < nidx; i += 3) {
                uint16_t t = lib->idx[i + 1];
                lib->idx[i + 1] = lib->idx[i + 2];
                lib->idx[i + 2] = t;
            }
    }
    for (i = 0; i < nruns; i++) {
        lib->runs[i].material = rd32(run.p + i * 12);
        lib->runs[i].first = rd32(run.p + i * 12 + 4);
        lib->runs[i].count = rd32(run.p + i * 12 + 8);
    }
    for (i = 0; i < nmeshes; i++) {
        const uint8_t *r = msh.p + i * 24;
        uint32_t fv = rd32(r), nv = rd32(r + 4), fi = rd32(r + 8), ni = rd32(r + 12), fr = rd32(r + 16),
                 nr = rd32(r + 20);
        dgk_model_mesh *m = &lib->meshes[i];
        NEED(fv + nv <= nverts && fi + ni <= nidx && fr + nr <= nruns && fi % 3 == 0 && ni % 3 == 0,
             "FW-ERROR models %s: mesh %u out of range", what, (unsigned)i);
        m->v = lib->verts + fv;
        m->nv = nv;
        m->idx = lib->idx + fi;
        m->nidx = ni;
        m->runs = lib->runs + fr;
        m->nruns = nr;
        m->ao = lib->ao ? lib->ao + fv : NULL;
        for (k = 0; k < ni; k++)
            NEED(m->idx[k] < nv, "FW-ERROR models %s: mesh %u's index %u past its vertices", what, (unsigned)i,
                 (unsigned)m->idx[k]);
        for (k = 0; k < nr; k++)
            NEED(m->runs[k].first + m->runs[k].count <= ni, "FW-ERROR models %s: mesh %u's run out of range", what,
                 (unsigned)i);
    }
    for (i = 0; i < nmats; i++) {
        const uint8_t *r = mat.p + i * 28;
        dgk_model_material *m = &lib->materials[i];
        m->name = str_at(&strs, rd32(r));
        memcpy(m->rgba, r + 4, 4);
        m->flags = rd32(r + 8);
        m->paint = rd32(r + 12);
        m->glow = str_at(&strs, rd32(r + 16));
        m->glint = rdf(r + 20);
        m->texture = str_at(&strs, rd32(r + 24));
        NEED(m->name && m->glow && m->texture, "FW-ERROR models %s: a material's name out of range", what);
    }
    for (i = 0; i < nnodes; i++) {
        const uint8_t *r = nod.p + i * 108;
        dgk_model_node *n = &lib->nodes[i];
        float a[3], rot[9];
        n->name = str_at(&strs, rd32(r));
        n->parent = (int32_t)rd32(r + 4);
        n->hidden = rd32(r + 8) & 1;
        n->hint = rd32(r + 12);
        for (k = 0; k < 3; k++)
            a[k] = rdf(r + 16 + k * 4);
        lib->node_axis[i] = (uint8_t)(fabsf(a[0]) >= fabsf(a[1]) && fabsf(a[0]) >= fabsf(a[2]) ? 0 :
                                      fabsf(a[1]) >= fabsf(a[2]) ? 1 : 2);
        mat_vec(P, a, n->hint_axis);
        n->channel = str_at(&strs, rd32(r + 28));
        n->far_m = rdf(r + 32);
        for (k = 0; k < 3; k++)
            n->pivot[k] = rdf(r + 36 + k * 4);
        mat_vec(P, n->pivot, n->pivot);
        for (k = 0; k < 9; k++)
            rot[k] = rdf(r + 48 + k * 4);
        mat_conj(P, rot, n->rot);
        for (k = 0; k < DGK_MODEL_LEVELS; k++) {
            n->mesh[k] = (int32_t)rd32(r + 84 + k * 4);
            NEED(n->mesh[k] < (int)nmeshes, "FW-ERROR models %s: node %u's mesh out of range", what, (unsigned)i);
        }
        n->first_box = rd32(r + 100);
        n->nboxes = rd32(r + 104);
        NEED(n->name && n->channel && n->first_box + n->nboxes <= nboxes,
             "FW-ERROR models %s: node %u out of range", what, (unsigned)i);
    }
    for (i = 0; i < npts; i++) {
        const uint8_t *r = pnt.p + i * 36;
        dgk_model_point *q = &lib->points[i];
        q->name = str_at(&strs, rd32(r));
        q->node = (int)rd32(r + 4);
        for (k = 0; k < 3; k++) {
            q->pos[k] = rdf(r + 8 + k * 4);
            q->dir[k] = rdf(r + 20 + k * 4);
        }
        q->size = rdf(r + 32);
        mat_vec(P, q->pos, q->pos);
        mat_vec(P, q->dir, q->dir);
        NEED(q->name, "FW-ERROR models %s: a point's name out of range", what);
    }
    for (i = 0; i < nboxes; i++) {
        const uint8_t *r = shd.p + i * 32;
        dgk_model_box *b = &lib->boxes[i];
        float h[3];
        b->node = (int)rd32(r);
        b->kind = rd32(r + 4);
        for (k = 0; k < 3; k++) {
            b->centre[k] = rdf(r + 8 + k * 4);
            h[k] = rdf(r + 20 + k * 4);
        }
        mat_vec(P, b->centre, b->centre);
        for (k = 0; k < 3; k++)
            b->half[k] = fabsf(P[k * 3]) * h[0] + fabsf(P[k * 3 + 1]) * h[1] + fabsf(P[k * 3 + 2]) * h[2];
    }
    for (i = 0; i < nkeys; i++) {
        lib->keys[i].t = rdf(key.p + i * 16);
        for (k = 0; k < 3; k++)
            lib->keys[i].v[k] = rdf(key.p + i * 16 + 4 + k * 4);
    }
    for (i = 0; i < ntracks; i++) {
        const uint8_t *r = trk.p + i * 12;
        uint32_t fk = rd32(r + 4), nk = rd32(r + 8);
        NEED(fk + nk <= nkeys, "FW-ERROR models %s: track %u out of range", what, (unsigned)i);
        lib->tracks[i].node = (int32_t)rd32(r);
        lib->tracks[i].keys = lib->keys + fk;
        lib->tracks[i].nkeys = nk;
    }
    for (i = 0; i < nclips; i++) {
        const uint8_t *r = clp.p + i * 20;
        uint32_t ft = rd32(r + 12), nt = rd32(r + 16);
        dgk_model_clip *c = &lib->clips[i];
        c->name = str_at(&strs, rd32(r));
        c->length = rdf(r + 4);
        c->flags = rd32(r + 8);
        NEED(c->name && ft + nt <= ntracks, "FW-ERROR models %s: clip %u out of range", what, (unsigned)i);
        c->tracks = lib->tracks + ft;
        c->ntracks = nt;
    }
    for (i = 0; i < ntex; i++) {
        const uint8_t *r = tex.p + i * 20;
        dgk_model_texture *t = &lib->textures[i];
        uint32_t off = rd32(r + 12), size = rd32(r + 16);
        t->name = str_at(&strs, rd32(r));
        t->w = rd32(r + 4);
        t->h = rd32(r + 8);
        NEED(t->name && off + size <= txd.size && size == t->w * t->h * 4,
             "FW-ERROR models %s: texture %u out of range", what, (unsigned)i);
        t->rgba = txd.p + off;
    }
    for (i = 0; i < nmodels; i++) {
        const uint8_t *r = mdls.p + 16 + i * 100;
        dgk_model *m = &lib->models[i];
        uint32_t fn = rd32(r + 4), nn = rd32(r + 8), fp = rd32(r + 12), np = rd32(r + 16), fc = rd32(r + 20),
                 nc = rd32(r + 24), fm = rd32(r + 28), nm = rd32(r + 32), ft = rd32(r + 36), nt = rd32(r + 40);
        float lo[3], hi[3], c;
        int j;
        m->name = str_at(&strs, rd32(r));
        NEED(m->name && fn + nn <= nnodes && fp + np <= npts && fc + nc <= nclips && fm + nm <= nmats &&
             ft + nt <= ntex && nn >= 1, "FW-ERROR models %s: model %u out of range", what, (unsigned)i);
        NEED(nn <= DGK_MODEL_NODES_MAX, "FW-ERROR models %s: model %s has %u nodes (at most %d)", what, m->name,
             (unsigned)nn, DGK_MODEL_NODES_MAX);
        m->nodes = lib->nodes + fn;
        m->nnodes = nn;
        m->points = lib->points + fp;
        m->npoints = np;
        m->clips = lib->clips + fc;
        m->nclips = nc;
        m->materials = lib->materials + fm;
        m->nmaterials = nm;
        m->textures = lib->textures + ft;
        m->ntextures = nt;
        m->lib = lib;
        for (k = 0; k < DGK_MODEL_LEVELS; k++)
            m->budget[k] = rd32(r + 44 + k * 4);
        for (k = 0; k < 3; k++) {
            lo[k] = rdf(r + 60 + k * 4);
            hi[k] = rdf(r + 72 + k * 4);
            m->centre[k] = rdf(r + 84 + k * 4);
        }
        m->radius = rdf(r + 96);
        mat_vec(P, m->centre, m->centre);
        for (k = 0; k < 3; k++) {       /* the box's corners turned: their extent */
            m->bmin[k] = 1e30f;
            m->bmax[k] = -1e30f;
        }
        for (j = 0; j < 8; j++) {
            float corner[3] = { j & 1 ? hi[0] : lo[0], j & 2 ? hi[1] : lo[1], j & 4 ? hi[2] : lo[2] };
            mat_vec(P, corner, corner);
            for (k = 0; k < 3; k++) {
                c = corner[k];
                m->bmin[k] = c < m->bmin[k] ? c : m->bmin[k];
                m->bmax[k] = c > m->bmax[k] ? c : m->bmax[k];
            }
        }
        for (j = 0; j < (int)nn; j++) {
            const dgk_model_node *n = &m->nodes[j];
            NEED(n->parent < j && (j == 0) == (n->parent < 0), "FW-ERROR models %s: model %s's node %s's parent",
                 what, m->name, n->name);
            for (k = 0; k < n->nboxes; k++)
                NEED(lib->boxes[n->first_box + k].node == j, "FW-ERROR models %s: a box's node", what);
        }
        for (j = 0; j < (int)np; j++)
            NEED(m->points[j].node >= 0 && m->points[j].node < (int)nn, "FW-ERROR models %s: a point's node", what);
        for (j = 0; j < (int)nn; j++)    /* each mesh's runs name the model's own materials */
            for (k = 0; k < DGK_MODEL_LEVELS; k++) {
                const dgk_model_mesh *ms = m->nodes[j].mesh[k] >= 0 ? &lib->meshes[m->nodes[j].mesh[k]] : NULL;
                uint32_t q;
                for (q = 0; ms && q < ms->nruns; q++)
                    NEED(ms->runs[q].material < nm, "FW-ERROR models %s: model %s's mesh names material %u of %u",
                         what, m->name, (unsigned)ms->runs[q].material, (unsigned)nm);
            }
        for (j = 0; j < (int)nc; j++)
            for (k = 0; k < m->clips[j].ntracks; k++)
                NEED(m->clips[j].tracks[k].node < (int)nn, "FW-ERROR models %s: a track's node", what);
    }
    return 0;
}

int dgk_models_load(dgk_models *lib, const char *path, const float basis[9])
{
    memset(lib, 0, sizeof *lib);
    if (dgk_pak_load(&lib->pak, path) != 0)
        return -1;
    return decode(lib, path, basis);
}

int dgk_models_load_mem(dgk_models *lib, const void *data, uint32_t size, const float basis[9])
{
    memset(lib, 0, sizeof *lib);
    if (dgk_pak_load_mem(&lib->pak, data, size) != 0)
        return -1;
    return decode(lib, "(linked in)", basis);
}

int dgk_models_open_mem(dgk_models *lib, const void *data, uint32_t size, const float basis[9])
{
    memset(lib, 0, sizeof *lib);
    if (dgk_pak_open_mem(&lib->pak, data, size) != 0)
        return -1;
    return decode(lib, "(linked in)", basis);
}

/* ---- finding ------------------------------------------------------------------------------------------------- */

const dgk_model *dgk_model_find(const dgk_models *lib, const char *name)
{
    uint32_t i;
    for (i = 0; i < lib->nmodels; i++)
        if (!strcmp(lib->models[i].name, name))
            return &lib->models[i];
    return NULL;
}

int dgk_model_node_index(const dgk_model *m, const char *name)
{
    uint32_t i;
    for (i = 0; i < m->nnodes; i++)
        if (!strcmp(m->nodes[i].name, name))
            return (int)i;
    return -1;
}

int dgk_model_clip_index(const dgk_model *m, const char *name)
{
    uint32_t i;
    for (i = 0; i < m->nclips; i++)
        if (!strcmp(m->clips[i].name, name))
            return (int)i;
    return -1;
}

const dgk_model_point *dgk_model_point_find(const dgk_model *m, const char *name)
{
    uint32_t i;
    for (i = 0; i < m->npoints; i++)
        if (!strcmp(m->points[i].name, name))
            return &m->points[i];
    return NULL;
}

const dgk_model_mesh *dgk_model_mesh_at(const dgk_model *m, int node, int level)
{
    if (node < 0 || node >= (int)m->nnodes)
        return NULL;
    if (level >= DGK_MODEL_LEVELS)
        level = DGK_MODEL_LEVELS - 1;
    for (; level >= 0; level--)
        if (m->nodes[node].mesh[level] >= 0)
            return &m->lib->meshes[m->nodes[node].mesh[level]];
    return NULL;
}

/* ---- posing ---------------------------------------------------------------------------------------------------- */

void dgk_model_pose_rest(const dgk_model *m, dgk_model_pose *p)
{
    uint32_t i;
    memset(p, 0, sizeof *p);
    p->n = m->nnodes;
    for (i = 0; i < m->nnodes; i++) {
        p->visible[i] = !m->nodes[i].hidden;
        p->hint[i] = m->nodes[i].hint == DGK_HINT_SCALE ? 1.0f : 0.0f;
    }
}

static void sample(const dgk_model_track *tr, float t, float length, uint32_t flags, float out[3])
{
    const dgk_model_key *k0, *k1;
    float t0, t1, f;
    uint32_t i = 0, k;
    int loop = flags & DGK_CLIP_LOOP;
    if (!tr->nkeys) {
        out[0] = out[1] = out[2] = 0;
        return;
    }
    if (tr->nkeys == 1) {
        memcpy(out, tr->keys[0].v, 3 * sizeof(float));
        return;
    }
    if (loop)
        t = length > 0 ? t - floorf(t / length) * length : 0;
    else
        t = t < 0 ? 0 : t > length ? length : t;
    while (i < tr->nkeys && tr->keys[i].t <= t)
        i++;
    if (i == 0 || i == tr->nkeys) {
        if (!loop) {
            memcpy(out, tr->keys[i ? i - 1 : 0].v, 3 * sizeof(float));
            return;
        }
        k0 = &tr->keys[tr->nkeys - 1];
        k1 = &tr->keys[0];
        t0 = i ? k0->t : k0->t - length;
        t1 = i ? k1->t + length : k1->t;
    } else {
        k0 = &tr->keys[i - 1];
        k1 = &tr->keys[i];
        t0 = k0->t;
        t1 = k1->t;
    }
    f = t1 <= t0 ? 0 : (t - t0) / (t1 - t0);
    if (flags & DGK_CLIP_SMOOTH)
        f = f * f * (3 - 2 * f);
    for (k = 0; k < 3; k++)
        out[k] = k0->v[k] + (k1->v[k] - k0->v[k]) * f;
}

void dgk_model_pose_clip(const dgk_model *m, dgk_model_pose *p, int clip, float t, float weight)
{
    const dgk_model_clip *c;
    uint32_t i, k;
    if (clip < 0 || clip >= (int)m->nclips)
        return;
    c = &m->clips[clip];
    for (i = 0; i < c->ntracks; i++) {
        float v[3], *to;
        sample(&c->tracks[i], t, c->length, c->flags, v);
        to = c->tracks[i].node < 0 ? p->root : p->ang[c->tracks[i].node];
        for (k = 0; k < 3; k++)
            to[k] += (v[k] - to[k]) * weight;
    }
}

void dgk_model_pose_world(const dgk_model *m, const dgk_model_pose *p, float (*world)[12])
{
    const float *P = m->lib->basis;
    uint32_t i, k;
    for (i = 0; i < m->nnodes; i++) {
        const dgk_model_node *n = &m->nodes[i];
        int axis = m->lib->node_axis[n - m->lib->nodes];
        float r[9], t[9], local[9], tr[3];
        /* the pose's turn in the models' terms: yaw . pitch . roll, then the hint */
        rot_yaw(p->ang[i][0], r);
        rot_pitch(p->ang[i][1], t);
        mat_mul(r, t, r);
        rot_roll(p->ang[i][2], t);
        mat_mul(r, t, r);
        if (n->hint == DGK_HINT_SPIN || n->hint == DGK_HINT_STEER) {
            if (axis == 0)
                rot_pitch(-p->hint[i], t);
            else if (axis == 1)
                rot_yaw(p->hint[i], t);
            else
                rot_roll(p->hint[i], t);
            mat_mul(r, t, r);
        } else if (n->hint == DGK_HINT_SCALE) {
            float s[9] = { 1, 0, 0, 0, 1, 0, 0, 0, 1 };
            s[axis * 4] = p->hint[i];
            mat_mul(r, s, r);
        }
        mat_conj(P, r, t);                  /* into the game's frame */
        mat_mul(n->rot, t, local);
        memcpy(tr, n->pivot, sizeof tr);
        if (i == 0) {
            float off[3];
            mat_vec(P, p->root, off);
            for (k = 0; k < 3; k++)
                tr[k] += off[k];
        }
        if (n->parent < 0) {
            memcpy(world[i], local, sizeof local);
            memcpy(world[i] + 9, tr, sizeof tr);
        } else {
            const float *pw = world[n->parent];
            mat_mul(pw, local, world[i]);
            mat_vec(pw, tr, world[i] + 9);
            for (k = 0; k < 3; k++)
                world[i][9 + k] += pw[9 + k];
        }
    }
}

int dgk_model_check_point(const dgk_model *m, const char *name, const float expect[3], float tolerance)
{
    const dgk_model_point *q = dgk_model_point_find(m, name);
    float world[DGK_MODEL_NODES_MAX][12], at[3], d = 0;
    dgk_model_pose p;
    int k;
    if (!q) {
        dgk_log("FW-WARN model %s: no point %s", m->name, name);
        return -1;
    }
    dgk_model_pose_rest(m, &p);
    dgk_model_pose_world(m, &p, world);
    mat_vec(world[q->node], q->pos, at);
    for (k = 0; k < 3; k++) {
        at[k] += world[q->node][9 + k];
        d = fabsf(at[k] - expect[k]) > d ? fabsf(at[k] - expect[k]) : d;
    }
    if (d > tolerance) {
        dgk_log("FW-WARN model %s: point %s at (%.3f %.3f %.3f), the game's (%.3f %.3f %.3f)", m->name, name,
                at[0], at[1], at[2], expect[0], expect[1], expect[2]);
        return -1;
    }
    return 0;
}
