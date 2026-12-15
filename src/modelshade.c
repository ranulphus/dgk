/* modelshade.c - a model's corners handed to a game, and their colours (dgk/modelrender.h): no GL, so tools and
 * tests link it. The colours' expressions are the games' own, statement for statement (Echoes' shipmesh.c, Pilot
 * Islands' craft.c): on the x87 an expression rounds only where it is stored, so a game moved onto this draws the
 * same bytes. */
#include "dgk/modelrender.h"
#include <string.h>

/* ---- fill (Fifth Wheel's vehmodel.c add_node, as was) ------------------------------------------------------------ */

int dgk_model_fill(const dgk_model *m, int node, int level, const float w[12], const uint32_t *paint,
                   const dgk_model_sink *s)
{
    enum { MAXV = 4096 };
    static int made[MAXV];
    static uint32_t made_rgb[MAXV];
    const dgk_model_mesh *mesh = node >= 0 ? dgk_model_mesh_at(m, node, level) : NULL;
    uint32_t r, k;
    int tris = 0;
    if (!mesh)
        return 0;
    if (mesh->nv > MAXV)
        return -1;
    for (k = 0; k < mesh->nv; k++)
        made[k] = -1;
    for (r = 0; r < mesh->nruns; r++) {
        const dgk_model_material *mat = &m->materials[mesh->runs[r].material];
        uint32_t rgb = (uint32_t)mat->rgba[0] << 16 | (uint32_t)mat->rgba[1] << 8 | mat->rgba[2];
        int t[3];
        if ((mat->flags & DGK_MAT_PAINT) && paint)
            rgb = paint[mat->paint & 3];
        for (k = 0; k < mesh->runs[r].count; k++) {
            uint32_t v = mesh->idx[mesh->runs[r].first + k], rgbv = rgb;
            if (mesh->ao && mesh->ao[v] < 255) {    /* (format 1.1) the baked shading in the base colour */
                uint32_t a = mesh->ao[v];
                rgbv = ((rgb >> 16 & 255) * a / 255) << 16 | ((rgb >> 8 & 255) * a / 255) << 8 | (rgb & 255) * a / 255;
            }
            if (made[v] < 0 || made_rgb[v] != rgbv) {
                const dgk_model_vertex *mv = &mesh->v[v];
                float p[3], n[3];
                int i;
                for (i = 0; i < 3; i++) {
                    p[i] = w[i * 3] * mv->pos[0] + w[i * 3 + 1] * mv->pos[1] + w[i * 3 + 2] * mv->pos[2] + w[9 + i];
                    n[i] = w[i * 3] * mv->nrm[0] + w[i * 3 + 1] * mv->nrm[1] + w[i * 3 + 2] * mv->nrm[2];
                }
                made[v] = s->vertex(s->ctx, p, n, mv->uv, rgbv, mat);
                made_rgb[v] = rgbv;
            }
            t[k % 3] = made[v];
            if (k % 3 == 2) {
                s->tri(s->ctx, t[0], t[1], t[2]);
                tris++;
            }
        }
    }
    return tris;
}

/* ---- the colour of a corner -------------------------------------------------------------------------------------- */

void dgk_model_colour(const dgk_model_light *l, const dgk_model_material *mat, const float n[3], uint8_t out[4])
{
    dgk_model_colour_ao(l, mat, n, 255, out);
}

void dgk_model_colour_ao(const dgk_model_light *l, const dgk_model_material *mat, const float n[3], int ao,
                         uint8_t out[4])
{
    dgk_model_colour_v(l, mat, n, NULL, ao, out);
}

void dgk_model_colour_v(const dgk_model_light *l, const dgk_model_material *mat, const float n[3], const float v[3],
                        int ao, uint8_t out[4])
{
    float base[3];
    int k;
    for (k = 0; k < 3; k++)
        base[k] = (mat->flags & DGK_MAT_PAINT) && l->paint ? l->paint[mat->paint & 3][k] : mat->rgba[k] * (1.0f / 255);
    out[3] = mat->rgba[3];
    if (mat->flags & DGK_MAT_UNLIT) {                   /* its own colour, never the paint (craft.c's); fogged */
        if (l->fog == 0) {
            memcpy(out, mat->rgba, 4);
            return;
        }
        for (k = 0; k < 3; k++) {
            float c = (mat->rgba[k] * (1.0f / 255) * (1 - l->fog) + l->fog_rgb[k] * l->fog) * 255.0f;
            out[k] = (uint8_t)(c > 255 ? 255 : c < 0 ? 0 : c);
        }
        return;
    }
    if (l->shade) {                                     /* the game's shade (Echoes' shipmesh.c, as was) */
        float add = 0, shade = l->shade(l, mat, n, v, base, &add), rgb[3];
        if (ao < 255)                                   /* (the baked shading: the light kept) */
            shade *= ao * (1.0f / 255);
        if (add != 0)                                   /* (a white highlight added: the shine) */
            for (k = 0; k < 3; k++)
                rgb[k] = ((base[k] * shade + add) * (1 - l->fog) + l->fog_rgb[k] * l->fog) * 255.0f;
        else
            for (k = 0; k < 3; k++)
                rgb[k] = (base[k] * shade * (1 - l->fog) + l->fog_rgb[k] * l->fog) * 255.0f;
        for (k = 0; k < 3; k++)
            out[k] = (uint8_t)(rgb[k] > 255 ? 255 : rgb[k] < 0 ? 0 : rgb[k]);
        return;
    }
    {                                                   /* the curve (Pilot Islands' craft.c, as was) */
        float d, h = 0;
        d = n[0] * l->sun[0] + n[1] * l->sun[1] + n[2] * l->sun[2];
        if (l->wrap != 0)
            d = d * (1 - l->wrap) + l->wrap;
        d = d > 0 ? d : 0;
        if (l->spec_k != 0) {
            int i;
            h = n[0] * l->spec_h[0] + n[1] * l->spec_h[1] + n[2] * l->spec_h[2];
            h = h > 0 ? h : 0;
            for (i = 0; i < l->spec_squares; i++)
                h *= h;
            h *= l->spec_k * l->spec_k2;
        }
        if (ao < 255)                                   /* (the baked shading: the light kept, the glint's not) */
            for (k = 0; k < 3; k++)
                base[k] *= ao * (1.0f / 255);
        for (k = 0; k < 3; k++) {
            float cc = base[k] * (l->ambient_rgb[k] + l->sun_rgb[k] * d) + h;
            if (l->fog != 0)
                cc = cc * (1 - l->fog) + l->fog_rgb[k] * l->fog;
            out[k] = (uint8_t)(cc >= 1 ? 255 : cc <= 0 ? 0 : cc * 255);
        }
    }
}
