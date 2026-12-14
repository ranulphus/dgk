/* modeldraw.c - drawing models with their unlit colours (dgk/model.h's dgk_model_draw): apart from model.c, so
 * loading and posing need no GL (tools, tests, servers). */
#include "dgk/model.h"
#include "dgk/gfx.h"
#include <GL/gl.h>

/* ---- drawing ---------------------------------------------------------------------------------------------------- */

void dgk_model_draw(const dgk_model *m, int level, const float (*world)[12], const dgk_model_pose *p)
{
    uint32_t i;
    glEnableClientState(GL_VERTEX_ARRAY);
    glEnableClientState(GL_COLOR_ARRAY);
    glEnableClientState(GL_NORMAL_ARRAY);
    for (i = 0; i < m->nnodes; i++) {
        const dgk_model_mesh *mesh = dgk_model_mesh_at(m, (int)i, level);
        const float *w = world[i];
        float gl[16] = { w[0], w[3], w[6], 0, w[1], w[4], w[7], 0, w[2], w[5], w[8], 0, w[9], w[10], w[11], 1 };
        if (!mesh || (p && !p->visible[i]))
            continue;
        glPushMatrix();
        glMultMatrixf(gl);
        glVertexPointer(3, GL_FLOAT, sizeof(dgk_model_vertex), mesh->v->pos);
        glNormalPointer(GL_FLOAT, sizeof(dgk_model_vertex), mesh->v->nrm);
        glColorPointer(4, GL_UNSIGNED_BYTE, sizeof(dgk_model_vertex), mesh->v->rgba);
        glDrawElements(GL_TRIANGLES, (GLsizei)mesh->nidx, GL_UNSIGNED_SHORT, mesh->idx);
        dgk_gfx_tris += mesh->nidx / 3;
        dgk_gfx_draws++;
        glPopMatrix();
    }
    glDisableClientState(GL_NORMAL_ARRAY);
    glDisableClientState(GL_COLOR_ARRAY);
    glDisableClientState(GL_VERTEX_ARRAY);
}
