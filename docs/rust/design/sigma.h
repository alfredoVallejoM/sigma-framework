/* Design candidate only. No library or released ABI accompanies this file. */
#ifndef SIGMA_DESIGN_V1_H
#define SIGMA_DESIGN_V1_H
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
#if defined(_WIN32)
#define SIGMA_CALL __cdecl
#else
#define SIGMA_CALL
#endif
#ifndef SIGMA_API
#define SIGMA_API
#endif

typedef int32_t sigma_status;
typedef struct sigma_context sigma_context;
typedef struct sigma_options sigma_options;
typedef struct sigma_source sigma_source;
typedef struct sigma_result sigma_result;
typedef struct sigma_hasher sigma_hasher;
typedef struct sigma_cancel sigma_cancel;
typedef struct sigma_tasks sigma_tasks;

/* Integer constants only. All arguments have explicit widths. */
enum { SIGMA_OK=0, SIGMA_ARGUMENT=1, SIGMA_DECODE=2, SIGMA_LIMIT=3,
       SIGMA_IO=4, SIGMA_CHANGED=5, SIGMA_STATE=6, SIGMA_CANCELLED=7,
       SIGMA_BACKEND=8, SIGMA_BUFFER=9, SIGMA_UNSUPPORTED=10,
       SIGMA_CALLBACK=11, SIGMA_INTERNAL=12, SIGMA_RANGE=13 };
enum { SIGMA_WIDE=0x0321, SIGMA_DEEP=0x0323, SIGMA_DEEP_VECTOR=0x0324 };
enum { SIGMA_DEFAULT=0, SIGMA_SERIAL=1, SIGMA_THREADS=2, SIGMA_PROCESSES=3 };
enum { SIGMA_TRACE=1, SIGMA_COUNTS=2, SIGMA_CAPTURE=4, SIGMA_AUDIT=8 };
enum { SIGMA_SNAPSHOT=1, SIGMA_MMAP=2 };
enum { SIGMA_PATH_UNIX=1, SIGMA_PATH_WIN16LE=2 };
enum { SIGMA_DIGEST=1, SIGMA_EXPLICIT=2 };
enum { SIGMA_WIRE=1, SIGMA_CONTEXT=2, SIGMA_HEADER=3, SIGMA_WINDOW=4,
       SIGMA_BINDING=5, SIGMA_HISTORY=6, SIGMA_STATE_BYTES=7, SIGMA_INIT_PLAN=8,
       SIGMA_PLAN=9, SIGMA_BRANCH=10, SIGMA_AUDIT_WIRE=11, SIGMA_ORACLE_INPUT=12,
       SIGMA_PARAMETERS=13, SIGMA_SOURCE_ID=14 };
enum { SIGMA_CAP_MMAP=1, SIGMA_CAP_PROCESS=2, SIGMA_CAP_THREAD=4,
       SIGMA_CAP_CAPTURE=8, SIGMA_CAP_CUSTOM=16 };

typedef sigma_status (SIGMA_CALL *sigma_read_fn)(void *user, uint8_t *dst,
                                                size_t capacity, size_t *written);
typedef sigma_status (SIGMA_CALL *sigma_reset_fn)(void *user);
typedef sigma_status (SIGMA_CALL *sigma_run_fn)(void *user, sigma_tasks *tasks);

SIGMA_API uint32_t SIGMA_CALL sigma_v1_abi(void);
SIGMA_API uint64_t SIGMA_CALL sigma_v1_capabilities(void);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_version(uint8_t *dst, size_t cap, size_t *needed);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_context_new(uint16_t suite,
    const uint8_t *salt, size_t ns, const uint8_t *challenge, size_t nc,
    const uint8_t *app, size_t na, sigma_context **out);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_context_parse(const uint8_t *wire, size_t n, sigma_context **out);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_context_copy(const sigma_context *ctx,
    uint8_t *dst, size_t cap, size_t *needed);
SIGMA_API void SIGMA_CALL sigma_v1_context_free(sigma_context *ctx);

