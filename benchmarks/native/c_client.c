/* Prepared cost client C: public ABI only, no expectation or algorithm code. */
#define _POSIX_C_SOURCE 200809L
#include <sigma.h>
#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/types.h>
#include <time.h>

typedef struct {
    const char *operation, *message_path, *backend;
    sigma_context *context;
    sigma_options *options;
    unsigned char *message, *evidence;
    size_t message_n, evidence_n, lot, chunk;
    int observing;
} config;

typedef struct {
    uint16_t algorithm, domain;
    uint64_t calls, input_bytes, output_bytes;
} primitive_count;
typedef struct {
    unsigned char *wire;
    size_t wire_n;
    int verdict;
    primitive_count *counts;
    size_t counts_n;
} outcome;

static void release_outcome(outcome *value) {
    free(value->wire); free(value->counts); *value = (outcome){0};
}

static _Noreturn void fail(const char *where, int code) {
    fprintf(stderr, "native-cost C: %s (%d)\n", where, code);
    exit(2);
}
static void check(const char *where, sigma_status status) {
    if (status != SIGMA_OK) fail(where, status);
}
static unsigned char *read_file(const char *path, size_t *length) {
    FILE *input = fopen(path, "rb");
    off_t size;
    unsigned char *bytes;
    if (!input) fail("open input", errno);
    if (fseeko(input, 0, SEEK_END) || (size = ftello(input)) < 0 || fseeko(input, 0, SEEK_SET)) {
        const int error = errno; fclose(input); fail("input size", error);
    }
    if ((uintmax_t)size > SIZE_MAX) { fclose(input); fail("input address range", SIGMA_RANGE); }
    *length = (size_t)size;
    bytes = malloc(*length ? *length : 1);
    if (!bytes) { fclose(input); fail("input allocation", SIGMA_INTERNAL); }
    if (fread(bytes, 1, *length, input) != *length) {
        const int error = errno; fclose(input); free(bytes); fail("read input", error);
    }
    if (fclose(input)) { free(bytes); fail("close input", errno); }
    return bytes;
}
static size_t number(const char *value) {
    unsigned long long parsed;
    char *end;
    if (!*value || strspn(value, "0123456789") != strlen(value)) fail("decimal argument", SIGMA_ARGUMENT);
    errno = 0; parsed = strtoull(value, &end, 10);
    if (errno || *end || parsed > SIZE_MAX) fail("argument range", SIGMA_RANGE);
    return (size_t)parsed;
}
static sigma_status SIGMA_CALL read_callback(void *user, uint8_t *dst, size_t cap, size_t *written) {
    FILE *input = user;
    *written = fread(dst, 1, cap, input);
    return ferror(input) ? SIGMA_IO : SIGMA_OK;
}
static sigma_status copy_wire(const sigma_result *result, outcome *output) {
    size_t needed = 0, capacity;
    sigma_status status = sigma_v1_result_copy(result, SIGMA_WIRE, 0, 0, NULL, 0, &needed);
    if (status != SIGMA_OK) return status;
    output->wire = malloc(needed ? needed : 1);
    if (!output->wire) return SIGMA_INTERNAL;
    capacity = needed;
    status = sigma_v1_result_copy(result, SIGMA_WIRE, 0, 0, output->wire, capacity, &needed);
    if (status != SIGMA_OK || needed != capacity) {
        free(output->wire); output->wire = NULL;
        return status == SIGMA_OK ? SIGMA_INTERNAL : status;
    }
    output->wire_n = needed;
    return SIGMA_OK;
}
static sigma_status copy_counts(const sigma_result *result, outcome *output) {
    size_t index, count;
    sigma_status status = sigma_v1_counts_len(result, &count);
    if (status != SIGMA_OK) return status;
    if (count > SIZE_MAX / sizeof(*output->counts)) return SIGMA_RANGE;
    output->counts = calloc(count ? count : 1, sizeof(*output->counts));
    if (!output->counts) return SIGMA_INTERNAL;
    output->counts_n = count;
    for (index = 0; index < count; ++index) {
        primitive_count *row = &output->counts[index];
        status = sigma_v1_counts_get(result, index, &row->algorithm, &row->domain,
            &row->calls, &row->input_bytes, &row->output_bytes);
        if (status != SIGMA_OK) return status;
    }
    return SIGMA_OK;
}

