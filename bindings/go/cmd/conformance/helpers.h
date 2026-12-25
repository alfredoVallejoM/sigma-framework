#ifndef SIGMA_GO_CONFORMANCE_HELPERS_H
#define SIGMA_GO_CONFORMANCE_HELPERS_H
#include <sigma.h>
#include <stdlib.h>
typedef struct input_state input_state;
input_state *input_new(const void *bytes, size_t n);
void input_free(input_state *state);
void input_mode(input_state *state, unsigned mode);
void *read_address(void);
void *reset_address(void);
void *run_address(void);
void *mode_new(unsigned mode);
unsigned mode_value(void *mode);
#endif
