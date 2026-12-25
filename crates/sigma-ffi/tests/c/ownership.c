/* Real ABI client: compile as C11, or include from ownership.cpp as C++17.
   No private Rust declarations or primitive implementations are used. */
#include "sigma.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(expression) do { if (!(expression)) { \
    fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #expression); goto cleanup; \
} } while (0)
#define DROP(function, value) do { function(value); (value) = NULL; } while (0)
#define MAX_COPY ((size_t)2 * 1024 * 1024)

static int field_bytes(const sigma_result *result, uint32_t field, uint8_t **bytes, size_t *n) {
    size_t needed = 0;
    *bytes = NULL;
    *n = 0;
    if (sigma_v1_result_copy(result, field, 0, 0, NULL, 0, &needed) != SIGMA_OK ||
        needed == 0 || needed > MAX_COPY) return 0;
    *bytes = (uint8_t *)malloc(needed);
    if (*bytes == NULL) return 0;
    if (sigma_v1_result_copy(result, field, 0, 0, *bytes, needed, n) != SIGMA_OK || *n != needed) {
        free(*bytes); *bytes = NULL; return 0;
    }
    return 1;
}

static int wire_equals(const sigma_result *result, const uint8_t *wire, size_t n) {
    uint8_t *actual = NULL;
    size_t size = 0;
    int equal = field_bytes(result, SIGMA_WIRE, &actual, &size) && size == n && memcmp(actual, wire, n) == 0;
    free(actual);
    return equal;
}

static int discovery_and_errors(void) {
    sigma_context *context = NULL;
    sigma_result *result = NULL;
    sigma_source *source = NULL;
    sigma_options *options = NULL;
    uint8_t *version = NULL;
    uint8_t matched = 99;
    size_t needed = 99, n = 0, i = 0;
    int success = 0;
    CHECK(sigma_v1_abi() == UINT32_C(0x00010000));
    CHECK((sigma_v1_capabilities() & ~(uint64_t)31) == 0);
    CHECK(sigma_v1_version(NULL, 0, &n) == SIGMA_OK && n > 0 && n < 128);
    version = (uint8_t *)malloc(n + 1);
    CHECK(version != NULL);
    memset(version, 0xa5, n + 1);
    CHECK(sigma_v1_version(version, n - 1, &needed) == SIGMA_BUFFER && needed == n);
    for (i = 0; i <= n; ++i) CHECK(version[i] == 0xa5);
    CHECK(sigma_v1_version(version, n, &needed) == SIGMA_OK && needed == n && version[n] == 0xa5);
    CHECK(sigma_v1_version(NULL, 1, &needed) == SIGMA_ARGUMENT && needed == 0);
    CHECK(sigma_v1_context_new(0, NULL, 0, NULL, 0, NULL, 0, &context) == SIGMA_ARGUMENT && context == NULL);
    CHECK(sigma_v1_context_new(SIGMA_WIDE, NULL, 1, NULL, 0, NULL, 0, &context) == SIGMA_ARGUMENT && context == NULL);
    CHECK(sigma_v1_context_new(SIGMA_WIDE, NULL, SIZE_MAX, NULL, 0, NULL, 0, &context) == SIGMA_RANGE && context == NULL);
    CHECK(sigma_v1_source_bytes(NULL, 1, &source) == SIGMA_ARGUMENT && source == NULL);
    CHECK(sigma_v1_source_bytes(NULL, SIZE_MAX, &source) == SIGMA_RANGE && source == NULL);
    CHECK(sigma_v1_source_reader(NULL, NULL, &source) == SIGMA_ARGUMENT && source == NULL);
    CHECK(sigma_v1_inspect(SIGMA_DIGEST, NULL, 0, &result) == SIGMA_DECODE && result == NULL);
    CHECK(sigma_v1_hash_bytes(NULL, NULL, 0, NULL, NULL, &result) == SIGMA_ARGUMENT && result == NULL);
    CHECK(sigma_v1_verify_prepared(NULL, NULL, 0, &matched) == SIGMA_ARGUMENT && matched == 0);
    CHECK(sigma_v1_options_new(&options) == SIGMA_OK);
    CHECK(sigma_v1_options_backend(options, SIGMA_DEFAULT, 1) == SIGMA_ARGUMENT);
    CHECK(sigma_v1_options_backend(options, SIGMA_THREADS, 65) == SIGMA_ARGUMENT);
    CHECK(sigma_v1_options_observe(options, 16, 0) == SIGMA_ARGUMENT);
    CHECK(sigma_v1_options_observe(options, SIGMA_CAPTURE, 0) == SIGMA_ARGUMENT);
    CHECK(sigma_v1_options_observe(options, 0, 1) == SIGMA_ARGUMENT);
    CHECK(sigma_v1_options_custom(options, NULL, NULL) == SIGMA_ARGUMENT);
    success = 1;
cleanup:
    free(version);
    sigma_v1_options_free(options);
    sigma_v1_context_free(context);
    sigma_v1_result_free(result);
    sigma_v1_source_free(source);
    sigma_v1_options_free(NULL); sigma_v1_context_free(NULL); sigma_v1_result_free(NULL);
    sigma_v1_source_free(NULL); sigma_v1_hasher_free(NULL); sigma_v1_cancel_free(NULL);
    return success;
}