static sigma_status invoke(const config *input, outcome *output) {
    sigma_source *source = NULL;
    sigma_result *result = NULL;
    sigma_hasher *hasher = NULL;
    FILE *reader = NULL;
    uint8_t matched = 0;
    size_t offset;
    sigma_status call_status = SIGMA_OK;
    *output = (outcome){0};
#define TRY(call) do { call_status = (call); if (call_status != SIGMA_OK) goto done; } while (0)
    if (!strcmp(input->operation, "hash_bytes") || !strcmp(input->operation, "observe_hash_bytes")) {
        TRY(sigma_v1_hash_bytes(input->context, input->message, input->message_n, input->options, NULL, &result));
    } else if (!strcmp(input->operation, "hash_reader")) {
        reader = fopen(input->message_path, "rb");
        if (!reader) { call_status = SIGMA_IO; goto done; }
        TRY(sigma_v1_source_reader(read_callback, reader, &source));
        TRY(sigma_v1_evaluate(input->context, source, input->options, NULL, &result));
    } else if (!strcmp(input->operation, "hash_file_snapshot")) {
        TRY(sigma_v1_source_file(SIGMA_PATH_UNIX, (const uint8_t *)input->message_path,
            strlen(input->message_path), SIGMA_SNAPSHOT, &source));
        TRY(sigma_v1_evaluate(input->context, source, input->options, NULL, &result));
    } else if (!strcmp(input->operation, "incremental")) {
        TRY(sigma_v1_hasher_new(input->context, input->options, &hasher));
        for (offset = 0; offset < input->message_n;) {
            const size_t n = input->message_n - offset < input->chunk ? input->message_n - offset : input->chunk;
            TRY(sigma_v1_hasher_update(hasher, input->message + offset, n));
            offset += n;
        }
        TRY(sigma_v1_hasher_finalize(hasher, NULL, &result));
    } else if (!strcmp(input->operation, "structure_from_wire")) {
        /* Syntax parsing and view release occur inside every operation. */
        TRY(sigma_v1_inspect(SIGMA_DIGEST, input->evidence, input->evidence_n, &result));
        output->verdict = 1;
        goto done;
    } else if (!strcmp(input->operation, "verify_from_wire")) {
        TRY(sigma_v1_source_bytes(input->message, input->message_n, &source));
        /* The public verify call parses the supplied wire on each iteration. */
        TRY(sigma_v1_verify(input->context, source, SIGMA_DIGEST,
            input->evidence, input->evidence_n, NULL, &matched));
        output->verdict = matched != 0;
        goto done;
    } else {
        call_status = SIGMA_ARGUMENT;
        goto done;
    }
    TRY(copy_wire(result, output));
    if (input->observing) TRY(copy_counts(result, output));
    output->verdict = 1;
done:
    /* A callback's FILE and all borrowed data outlive their source owner. */
    sigma_v1_result_free(result);
    sigma_v1_source_free(source);
    sigma_v1_hasher_free(hasher);
    if (reader && fclose(reader) && call_status == SIGMA_OK) call_status = SIGMA_IO;
    if (call_status != SIGMA_OK) release_outcome(output);
#undef TRY
    return call_status;
}

