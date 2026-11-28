#include "comm.h"
#include "emnr.h"
#include "nnr.h"

#define BLOCK 1024
typedef struct {
    int kind;
    double in[2 * BLOCK];
    double out[2 * BLOCK];
    EMNR emnr;
    NNR nnr;
} wdsp_state;

void *wdsp_create(int kind)
{
    wdsp_state *s = calloc(1, sizeof(*s));
    if (!s) return NULL;
    s->kind = kind;
    if (kind == 1) {
        s->emnr = create_emnr(1, 0, BLOCK, s->in, s->out,
                              1024, 4, 48000, 0, 1.0, 0, 0, 0);
        if (!s->emnr) { free(s); return NULL; }
    } else if (kind == 2 || kind == 3) {
        s->nnr = create_nnr(1, 0, BLOCK, s->in, s->out, 48000, -20.0, 0);
        if (!s->nnr || setModel_nnr(s->nnr, kind == 3 ? 1 : 0) != (kind == 3 ? 1 : 0)
            || !ready_nnr(s->nnr)) {
            if (s->nnr) destroy_nnr(s->nnr);
            free(s);
            return NULL;
        }
    } else {
        free(s);
        return NULL;
    }
    return s;
}

int wdsp_process(void *handle, const double *input, double *output)
{
    wdsp_state *s = handle;
    if (!s || !input || !output) return 0;
    for (int i = 0; i < BLOCK; ++i) {
        s->in[2 * i] = input[i];
        s->in[2 * i + 1] = 0.0;
    }
    if (s->kind == 1) xemnr(s->emnr, 0);
    else xnnr(s->nnr, 0);
    for (int i = 0; i < BLOCK; ++i) output[i] = s->out[2 * i];
    return BLOCK;
}

void wdsp_destroy(void *handle)
{
    wdsp_state *s = handle;
    if (!s) return;
    if (s->emnr) destroy_emnr(s->emnr);
    if (s->nnr) destroy_nnr(s->nnr);
    free(s);
}
