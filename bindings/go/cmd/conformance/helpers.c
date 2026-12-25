/* Callback storage is C-owned. No retained Go pointer or algorithm lives here. */
#include "helpers.h"
#include <string.h>
struct input_state { unsigned char *bytes; size_t n, offset, resets; unsigned mode; };
extern sigma_status goRun(void *user, sigma_tasks *tasks);
extern sigma_status goCancel(void);
input_state *input_new(const void *bytes, size_t n) {
    input_state *state = calloc(1, sizeof(*state));
    if (!state) return NULL;
    state->bytes = malloc(n ? n : 1);
    if (!state->bytes) { free(state); return NULL; }
    if (n) memcpy(state->bytes, bytes, n);
    state->n = n; return state;
}
void input_free(input_state *state) { if (state) { free(state->bytes); free(state); } }
void input_mode(input_state *state, unsigned mode) { state->mode = mode; }
static sigma_status SIGMA_CALL read_input(void *user, uint8_t *dst, size_t cap, size_t *written) {
    input_state *state = user;
    *written = 0;
    if (state->mode == 1) return SIGMA_IO;
    if (state->mode == 2) { *written = cap + 1; return SIGMA_OK; }
    if (state->mode == 4 && goCancel() != SIGMA_OK) return SIGMA_CALLBACK;
    const size_t n = state->n - state->offset < cap ? state->n - state->offset : cap;
    if (n) {
        memcpy(dst, state->bytes + state->offset, n);
        if (state->mode == 3 && state->resets >= 2 && state->offset == 0) dst[0] ^= 1;
    }
    state->offset += n; *written = n; return SIGMA_OK;
}
static sigma_status SIGMA_CALL reset_input(void *user) {
    input_state *state = user; state->offset = 0; ++state->resets; return SIGMA_OK;
}
void *read_address(void) { return (void *)read_input; }
void *reset_address(void) { return (void *)reset_input; }
void *run_address(void) { return (void *)goRun; }
void *mode_new(unsigned value) { unsigned *mode = malloc(sizeof(*mode)); if (mode) *mode = value; return mode; }
unsigned mode_value(void *mode) { return *(unsigned *)mode; }