static int ownership_round_trip(uint16_t suite) {
    uint8_t salt[] = {7, 0, 0xff};
    uint8_t message[] = {0, 7, 0, 0xff};
    const uint8_t original[] = {0, 7, 0, 0xff};
    sigma_context *context = NULL, *parsed_context = NULL;
    sigma_options *options = NULL;
    sigma_source *source = NULL;
    sigma_result *direct = NULL, *parsed = NULL, *evaluated = NULL, *explicit_result = NULL;
    uint8_t *context_wire = NULL, *wire = NULL, *audit = NULL, *copy = NULL;
    size_t context_n = 0, n = 0, audit_n = 0, needed = 99, count = 0, captures = 0, i = 0;
    uint64_t target = 0, states = 0, message_n = 0, calls = 0, in_bytes = 0, out_bytes = 0;
    uint16_t got_suite = 0, algorithm = 0, domain = 0;
    uint32_t flags = 0;
    uint8_t matched = 99;
    int success = 0;
    CHECK(sigma_v1_context_new(suite, salt, sizeof salt, NULL, 0, NULL, 0, &context) == SIGMA_OK);
    CHECK(sigma_v1_context_copy(context, NULL, 0, &context_n) == SIGMA_OK && context_n > 0 && context_n < MAX_COPY);
    context_wire = (uint8_t *)malloc(context_n);
    CHECK(context_wire != NULL);
    CHECK(sigma_v1_context_copy(context, context_wire, context_n, &needed) == SIGMA_OK && needed == context_n);
    salt[0] ^= 0xff; /* Later hashing must still match the copied context wire. */
    CHECK(sigma_v1_context_parse(context_wire, context_n, &parsed_context) == SIGMA_OK);
    CHECK(sigma_v1_options_new(&options) == SIGMA_OK);
    CHECK(sigma_v1_options_observe(options, SIGMA_TRACE | SIGMA_COUNTS | SIGMA_CAPTURE | SIGMA_AUDIT,
                                 UINT64_C(16) * 1024 * 1024) == SIGMA_OK);
    CHECK(sigma_v1_hash_bytes(context, original, sizeof original, options, NULL, &direct) == SIGMA_OK);
    CHECK(field_bytes(direct, SIGMA_WIRE, &wire, &n));
    CHECK(sigma_v1_validate_trace(direct) == SIGMA_OK);
    CHECK(sigma_v1_result_info(direct, &got_suite, &target, &states, &message_n, &flags) == SIGMA_OK);
    CHECK(got_suite == suite && states > 0 && target > 0 && message_n == sizeof original && flags == 15);
    CHECK(sigma_v1_counts_len(direct, &count) == SIGMA_OK && count > 0);
    CHECK(sigma_v1_counts_get(direct, 0, &algorithm, &domain, &calls, &in_bytes, &out_bytes) == SIGMA_OK);
    CHECK(algorithm != 0 && domain != 0 && calls > 0 && out_bytes > 0);
    CHECK(sigma_v1_capture_len(direct, &captures) == SIGMA_OK && captures > 0);
    CHECK(sigma_v1_capture_algorithm(direct, 0, &algorithm) == SIGMA_OK && algorithm != 0);
    CHECK(sigma_v1_capture_algorithm(direct, captures, &algorithm) == SIGMA_RANGE && algorithm == 0);
    copy = (uint8_t *)malloc(n + 4);
    CHECK(copy != NULL);
    memset(copy, 0xa5, n + 4);
    CHECK(sigma_v1_result_copy(direct, SIGMA_WIRE, 0, 0, copy, n - 1, &needed) == SIGMA_BUFFER && needed == n);
    for (i = 0; i < n + 4; ++i) CHECK(copy[i] == 0xa5);
    CHECK(sigma_v1_result_copy(direct, SIGMA_WIRE, 0, 0, copy, n, &needed) == SIGMA_OK && needed == n);
    CHECK(memcmp(copy, wire, n) == 0);
    for (i = n; i < n + 4; ++i) CHECK(copy[i] == 0xa5);
    CHECK(sigma_v1_result_copy(direct, 999, 0, 0, NULL, 0, &needed) == SIGMA_ARGUMENT && needed == 0);
    CHECK(sigma_v1_result_copy(direct, SIGMA_WIRE, 1, 0, NULL, 0, &needed) == SIGMA_RANGE && needed == 0);
    CHECK(sigma_v1_result_copy(direct, SIGMA_WIRE, 0, 0, NULL, 1, &needed) == SIGMA_ARGUMENT && needed == 0);
    CHECK(sigma_v1_inspect(SIGMA_DIGEST, wire, n, &parsed) == SIGMA_OK);
    CHECK(sigma_v1_verify_prepared(parsed, wire, n, &matched) == SIGMA_STATE && matched == 0);
    CHECK(sigma_v1_validate_trace(parsed) == SIGMA_STATE);
    CHECK(field_bytes(direct, SIGMA_AUDIT_WIRE, &audit, &audit_n));
    CHECK(sigma_v1_inspect(SIGMA_EXPLICIT, audit, audit_n, &explicit_result) == SIGMA_OK);
    CHECK(wire_equals(explicit_result, wire, n));
    CHECK(sigma_v1_source_bytes(message, sizeof message, &source) == SIGMA_OK);
    memset(message, 0x81, sizeof message);
    CHECK(sigma_v1_verify(parsed_context, source, SIGMA_DIGEST, wire, n, NULL, &matched) == SIGMA_OK && matched == 1);
    CHECK(sigma_v1_evaluate(parsed_context, source, NULL, NULL, &evaluated) == SIGMA_OK && wire_equals(evaluated, wire, n));
    DROP(sigma_v1_source_free, source);
    CHECK(sigma_v1_source_bytes(message, sizeof message, &source) == SIGMA_OK);
    CHECK(sigma_v1_verify(context, source, SIGMA_DIGEST, wire, n, NULL, &matched) == SIGMA_OK && matched == 0);
    DROP(sigma_v1_source_free, source);
    DROP(sigma_v1_options_free, options);
    DROP(sigma_v1_context_free, context);
    DROP(sigma_v1_context_free, parsed_context);
    CHECK(wire_equals(evaluated, wire, n) && wire_equals(direct, wire, n));
    CHECK(sigma_v1_verify_prepared(direct, wire, n, &matched) == SIGMA_OK && matched == 1);
    CHECK(sigma_v1_validate_trace(direct) == SIGMA_OK);
    success = 1;
cleanup:
    free(context_wire); free(wire); free(audit); free(copy);
    sigma_v1_source_free(source); sigma_v1_options_free(options);
    sigma_v1_context_free(context); sigma_v1_context_free(parsed_context);
    sigma_v1_result_free(direct); sigma_v1_result_free(parsed); sigma_v1_result_free(evaluated);
    sigma_v1_result_free(explicit_result);
    return success;
}