SIGMA_API sigma_status SIGMA_CALL sigma_v1_options_new(sigma_options **out);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_options_limits(sigma_options *o, uint64_t ram,
    uint64_t spool, size_t read_size);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_options_backend(sigma_options *o, uint32_t kind, uint32_t workers);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_options_custom(sigma_options *o, sigma_run_fn run, void *user);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_options_observe(sigma_options *o, uint32_t flags, uint64_t capture_limit);
SIGMA_API void SIGMA_CALL sigma_v1_options_free(sigma_options *o);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_cancel_new(sigma_cancel **out);
SIGMA_API void SIGMA_CALL sigma_v1_cancel_request(sigma_cancel *token);
SIGMA_API void SIGMA_CALL sigma_v1_cancel_free(sigma_cancel *token);

SIGMA_API sigma_status SIGMA_CALL sigma_v1_source_bytes(const uint8_t *data, size_t n, sigma_source **out);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_source_file(uint32_t encoding, const uint8_t *path,
    size_t n, uint32_t flags, sigma_source **out);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_source_reader(sigma_read_fn read, void *user, sigma_source **out);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_source_replay(uint64_t length, sigma_read_fn read,
    sigma_reset_fn reset, void *user, sigma_source **out);
SIGMA_API void SIGMA_CALL sigma_v1_source_free(sigma_source *src);

SIGMA_API sigma_status SIGMA_CALL sigma_v1_hash_bytes(const sigma_context *ctx, const uint8_t *msg,
    size_t n, const sigma_options *o, const sigma_cancel *token, sigma_result **out);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_evaluate(const sigma_context *ctx, sigma_source *src,
    const sigma_options *o, const sigma_cancel *token, sigma_result **out);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_inspect(uint32_t kind, const uint8_t *wire,
    size_t n, sigma_result **out);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_verify(const sigma_context *expected, sigma_source *src,
    uint32_t kind, const uint8_t *wire, size_t n, const sigma_cancel *token, uint8_t *match);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_verify_prepared(const sigma_result *evaluation,
    const uint8_t *wire, size_t n, uint8_t *match);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_validate_trace(const sigma_result *evaluation);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_result_info(const sigma_result *r, uint16_t *suite,
    uint64_t *t, uint64_t *k, uint64_t *message_bytes, uint32_t *flags);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_result_copy(const sigma_result *r, uint32_t field,
    uint64_t index, uint32_t branch, uint8_t *dst, size_t cap, size_t *needed);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_counts_len(const sigma_result *r, size_t *n);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_counts_get(const sigma_result *r, size_t index,
    uint16_t *alg, uint16_t *domain, uint64_t *calls, uint64_t *in_bytes, uint64_t *out_bytes);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_capture_len(const sigma_result *r, size_t *n);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_capture_algorithm(const sigma_result *r,
    size_t index, uint16_t *alg);
SIGMA_API void SIGMA_CALL sigma_v1_result_free(sigma_result *r);

SIGMA_API sigma_status SIGMA_CALL sigma_v1_hasher_new(const sigma_context *ctx,
    const sigma_options *o, sigma_hasher **out);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_hasher_update(sigma_hasher *h, const uint8_t *msg, size_t n);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_hasher_info(const sigma_hasher *h,
    uint64_t *offset, uint8_t *rolled);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_hasher_checkpoint(sigma_hasher *h,
    const sigma_cancel *token, uint64_t *offset, uint8_t *provisional, sigma_result **out);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_hasher_finalize(sigma_hasher *h,
    const sigma_cancel *token, sigma_result **out);
SIGMA_API void SIGMA_CALL sigma_v1_hasher_free(sigma_hasher *h);

SIGMA_API sigma_status SIGMA_CALL sigma_v1_tasks_len(const sigma_tasks *tasks, size_t *n);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_task_get(const sigma_tasks *tasks, size_t index,
    uint16_t *position, uint16_t *alg, uint16_t *domain,
    uint8_t *dst, size_t cap, size_t *needed);
SIGMA_API sigma_status SIGMA_CALL sigma_v1_task_submit(sigma_tasks *tasks, uint16_t position,
    const uint8_t *result, size_t n);

#ifdef __cplusplus
}
#endif
#endif
