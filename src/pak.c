/* pak.c - loading packs (see dgk/pak.h). */
#include "dgk/pak.h"
#include "dgk/log.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static uint32_t rd32(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

/* The header, the section table and every section checked (sizes compared without wrapping, so a damaged pack
 * can't pass them by overflow); p->data holds size bytes. name: the file's path, or "in memory". */
static int check(dgk_pak *p, uint32_t size, const char *name)
{
    uint32_t i, table_off;
    if (memcmp(p->data, "DGKP", 4) || (p->data[4] | p->data[5] << 8) != DGK_PAK_MAJOR || rd32(p->data + 16) != size) {
        dgk_log("FW-ERROR pack %s: not a version %d pack of %u bytes", name, DGK_PAK_MAJOR, (unsigned)size);
        return -1;
    }
    p->size = size;
    p->nsections = rd32(p->data + 8);
    p->seed = rd32(p->data + 24);
    table_off = rd32(p->data + 12);
    if (table_off > size || p->nsections > (size - table_off) / 16 ||
        dgk_crc32(0, p->data + table_off, p->nsections * 16u) != rd32(p->data + 20)) {
        dgk_log("FW-ERROR pack %s: bad section table", name);
        return -1;
    }
    p->table = (const uint32_t *)(p->data + table_off);
    for (i = 0; i < p->nsections; i++) {
        uint32_t off = p->table[i * 4 + 1], sz = p->table[i * 4 + 2];
        if (off > size || sz > size - off || dgk_crc32(0, p->data + off, sz) != p->table[i * 4 + 3]) {
            dgk_log("FW-ERROR pack %s: section %u damaged", name, (unsigned)i);
            return -1;
        }
    }
    return 0;
}

int dgk_pak_load(dgk_pak *p, const char *path)
{
    FILE *f = fopen(path, "rb");
    long n;
    memset(p, 0, sizeof *p);
    if (!f) {
        dgk_log("FW-ERROR pack %s: cannot open", path);
        return -1;
    }
    fseek(f, 0, SEEK_END);
    n = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (n >= 32 && (p->data = (uint8_t *)malloc((size_t)n)) != NULL)
        p->owned = 1;
    if (n < 32 || !p->data || fread(p->data, 1, (size_t)n, f) != (size_t)n) {
        fclose(f);
        dgk_pak_free(p);
        dgk_log("FW-ERROR pack %s: cannot read", path);
        return -1;
    }
    fclose(f);
    if (check(p, (uint32_t)n, path)) {
        dgk_pak_free(p);
        return -1;
    }
    return 0;
}

int dgk_pak_load_mem(dgk_pak *p, const void *data, uint32_t size)
{
    memset(p, 0, sizeof *p);
    if (size < 32 || !(p->data = (uint8_t *)malloc(size))) {
        dgk_log("FW-ERROR pack in memory: %u bytes", (unsigned)size);
        return -1;
    }
    memcpy(p->data, data, size);
    p->owned = 1;
    if (check(p, size, "in memory")) {
        dgk_pak_free(p);
        return -1;
    }
    return 0;
}

int dgk_pak_open_mem(dgk_pak *p, const void *data, uint32_t size)
{
    memset(p, 0, sizeof *p);
    if (!data || size < 32) {
        dgk_log("FW-ERROR pack in memory: %u bytes", (unsigned)size);
        return -1;
    }
    p->data = (uint8_t *)(uintptr_t)data;            /* (read, never written: check and dgk_pak_section only) */
    if (check(p, size, "in memory")) {
        memset(p, 0, sizeof *p);
        return -1;
    }
    return 0;
}

void dgk_pak_free(dgk_pak *p)
{
    if (p->owned)
        free(p->data);
    memset(p, 0, sizeof *p);
}

const void *dgk_pak_section(const dgk_pak *p, uint32_t fourcc, uint32_t *size)
{
    uint32_t i;
    for (i = 0; i < p->nsections; i++)
        if (p->table[i * 4] == fourcc) {
            if (size)
                *size = p->table[i * 4 + 2];
            return p->data + p->table[i * 4 + 1];
        }
    return NULL;
}