struct reader_state {
    const uint8_t *bytes;
    size_t n, offset, reads, resets;
    int mode;
};

static sigma_status SIGMA_CALL read_bytes(void *user, uint8_t *dst, size_t cap, size_t *written) {
    struct reader_state *state = (struct reader_state *)user;
    size_t n = 0;
    if (written == NULL || dst == NULL || cap == 0 || *written != 0) return SIGMA_ARGUMENT;
    state->reads += 1;
    if (state->mode == 1 && state->offset >= 2) return SIGMA_IO;
    if (state->mode == 2) { *written = cap + 1; return SIGMA_OK; }
    n = state->n - state->offset;
    if (n > cap) n = cap;
    if (n > 2) n = 2;
    if (n > 0) memcpy(dst, state->bytes + state->offset, n);
    state->offset += n;
    *written = n;
    return SIGMA_OK;
}

static sigma_status SIGMA_CALL reset_bytes(void *user) {
    struct reader_state *state = (struct reader_state *)user;
    state->resets += 1;
    state->offset = 0;
    return state->mode == 3 ? SIGMA_IO : SIGMA_OK;
}

static int reader_and_replay(uint16_t suite) {
    const uint8_t message[] = {0, 7, 0, 0xff};
    const uint8_t different[] = {1};
    struct reader_state state = {message, sizeof message, 0, 0, 0, 0};
    sigma_context *context = NULL, *other = NULL;
    sigma_cancel *cancel = NULL;
    sigma_source *source = NULL;
    sigma_result *direct = NULL, *result = NULL;
    uint8_t *wire = NULL;
    uint8_t matched = 99;
    size_t n = 0, reads = 0, resets = 0;
    int mode = 0, success = 0;
    CHECK(sigma_v1_context_new(suite, NULL, 0, NULL, 0, NULL, 0, &context) == SIGMA_OK);
    CHECK(sigma_v1_context_new(suite, different, sizeof different, NULL, 0, NULL, 0, &other) == SIGMA_OK);
    CHECK(sigma_v1_hash_bytes(context, message, sizeof message, NULL, NULL, &direct) == SIGMA_OK);
    CHECK(field_bytes(direct, SIGMA_WIRE, &wire, &n));
    CHECK(sigma_v1_source_reader(read_bytes, &state, &source) == SIGMA_OK);
    CHECK(sigma_v1_verify(other, source, SIGMA_DIGEST, wire, n, NULL, &matched) == SIGMA_OK && matched == 0 && state.reads == 0);
    CHECK(sigma_v1_cancel_new(&cancel) == SIGMA_OK);
    sigma_v1_cancel_request(cancel);
    CHECK(sigma_v1_evaluate(context, source, NULL, cancel, &result) == SIGMA_CANCELLED && result == NULL && state.reads == 0);
    CHECK(sigma_v1_evaluate(context, source, NULL, NULL, &result) == SIGMA_OK && wire_equals(result, wire, n));
    DROP(sigma_v1_result_free, result);
    CHECK(sigma_v1_evaluate(context, source, NULL, NULL, &result) == SIGMA_STATE && result == NULL);
    reads = state.reads;
    DROP(sigma_v1_source_free, source);
    CHECK(state.reads == reads && state.resets == 0);
    for (mode = 0; mode <= 3; ++mode) {
        state.offset = 0; state.reads = 0; state.resets = 0; state.mode = mode;
        CHECK(sigma_v1_source_replay(sizeof message, read_bytes, reset_bytes, &state, &source) == SIGMA_OK);
        if (mode == 0) {
            CHECK(sigma_v1_evaluate(context, source, NULL, NULL, &result) == SIGMA_OK && wire_equals(result, wire, n));
            CHECK(state.resets == 3);
            DROP(sigma_v1_result_free, result);
            CHECK(sigma_v1_evaluate(context, source, NULL, NULL, &result) == SIGMA_OK && state.resets == 6);
            DROP(sigma_v1_result_free, result);
        } else {
            CHECK(sigma_v1_evaluate(context, source, NULL, NULL, &result) == SIGMA_CALLBACK && result == NULL);
        }
        reads = state.reads; resets = state.resets;
        DROP(sigma_v1_source_free, source);
        CHECK(state.reads == reads && state.resets == resets);
    }
    state.mode = 0;
    CHECK(sigma_v1_source_replay(sizeof message - 1, read_bytes, reset_bytes, &state, &source) == SIGMA_OK);
    CHECK(sigma_v1_evaluate(context, source, NULL, NULL, &result) == SIGMA_CHANGED && result == NULL);
    success = 1;
cleanup:
    free(wire); sigma_v1_result_free(result); sigma_v1_result_free(direct);
    sigma_v1_source_free(source); sigma_v1_cancel_free(cancel);
    sigma_v1_context_free(context); sigma_v1_context_free(other);
    return success;
}