static uint64_t cpu_ns(const struct rusage *usage) {
    uint64_t seconds, micros, value;
    if (usage->ru_utime.tv_sec < 0 || usage->ru_stime.tv_sec < 0
            || usage->ru_utime.tv_usec < 0 || usage->ru_stime.tv_usec < 0) fail("negative CPU counter", 0);
    if ((uint64_t)usage->ru_stime.tv_sec > UINT64_MAX - (uint64_t)usage->ru_utime.tv_sec
            || usage->ru_utime.tv_usec >= 1000000 || usage->ru_stime.tv_usec >= 1000000) fail("CPU range", 0);
    seconds = (uint64_t)usage->ru_utime.tv_sec + (uint64_t)usage->ru_stime.tv_sec;
    micros = (uint64_t)usage->ru_utime.tv_usec + (uint64_t)usage->ru_stime.tv_usec;
    if (seconds > UINT64_MAX / UINT64_C(1000000000)) fail("CPU range", 0);
    value = seconds * UINT64_C(1000000000);
    if (value > UINT64_MAX - micros * UINT64_C(1000)) fail("CPU range", 0);
    return value + micros * UINT64_C(1000);
}
static uint64_t rss_bytes(const struct rusage *usage) {
    if (usage->ru_maxrss < 0 || (uint64_t)usage->ru_maxrss > UINT64_MAX / 1024) fail("RSS range", 0);
    return (uint64_t)usage->ru_maxrss * UINT64_C(1024);
}
static struct rusage usage(int who) {
    struct rusage value;
    if (getrusage(who, &value)) fail("getrusage", errno);
    return value;
}
static uint64_t elapsed_ns(const struct timespec *start, const struct timespec *end) {
    int64_t seconds = (int64_t)end->tv_sec - (int64_t)start->tv_sec;
    int64_t nanoseconds = (int64_t)end->tv_nsec - (int64_t)start->tv_nsec;
    if (nanoseconds < 0) { --seconds; nanoseconds += INT64_C(1000000000); }
    if (seconds < 0 || (uint64_t)seconds > UINT64_MAX / UINT64_C(1000000000)) fail("monotonic clock range", 0);
    const uint64_t whole = (uint64_t)seconds * UINT64_C(1000000000);
    if (whole > UINT64_MAX - (uint64_t)nanoseconds) fail("monotonic clock range", 0);
    return whole + (uint64_t)nanoseconds;
}

