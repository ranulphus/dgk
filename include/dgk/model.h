/* dgk/model.h - models made by tools/mdl from the text format (docs/models.md), loaded from a pack (a file, or one
 * linked in as a C array), turned once into the game's own frame, posed and drawn.
 *
 * The models' frame: metres, x the model's right, y up, z forward. A game names its own frame at load with a basis
 * (columns: the game's directions of the model's right, up and forward); every position, normal, point and node is
 * turned into it then, triangles' winding flipped when the turn is a mirror (det -1). Poses are given in the
 * model's terms (angles by their effect, below) and come out in the game's frame, so a wheel spun +90 degrees rolls
 * the same way in every game.
 *
 * Angles, degrees, by their effect (tools/mdl/model.py has the same):
 *   yaw +    the front turns toward the right;  pitch +  the front rises (a hanging limb swings forward);
 *   roll +   the right side goes down;          spin/steer about x: the top moves forward; about y: as yaw;
 *   about z: as roll. A node turns by yaw . pitch . roll (roll first).
 * The simulation never reads a model: points may mirror a game's values for drawing (dgk_model_check_point). */
#ifndef DGK_MODEL_H
#define DGK_MODEL_H

#include "dgk/base.h"
#include "dgk/pak.h"

#define DGK_MODEL_LEVELS 4              /* Low, Medium, High, Ultra */
#define DGK_MODEL_NODES_MAX 64          /* nodes a model (a pose's room) */
#define DGK_MODEL_FORMAT 1              /* the sections' major version (MDLS) */

enum {                                  /* material flags */
    DGK_MAT_PAINT = 1, DGK_MAT_GLASS = 2, DGK_MAT_METAL = 4, DGK_MAT_GLOW = 8, DGK_MAT_DECAL = 16,
    DGK_MAT_UNLIT = 32, DGK_MAT_TWO_SIDED = 64
};
enum { DGK_HINT_NONE, DGK_HINT_SPIN, DGK_HINT_STEER, DGK_HINT_SCALE };
enum { DGK_CLIP_LOOP = 1, DGK_CLIP_SMOOTH = 2 };

typedef struct dgk_model_vertex {
    float pos[3], nrm[3], uv[2];
    uint8_t rgba[4];                    /* the material's unlit colour */
} dgk_model_vertex;

typedef struct dgk_model_run {          /* triangles of one material: indices first .. first+count of the mesh */
    uint32_t material, first, count;
} dgk_model_run;

typedef struct dgk_model_mesh {         /* a node's geometry at a level, in the node's frame (the game's axes) */
    const dgk_model_vertex *v;
    uint32_t nv;
    const uint16_t *idx;                /* three a triangle, into v */
    uint32_t nidx;
    const dgk_model_run *runs;
    uint32_t nruns;
    const uint8_t *ao;                  /* (format 1.1, MVAO) each vertex's baked shading, 255 open: or NULL */
} dgk_model_mesh;

typedef struct dgk_model_material {
    const char *name;
    uint8_t rgba[4];
    uint32_t flags, paint;              /* paint: the slot (with DGK_MAT_PAINT) */
    const char *glow;                   /* the glow's channel ("" none) */
    float glint;
    const char *texture;                /* a texture's name ("" none): the game's own, or the pack's */
} dgk_model_material;

typedef struct dgk_model_node {
    const char *name;
    int parent;                         /* within the model; -1 for the root (node 0) */
    uint32_t hidden;                    /* hidden until the game shows it (a variant) */
    uint32_t hint;                      /* DGK_HINT_* */
    float hint_axis[3];                 /* the game's frame */
    const char *channel;                /* a scale hint's channel */
    float far_m;                        /* not drawn beyond (0: always) */
    float pivot[3];                     /* in the parent's frame */
    float rot[9];                       /* the rest rotation in the parent's frame, row-major */
    int mesh[DGK_MODEL_LEVELS];         /* into the models' meshes, -1 none */
    uint32_t first_box, nboxes;
} dgk_model_node;

typedef struct dgk_model_point {
    const char *name;
    int node;
    float pos[3], dir[3], size;         /* in its node's frame */
} dgk_model_point;

typedef struct dgk_model_box {          /* kind 0 a shadow's, 1 a collision's: for drawing and tools */
    int node;
    uint32_t kind;
    float centre[3], half[3];
} dgk_model_box;

typedef struct dgk_model_key {
    float t, v[3];                      /* yaw, pitch, roll; a root track's: the offset in metres */
} dgk_model_key;

typedef struct dgk_model_track {
    int node;                           /* -1: the root's offset */
    const dgk_model_key *keys;
    uint32_t nkeys;
} dgk_model_track;

typedef struct dgk_model_clip {
    const char *name;
    float length;
    uint32_t flags;                     /* DGK_CLIP_* */
    const dgk_model_track *tracks;
    uint32_t ntracks;
} dgk_model_clip;

typedef struct dgk_model_texture {
    const char *name;
    uint32_t w, h;
    const uint8_t *rgba;                /* w*h*4, rows top first */
} dgk_model_texture;