static int incremental_ownership(uint16_t suite) {
    const uint8_t message[] = {0, 7, 0, 0xff};
    sigma_context *context = NULL;
    sigma_options *options = NULL;
    sigma_hasher *hasher = NULL;
    sigma_cancel *cancel = NULL;
    sigma_result *direct = NULL, *prefix = NULL, *final = NULL, *extra = NULL;
    uint8_t *wire = NULL;
    size_t n = 0;
    uint64_t offset = 99;
    uint8_t rolled = 99, provisional = 99;
    int success = 0;
    CHECK(sigma_v1_context_new(suite, NULL, 0, NULL, 0, NULL, 0, &context) == SIGMA_OK);
    CHECK(sigma_v1_hash_bytes(context, message, sizeof message, NULL, NULL, &direct) == SIGMA_OK);
    CHECK(field_bytes(direct, SIGMA_WIRE, &wire, &n));
    CHECK(sigma_v1_options_new(&options) == SIGMA_OK);
    CHECK(sigma_v1_options_limits(options, 2, 128, 2) == SIGMA_OK);
    CHECK(sigma_v1_options_observe(options, SIGMA_TRACE, 0) == SIGMA_OK);
    CHECK(sigma_v1_hasher_new(context, options, &hasher) == SIGMA_OK);
    DROP(sigma_v1_options_free, options); DROP(sigma_v1_context_free, context);
    CHECK(sigma_v1_hasher_update(hasher, message, 3) == SIGMA_OK);
    CHECK(sigma_v1_hasher_info(hasher, &offset, &rolled) == SIGMA_OK && offset == 3 && rolled == 1);
    CHECK(sigma_v1_hasher_checkpoint(hasher, NULL, NULL, &provisional, &extra) == SIGMA_ARGUMENT && provisional == 0 && extra == NULL);
    CHECK(sigma_v1_cancel_new(&cancel) == SIGMA_OK);
    sigma_v1_cancel_request(cancel);
    CHECK(sigma_v1_hasher_checkpoint(hasher, cancel, &offset, &provisional, &extra) == SIGMA_CANCELLED);
    CHECK(offset == 0 && provisional == 0 && extra == NULL);
    CHECK(sigma_v1_hasher_checkpoint(hasher, NULL, &offset, &provisional, &prefix) == SIGMA_OK && offset == 3 && provisional == 1);
    CHECK(sigma_v1_hasher_update(hasher, message + 3, 1) == SIGMA_OK);
    CHECK(sigma_v1_hasher_finalize(hasher, NULL, &final) == SIGMA_OK);
    CHECK(sigma_v1_hasher_update(hasher, NULL, 0) == SIGMA_STATE);
    CHECK(sigma_v1_hasher_finalize(hasher, NULL, &extra) == SIGMA_STATE && extra == NULL);
    CHECK(sigma_v1_hasher_info(hasher, &offset, &rolled) == SIGMA_STATE && offset == 0 && rolled == 0);
    DROP(sigma_v1_hasher_free, hasher);
    CHECK(wire_equals(final, wire, n));
    CHECK(sigma_v1_validate_trace(prefix) == SIGMA_OK && sigma_v1_validate_trace(final) == SIGMA_OK);
    success = 1;
cleanup:
    free(wire); sigma_v1_context_free(context); sigma_v1_options_free(options);
    sigma_v1_hasher_free(hasher); sigma_v1_cancel_free(cancel);
    sigma_v1_result_free(direct); sigma_v1_result_free(prefix); sigma_v1_result_free(final); sigma_v1_result_free(extra);
    return success;
}