int main(int argc, char **argv) {
#if !defined(__linux__)
    (void)argc; (void)argv;
    fail("this resource collector is prepared only for Linux", SIGMA_UNSUPPORTED);
#else
    config input = {0};
    unsigned char *context_wire;
    size_t context_n, iteration;
    uint32_t backend_kind = SIGMA_DEFAULT, workers = 0;
    int needs_evidence, streaming;
    outcome last = {0};
    struct rusage own_before, own_after, child_before, child_after;
    struct timespec start, end;
    uint64_t elapsed, own_cpu, child_cpu;
    if (argc != 8) fail("expected operation context.bin message.bin evidence.bin|- backend lot chunk_size", SIGMA_ARGUMENT);
    if (sigma_v1_abi() != (1u << 16)) fail("ABI mismatch", SIGMA_UNSUPPORTED);
    input.operation = argv[1]; input.message_path = argv[3]; input.backend = argv[5];
    input.lot = number(argv[6]); input.chunk = number(argv[7]);
    if (strcmp(input.operation, "hash_bytes") && strcmp(input.operation, "observe_hash_bytes") && strcmp(input.operation, "hash_reader")
            && strcmp(input.operation, "incremental") && strcmp(input.operation, "structure_from_wire")
            && strcmp(input.operation, "verify_from_wire") && strcmp(input.operation, "hash_file_snapshot")) fail("invalid operation", SIGMA_ARGUMENT);
    if (input.lot < 1 || input.lot > 8192) fail("invalid lot", SIGMA_ARGUMENT);
    if (!strcmp(input.operation, "observe_hash_bytes") && input.lot != 1) fail("observed operation requires lot1", SIGMA_ARGUMENT);
    if ((!strcmp(input.operation, "incremental") && input.chunk != 4096 && input.chunk != (1u << 20))
            || (strcmp(input.operation, "incremental") && input.chunk != 0)) fail("invalid chunk_size", SIGMA_ARGUMENT);
    streaming = !strcmp(input.operation, "hash_reader") || !strcmp(input.operation, "hash_file_snapshot");
    if ((streaming || !strcmp(input.operation, "incremental")) && input.lot != 1) fail("streaming operations require lot1", SIGMA_ARGUMENT);
    if (!strcmp(input.backend, "threads2")) { backend_kind = SIGMA_THREADS; workers = 2; }
    else if (!strcmp(input.backend, "threads4")) { backend_kind = SIGMA_THREADS; workers = 4; }
    else if (!strcmp(input.backend, "processes2")) { backend_kind = SIGMA_PROCESSES; workers = 2; }
    else if (!strcmp(input.backend, "processes4")) { backend_kind = SIGMA_PROCESSES; workers = 4; }
    else if (strcmp(input.backend, "serial")) fail("invalid backend", SIGMA_ARGUMENT);
    needs_evidence = !strcmp(input.operation, "structure_from_wire") || !strcmp(input.operation, "verify_from_wire");
    if (needs_evidence && strcmp(input.backend, "serial")) fail("wire verification requires serial backend", SIGMA_ARGUMENT);
    if (needs_evidence && !strcmp(argv[4], "-")) fail("wire verification requires evidence", SIGMA_ARGUMENT);
    context_wire = read_file(argv[2], &context_n);
    check("context", sigma_v1_context_parse(context_wire, context_n, &input.context)); free(context_wire);
    if (!streaming) input.message = read_file(input.message_path, &input.message_n);
    if (needs_evidence) input.evidence = read_file(argv[4], &input.evidence_n);
    check("options", sigma_v1_options_new(&input.options));
    check("source policy", sigma_v1_options_limits(input.options, 1u << 20, UINT64_C(1) << 30, 1u << 20));
    check("backend", sigma_v1_options_backend(input.options, backend_kind, workers));
    for (iteration = 0; iteration < 2; ++iteration) {
        outcome warm;
        check("warmup", invoke(&input, &warm)); release_outcome(&warm);
    }
    input.observing = !strcmp(input.operation, "observe_hash_bytes");
    if (input.observing) check("observe", sigma_v1_options_observe(input.options, SIGMA_COUNTS, 0));
    own_before = usage(RUSAGE_SELF); child_before = usage(RUSAGE_CHILDREN);
    if (clock_gettime(CLOCK_MONOTONIC, &start)) fail("clock_gettime", errno);
    for (iteration = 0; iteration < input.lot; ++iteration) {
        outcome next;
        const sigma_status call_status = invoke(&input, &next);
        release_outcome(&last);
        if (call_status != SIGMA_OK) fail("operation", call_status);
        last = next;
    }
    if (clock_gettime(CLOCK_MONOTONIC, &end)) fail("clock_gettime", errno);
    elapsed = elapsed_ns(&start, &end);
    own_after = usage(RUSAGE_SELF); child_after = usage(RUSAGE_CHILDREN);
    if (cpu_ns(&own_after) < cpu_ns(&own_before) || cpu_ns(&child_after) < cpu_ns(&child_before)) fail("CPU counter decreased", 0);
    own_cpu = cpu_ns(&own_after) - cpu_ns(&own_before); child_cpu = cpu_ns(&child_after) - cpu_ns(&child_before);
    printf("{\"client\":\"C\",\"operation\":\"%s\",\"backend_requested\":\"%s\",\"backend_used\":\"%s\",\"lot\":%zu,", input.operation, input.backend, input.backend, input.lot);
    printf("\"elapsed_ns\":%" PRIu64 ",\"own_cpu_ns\":%" PRIu64 ",\"child_cpu_ns\":%" PRIu64 ",", elapsed, own_cpu, child_cpu);
    printf("\"rss_bytes\":%" PRIu64 ",\"child_rss_bytes\":%" PRIu64 ",", rss_bytes(&own_after), rss_bytes(&child_after));
    printf("\"rss_method\":\"Linux getrusage ru_maxrss KiB; process-lifetime peaks, including warmups\","
        "\"aggregate_rss_bytes\":null,\"allocations\":null,\"copies\":null,\"source_bytes\":null,"
        "\"internal_bytes\":null,\"source_replays\":null,\"spool_bytes\":null,\"aggregate_temporary_bytes\":null,\"wire_hex\":");
    if (last.wire) {
        putchar('"');
        for (iteration = 0; iteration < last.wire_n; ++iteration) printf("%02x", last.wire[iteration]);
        putchar('"');
    } else printf("null");
    printf(",\"verdict\":%s,\"counts\":", last.verdict ? "true" : "false");
    if (input.observing) {
        putchar('[');
        for (iteration = 0; iteration < last.counts_n; ++iteration) {
            const primitive_count *row = &last.counts[iteration];
            if (iteration) putchar(',');
            printf("{\"algorithm\":%u,\"domain\":%u,\"calls\":%" PRIu64
                ",\"input_bytes\":%" PRIu64 ",\"output_bytes\":%" PRIu64 "}",
                (unsigned)row->algorithm, (unsigned)row->domain, row->calls, row->input_bytes, row->output_bytes);
        }
        putchar(']');
    } else printf("null");
    printf(",\"physical_counts\":null}\n");
    release_outcome(&last); free(input.message); free(input.evidence);
    sigma_v1_options_free(input.options); sigma_v1_context_free(input.context);
    if (fflush(stdout) || ferror(stdout)) fail("stdout", errno);
    return 0;
#endif
}
