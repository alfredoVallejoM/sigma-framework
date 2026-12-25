/* Functional client: inputs only; frozen expectations stay in the Python runner. */
#include "sigma.h"
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static _Noreturn void fail(const char *where, int status) {
    fprintf(stderr, "%s: %d\n", where, status);
    exit(2);
}
static void ok(const char *where, sigma_status status) {
    if (status != SIGMA_OK) fail(where, status);
}
static unsigned char *read_file(const char *path, size_t *length) {
    FILE *file = fopen(path, "rb");
    unsigned char *bytes;
    long end;
    if (!file || fseek(file, 0, SEEK_END) || (end = ftell(file)) < 0 || fseek(file, 0, SEEK_SET))
        fail("input file", errno);
    *length = (size_t)end;
    bytes = (unsigned char *)malloc(*length ? *length : 1);
    if (!bytes) fail("input allocation", 0);
    if (fread(bytes, 1, *length, file) != *length || fclose(file)) fail("input read", errno);
    return bytes;
}
static sigma_status SIGMA_CALL read_callback(void *user, uint8_t *dst, size_t cap, size_t *written) {
    FILE *file = (FILE *)user;
    *written = fread(dst, 1, cap, file);
    return ferror(file) ? SIGMA_IO : SIGMA_OK;
}
static void emit(const sigma_result *result, unsigned field, uint64_t index, unsigned branch) {
    size_t n = 0, i;
    unsigned char *bytes;
    ok("field query", sigma_v1_result_copy(result, field, index, branch, NULL, 0, &n));
    bytes = (unsigned char *)malloc(n ? n : 1);
    if (!bytes) fail("field allocation", 0);
    ok("field copy", sigma_v1_result_copy(result, field, index, branch, bytes, n, &n));
    printf("%u %llu %u ", field, (unsigned long long)index, branch);
    for (i = 0; i < n; ++i) printf("%02x", bytes[i]);
    putchar('\n');
    free(bytes);
}
static size_t numeric_suffix(const char *route, const char *prefix) {
    char *end;
    unsigned long value;
    const char *digits;
    if (strncmp(route, prefix, strlen(prefix))) return 0;
    digits = route + strlen(prefix);
    if (!*digits) fail("route argument", 0);
    errno = 0;
    value = strtoul(digits, &end, 10);
    if (errno || *end || !value || value > (1u << 24)) fail("route argument", 0);
    return (size_t)value;
}
static unsigned wire_kind(const char *argument) {
    if (!strcmp(argument, "1")) return SIGMA_DIGEST;
    if (!strcmp(argument, "2")) return SIGMA_EXPLICIT;
    fail("wire kind", 0);
}
static void inspect_wire(unsigned kind, const char *path) {
    sigma_result *result = NULL;
    size_t n, i;
    unsigned char *wire = read_file(path, &n);
    sigma_status status = sigma_v1_inspect(kind, wire, n, &result);
    free(wire);
    printf("status %d\n", status);
    if (status == SIGMA_OK) {
        ok("inspect query", sigma_v1_result_copy(result,
            kind == SIGMA_EXPLICIT ? SIGMA_AUDIT_WIRE : SIGMA_WIRE, 0, 0, NULL, 0, &n));
        wire = (unsigned char *)malloc(n ? n : 1);
        if (!wire) fail("inspect allocation", 0);
        ok("inspect copy", sigma_v1_result_copy(result,
            kind == SIGMA_EXPLICIT ? SIGMA_AUDIT_WIRE : SIGMA_WIRE, 0, 0, wire, n, &n));
        printf("wire ");
        for (i = 0; i < n; ++i) printf("%02x", wire[i]);
        putchar('\n');
        free(wire);
    }
    sigma_v1_result_free(result);
}
static void verify_wire(const char *context_path, const char *message_path,
                        unsigned kind, const char *wire_path) {
    sigma_context *context = NULL;
    sigma_source *source = NULL;
    size_t n;
    uint8_t matched = 0;
    unsigned char *wire = read_file(context_path, &n);
    sigma_status status = sigma_v1_context_parse(wire, n, &context);
    free(wire);
    if (status == SIGMA_OK) {
        wire = read_file(message_path, &n);
        status = sigma_v1_source_bytes(wire, n, &source);
        free(wire);
    }
    if (status == SIGMA_OK) {
        wire = read_file(wire_path, &n);
        status = sigma_v1_verify(context, source, kind, wire, n, NULL, &matched);
        free(wire);
    }
    printf("status %d\n", status);
    if (status == SIGMA_OK) printf("match %u\n", matched);
    sigma_v1_source_free(source);
    sigma_v1_context_free(context);
}
int main(int argc, char **argv) {
    sigma_context *context = NULL;
    sigma_options *options = NULL;
    sigma_source *source = NULL;
    sigma_result *result = NULL, *direct = NULL;
    sigma_hasher *hasher = NULL;
    FILE *reader = NULL;
    unsigned char *wire, *message = NULL;
    size_t n, message_n = 0, step = 0, offset;
    uint16_t suite = 0;
    uint64_t target = 0, count = 0, message_bytes = 0, round;
    uint32_t flags = 0;
    const char *route;
    unsigned branch;
    if (sigma_v1_abi() != (1u << 16)) fail("ABI", 0);
    if (argc == 4 && !strcmp(argv[1], "--inspect")) {
        inspect_wire(wire_kind(argv[2]), argv[3]);
        if (fflush(stdout) || ferror(stdout)) fail("output write", errno);
        return 0;
    }
    if (argc == 6 && !strcmp(argv[1], "--verify")) {
        verify_wire(argv[2], argv[3], wire_kind(argv[4]), argv[5]);
        if (fflush(stdout) || ferror(stdout)) fail("output write", errno);
        return 0;
    }
    if (argc != 4) fail("usage: producer context-file message-file route, --inspect kind wire, or --verify context message kind wire", 0);
    route = argv[3];
    wire = read_file(argv[1], &n);
    ok("context", sigma_v1_context_parse(wire, n, &context));
    free(wire);
    ok("options", sigma_v1_options_new(&options));
    if (!strcmp(route, "bytes") || !strcmp(route, "bytes-untraced")) {
        if (!strcmp(route, "bytes")) ok("trace", sigma_v1_options_observe(options, SIGMA_TRACE, 0));
        message = read_file(argv[2], &message_n);
        ok("hash_bytes", sigma_v1_hash_bytes(context, message, message_n, NULL, NULL, &direct));
        ok("bytes source", sigma_v1_source_bytes(message, message_n, &source));
        ok("evaluate bytes", sigma_v1_evaluate(context, source, options, NULL, &result));
        /* Independent calls must agree; the runner also compares both with the base. */
        printf("direct ");
        n = 0;
        ok("direct query", sigma_v1_result_copy(direct, SIGMA_WIRE, 0, 0, NULL, 0, &n));
        wire = (unsigned char *)malloc(n ? n : 1);
        if (!wire) fail("direct allocation", 0);
        ok("direct copy", sigma_v1_result_copy(direct, SIGMA_WIRE, 0, 0, wire, n, &n));
        for (offset = 0; offset < n; ++offset) printf("%02x", wire[offset]);
        putchar('\n');
        free(wire);
    } else if (!strcmp(route, "file")) {
        ok("file source", sigma_v1_source_file(SIGMA_PATH_UNIX, (const uint8_t *)argv[2], strlen(argv[2]), SIGMA_SNAPSHOT, &source));
        ok("evaluate file", sigma_v1_evaluate(context, source, options, NULL, &result));
    } else if ((step = numeric_suffix(route, "reader-")) != 0) {
        reader = fopen(argv[2], "rb");
        if (!reader) fail("reader open", errno);
        ok("reader limits", sigma_v1_options_limits(options, 1u << 20, 1u << 30, step));
        ok("reader source", sigma_v1_source_reader(read_callback, reader, &source));
        ok("evaluate reader", sigma_v1_evaluate(context, source, options, NULL, &result));
    } else if ((step = numeric_suffix(route, "incremental-")) != 0) {
        reader = fopen(argv[2], "rb");
        if (!reader) fail("incremental open", errno);
        message = (unsigned char *)malloc(step);
        if (!message) fail("incremental allocation", 0);
        ok("hasher", sigma_v1_hasher_new(context, options, &hasher));
        while ((n = fread(message, 1, step, reader)) != 0)
            ok("update", sigma_v1_hasher_update(hasher, message, n));
        if (ferror(reader)) fail("incremental read", errno);
        ok("finalize", sigma_v1_hasher_finalize(hasher, NULL, &result));
    } else {
        unsigned kind;
        if ((step = numeric_suffix(route, "thread-")) != 0) kind = SIGMA_THREADS;
        else if ((step = numeric_suffix(route, "process-")) != 0) kind = SIGMA_PROCESSES;
        else fail("unknown route", 0);
        ok("backend", sigma_v1_options_backend(options, kind, (uint32_t)step));
        message = read_file(argv[2], &message_n);
        ok("backend bytes", sigma_v1_hash_bytes(context, message, message_n, options, NULL, &result));
    }
    /* A result owns everything required after every input handle has been freed. */
    sigma_v1_result_free(direct);
    sigma_v1_source_free(source);
    sigma_v1_hasher_free(hasher);
    sigma_v1_context_free(context);
    sigma_v1_options_free(options);
    free(message);
    if (reader && fclose(reader)) fail("reader close", errno);
    ok("info", sigma_v1_result_info(result, &suite, &target, &count, &message_bytes, &flags));
    printf("info %u %llu %llu %llu %u\n", suite, (unsigned long long)target,
           (unsigned long long)count, (unsigned long long)message_bytes, flags);
    emit(result, SIGMA_WIRE, 0, 0);
    emit(result, SIGMA_CONTEXT, 0, 0);
    emit(result, SIGMA_HEADER, 0, 0);
    emit(result, SIGMA_WINDOW, 0, 0);
    emit(result, SIGMA_PARAMETERS, 0, 0);
    if (flags & SIGMA_TRACE) {
        ok("trace validation", sigma_v1_validate_trace(result));
        emit(result, SIGMA_BINDING, 0, 0);
        emit(result, SIGMA_INIT_PLAN, 0, 0);
        emit(result, SIGMA_SOURCE_ID, 0, 0);
        for (round = 0; round <= target + count - 1; ++round) {
            emit(result, SIGMA_HISTORY, round, 0);
            emit(result, SIGMA_STATE_BYTES, round, 0);
            if (round) {
                emit(result, SIGMA_PLAN, round - 1, 0);
                if (suite != SIGMA_WIDE)
                    for (branch = 0; branch < 4; ++branch) emit(result, SIGMA_BRANCH, round - 1, branch);
            }
        }
    }
    sigma_v1_result_free(result);
    if (fflush(stdout) || ferror(stdout)) fail("output write", errno);
    return 0;
}