struct backend_state { size_t calls; int mode; int contract_ok; };

static sigma_status SIGMA_CALL invalid_backend(void *user, sigma_tasks *tasks) {
    struct backend_state *state = (struct backend_state *)user;
    uint8_t wrong[64] = {0};
    uint8_t sentinel[2] = {0xa5, 0xa5};
    uint16_t position = 99, algorithm = 99, domain = 99;
    size_t n = 0, needed = 99;
    sigma_status value = SIGMA_OK;
    state->calls += 1;
    if (sigma_v1_tasks_len(tasks, &n) != SIGMA_OK || n != 4) return SIGMA_CALLBACK;
    if (sigma_v1_task_get(tasks, 0, &position, &algorithm, &domain, NULL, 0, &needed) != SIGMA_OK ||
        position != 0 || algorithm == 0 || domain == 0 || needed < 2) return SIGMA_CALLBACK;
    if (sigma_v1_task_get(tasks, 0, &position, &algorithm, &domain, sentinel, 1, &needed) != SIGMA_BUFFER ||
        sentinel[0] != 0xa5 || sentinel[1] != 0xa5) return SIGMA_CALLBACK;
    if (sigma_v1_task_get(tasks, 0, &position, &algorithm, &domain, NULL, 1, &needed) != SIGMA_ARGUMENT ||
        position != 0 || algorithm != 0 || domain != 0 || needed != 0) return SIGMA_CALLBACK;
    state->contract_ok = 1;
    if (state->mode == 0) return SIGMA_IO;
    if (state->mode == 1) return SIGMA_OK; /* Omitted responses are a backend error. */
    value = sigma_v1_task_submit(tasks, 0, wrong, 63);
    if (value != SIGMA_BACKEND) return SIGMA_CALLBACK;
    return SIGMA_OK; /* The ignored invalid submission still poisons the batch. */
}