struct dgk_models;

typedef struct dgk_model {
    const char *name;
    const dgk_model_node *nodes;
    uint32_t nnodes;
    const dgk_model_point *points;
    uint32_t npoints;
    const dgk_model_clip *clips;
    uint32_t nclips;
    const dgk_model_material *materials;
    uint32_t nmaterials;
    const dgk_model_texture *textures;
    uint32_t ntextures;
    uint32_t budget[DGK_MODEL_LEVELS];  /* triangles a level (0: none given) */
    float bmin[3], bmax[3], centre[3], radius;  /* the rest pose, the game's frame */
    const struct dgk_models *lib;
} dgk_model;

typedef struct dgk_models {
    dgk_pak pak;
    float basis[9];                     /* columns: the game's right, up, forward of the model's; row-major */
    int mirror;                         /* the basis a mirror (det -1): windings were flipped */
    dgk_model *models;
    uint32_t nmodels;
    dgk_model_node *nodes;
    dgk_model_mesh *meshes;
    uint32_t nmeshes;
    dgk_model_vertex *verts;            /* every mesh's vertices and indices: in the pack itself where they need */
    uint16_t *idx;                      /* no turning, or the pack is the lib's own; else the lib's copies */
    dgk_model_run *runs;
    dgk_model_material *materials;
    dgk_model_point *points;
    dgk_model_box *boxes;
    dgk_model_clip *clips;
    dgk_model_track *tracks;
    dgk_model_key *keys;
    dgk_model_texture *textures;
    uint8_t *node_axis;                 /* (inside: each node's hint axis in the models' terms, 0 x 1 y 2 z) */
    const uint8_t *ao;                  /* (inside: MVAO, a byte a vertex, in the pack; or NULL) */
    int own_geometry;                   /* (inside: verts and idx are the lib's copies, freed with it) */
} dgk_models;

/* Loads a pack of models (0, or -1 with a logged reason), turned into the game's frame: basis, row-major, its
 * columns the game's directions of the model's right, up and forward (NULL: the models' own frame). */
int  dgk_models_load(dgk_models *lib, const char *path, const float basis[9]);
int  dgk_models_load_mem(dgk_models *lib, const void *data, uint32_t size, const float basis[9]);
/* The same from a pack linked in, used where it is: no copy of it, and none of its vertices when they need no
 * turning (a pack built with the game's basis, mdl.py build --basis; or no basis). The data must outlive the lib
 * and is never written. For a DOS game: the pack's megabytes once, not two or three times. */
int  dgk_models_open_mem(dgk_models *lib, const void *data, uint32_t size, const float basis[9]);
void dgk_models_free(dgk_models *lib);

const dgk_model *dgk_model_find(const dgk_models *lib, const char *name);    /* NULL if none */
int dgk_model_node_index(const dgk_model *m, const char *name);                    /* -1 if none */
int dgk_model_clip_index(const dgk_model *m, const char *name);                    /* -1 if none */
const dgk_model_point *dgk_model_point_find(const dgk_model *m, const char *name);    /* NULL if none */
/* A node's mesh at a level, or the nearest lower level's (NULL if it has none). */
const dgk_model_mesh *dgk_model_mesh_at(const dgk_model *m, int node, int level);
/* A point's place in the model's rest pose (the game's frame), against the game's own value: 0 if within
 * tolerance, else -1 with a logged FW-WARN (assets never change a simulation: they only mirror it). */
int dgk_model_check_point(const dgk_model *m, const char *name, const float expect[3], float tolerance);

/* A pose: each node's angles (yaw, pitch, roll, the model's terms), hint (degrees for spin and steer, a factor for
 * scale), visibility; the root's offset (metres, the model's terms). */
typedef struct dgk_model_pose {
    uint32_t n;
    float ang[DGK_MODEL_NODES_MAX][3];
    float hint[DGK_MODEL_NODES_MAX];
    uint8_t visible[DGK_MODEL_NODES_MAX];
    float root[3];
} dgk_model_pose;

void dgk_model_pose_rest(const dgk_model *m, dgk_model_pose *p);           /* no angles, hints 0 (scale 1), shown */
/* A clip at t seconds (looping clips wrap) blended into the pose by weight (1: its angles replace the pose's; 0.5:
 * halfway, so a walk blends into a run); nodes the clip doesn't move keep theirs. */
void dgk_model_pose_clip(const dgk_model *m, dgk_model_pose *p, int clip, float t, float weight);
/* Each node's place in the game's frame: world[i] = { 3x3 row-major, then the translation }. */
void dgk_model_pose_world(const dgk_model *m, const dgk_model_pose *p, float (*world)[12]);
/* Draws the visible nodes at a level with their unlit colours (vertex arrays; the game's GL state otherwise;
 * glow materials too): for tools and simple games; most light their own. */
void dgk_model_draw(const dgk_model *m, int level, const float (*world)[12], const dgk_model_pose *p);

#endif