static int custom_backend_lifetime(void) {
    sigma_context *context = NULL;
    sigma_options *options = NULL;
    sigma_hasher *hasher = NULL;
    sigma_result *result = NULL;
    struct backend_state state = {0, 0, 0};
    int mode = 0, success = 0;
    CHECK(sigma_v1_context_new(SIGMA_DEEP, NULL, 0, NULL, 0, NULL, 0, &context) == SIGMA_OK);
    for (mode = 0; mode < 3; ++mode) {
        state.mode = mode; state.calls = 0; state.contract_ok = 0;
        CHECK(sigma_v1_options_new(&options) == SIGMA_OK);
        CHECK(sigma_v1_options_custom(options, invalid_backend, &state) == SIGMA_OK);
        CHECK(sigma_v1_hasher_new(context, options, &hasher) == SIGMA_OK);
        DROP(sigma_v1_options_free, options);
        CHECK(sigma_v1_hasher_update(hasher, NULL, 0) == SIGMA_OK);
        if (mode == 0) CHECK(sigma_v1_hasher_finalize(hasher, NULL, &result) == SIGMA_CALLBACK && result == NULL);
        else CHECK(sigma_v1_hasher_finalize(hasher, NULL, &result) == SIGMA_BACKEND && result == NULL);
        CHECK(state.calls == 1 && state.contract_ok == 1);
        DROP(sigma_v1_hasher_free, hasher);
        CHECK(state.calls == 1); /* Free never calls the borrowed backend. */
    }
    success = 1;
cleanup:
    sigma_v1_result_free(result); sigma_v1_hasher_free(hasher);
    sigma_v1_options_free(options); sigma_v1_context_free(context);
    return success;
}

static int lazy_native_file(void) {
#if defined(_WIN32)
    const uint8_t filename[] = "sigma-abi-client-input.bin";
    uint8_t path[2 * sizeof filename];
    const uint32_t encoding = SIGMA_PATH_WIN16LE;
    size_t path_n = 2 * (sizeof filename - 1), i = 0;
#else
    const uint8_t filename[] = "sigma-abi-client-input-\xff.bin";
    uint8_t path[sizeof filename];
    const uint32_t encoding = SIGMA_PATH_UNIX;
    size_t path_n = sizeof filename - 1;
#endif
    const uint8_t message[] = {0, 7, 0, 0xff};
    sigma_context *context = NULL;
    sigma_source *source = NULL;
    sigma_cancel *cancel = NULL;
    sigma_result *expected = NULL, *actual = NULL;
    uint8_t *wire = NULL;
    size_t n = 0;
    FILE *output = NULL;
    int created = 0, close_status = 0, success = 0;
#if defined(_WIN32)
    memset(path, 0, sizeof path);
    for (i = 0; i < sizeof filename - 1; ++i) path[2 * i] = filename[i];
#else
    memcpy(path, filename, sizeof filename);
#endif
    CHECK(sigma_v1_context_new(SIGMA_WIDE, NULL, 0, NULL, 0, NULL, 0, &context) == SIGMA_OK);
    CHECK(sigma_v1_source_file(encoding, path, path_n, SIGMA_SNAPSHOT, &source) == SIGMA_OK);
    path[0] = 'x'; /* The source owns its original native path. */
    CHECK(sigma_v1_cancel_new(&cancel) == SIGMA_OK);
    sigma_v1_cancel_request(cancel);
    CHECK(sigma_v1_evaluate(context, source, NULL, cancel, &actual) == SIGMA_CANCELLED && actual == NULL);
    CHECK(sigma_v1_evaluate(context, source, NULL, NULL, &actual) == SIGMA_IO && actual == NULL);
    output = fopen((const char *)filename, "wbx");
    CHECK(output != NULL); created = 1;
    CHECK(fwrite(message, 1, sizeof message, output) == sizeof message);
    close_status = fclose(output); output = NULL;
    CHECK(close_status == 0);
    CHECK(sigma_v1_hash_bytes(context, message, sizeof message, NULL, NULL, &expected) == SIGMA_OK);
    CHECK(field_bytes(expected, SIGMA_WIRE, &wire, &n));
    CHECK(sigma_v1_evaluate(context, source, NULL, NULL, &actual) == SIGMA_OK && wire_equals(actual, wire, n));
    success = 1;
cleanup:
    if (output != NULL) fclose(output);
    sigma_v1_result_free(actual); sigma_v1_result_free(expected);
    sigma_v1_source_free(source); sigma_v1_context_free(context); sigma_v1_cancel_free(cancel);
    if (created) remove((const char *)filename);
    free(wire);
    return success;
}

static int read_frozen(const char *directory, uint16_t suite, const char *name, uint8_t **bytes, size_t *n) {
    char path[4096];
    FILE *input = NULL;
    size_t count = 0;
    int length = snprintf(path, sizeof path, "%s/%04x/%s.bin", directory, (unsigned)suite, name);
    *bytes = NULL; *n = 0;
    if (length < 0 || (size_t)length >= sizeof path) return 0;
    input = fopen(path, "rb");
    if (input == NULL) return 0;
    *bytes = (uint8_t *)malloc(MAX_COPY + 1);
    if (*bytes == NULL) { fclose(input); return 0; }
    count = fread(*bytes, 1, MAX_COPY + 1, input);
    if (ferror(input) || count > MAX_COPY) { fclose(input); free(*bytes); *bytes = NULL; return 0; }
    fclose(input); *n = count;
    return 1;
}

static int independent_wire(const char *directory, uint16_t suite) {
    sigma_context *context = NULL;
    sigma_result *result = NULL;
    sigma_source *source = NULL;
    uint8_t *context_wire = NULL, *message = NULL, *wire = NULL;
    size_t context_n = 0, message_n = 0, wire_n = 0;
    uint8_t matched = 99;
    int success = 0;
    CHECK(read_frozen(directory, suite, "context", &context_wire, &context_n));
    CHECK(read_frozen(directory, suite, "message", &message, &message_n));
    CHECK(read_frozen(directory, suite, "digest", &wire, &wire_n));
    CHECK(sigma_v1_context_parse(context_wire, context_n, &context) == SIGMA_OK);
    CHECK(sigma_v1_hash_bytes(context, message, message_n, NULL, NULL, &result) == SIGMA_OK);
    CHECK(wire_equals(result, wire, wire_n));
    CHECK(sigma_v1_source_bytes(message, message_n, &source) == SIGMA_OK);
    CHECK(sigma_v1_verify(context, source, SIGMA_DIGEST, wire, wire_n, NULL, &matched) == SIGMA_OK && matched == 1);
    success = 1;
cleanup:
    free(context_wire); free(message); free(wire);
    sigma_v1_context_free(context); sigma_v1_result_free(result); sigma_v1_source_free(source);
    return success;
}

int main(int argc, char **argv) {
    const uint16_t suites[] = {SIGMA_WIDE, SIGMA_DEEP, SIGMA_DEEP_VECTOR};
    size_t index = 0;
    if (argc > 2) { fprintf(stderr, "usage: %s [frozen-kat-directory]\n", argv[0]); return 2; }
    if (!discovery_and_errors() || !custom_backend_lifetime() || !lazy_native_file()) return 1;
    for (index = 0; index < sizeof suites / sizeof suites[0]; ++index) {
        if (!ownership_round_trip(suites[index]) || !reader_and_replay(suites[index]) ||
            !incremental_ownership(suites[index])) return 1;
        if (argc == 2 && !independent_wire(argv[1], suites[index])) return 1;
    }
    puts(argc == 2 ? "Sigma ABI ownership/errors + 3 frozen KAT: PASS" : "Sigma ABI ownership/errors: PASS (external KAT not requested)");
    return 0;
}
