/* Contract example only. Compile with -fsyntax-only until a real library exists.
   After linking, exit 0 means the round trip, buffer handling and state checks passed. */
#include "sigma.h"
#include <stdlib.h>
#include <string.h>

#define REQUIRE(x) do { if (!(x)) goto cleanup; } while (0)
static int example(uint16_t suite) {
    const uint8_t input[] = {0, 7, 0, 0xff};
    const uint8_t other[] = {0, 7, 0, 0xfe};
    sigma_context *ctx = NULL;
    sigma_result *direct = NULL, *parsed = NULL, *prefix = NULL, *full = NULL, *invalid = NULL;
    sigma_source *good = NULL, *bad = NULL;
    sigma_hasher *h = NULL;
    uint8_t *wire = NULL, *from_stream = NULL;
    uint8_t match = 0, provisional = 0;
    uint64_t offset = 0;
    size_t n = 0, needed = 0, i = 0;
    int success = 0;
    REQUIRE((sigma_v1_abi() >> 16) == 1);
    REQUIRE(sigma_v1_context_new(suite, NULL, 0, NULL, 0, NULL, 0, &ctx) == SIGMA_OK);
    REQUIRE(sigma_v1_hash_bytes(ctx, input, sizeof input, NULL, NULL, &direct) == SIGMA_OK);
    REQUIRE(sigma_v1_result_copy(direct, SIGMA_WIRE, 0, 0, NULL, 0, &n) == SIGMA_OK && n > 1);
    wire = (uint8_t *)malloc(n);
    from_stream = (uint8_t *)malloc(n);
    REQUIRE(wire != NULL && from_stream != NULL);
    memset(wire, 0xa5, n);
    REQUIRE(sigma_v1_result_copy(direct, SIGMA_WIRE, 0, 0, wire, n-1, &needed) == SIGMA_BUFFER);
    REQUIRE(needed == n);
    for (i = 0; i < n; ++i) REQUIRE(wire[i] == 0xa5);
    REQUIRE(sigma_v1_result_copy(direct, SIGMA_WIRE, 0, 0, wire, n, &needed) == SIGMA_OK && needed == n);
    REQUIRE(sigma_v1_inspect(SIGMA_DIGEST, wire, n, &parsed) == SIGMA_OK);
    REQUIRE(sigma_v1_verify_prepared(parsed, wire, n, &match) == SIGMA_STATE);
    REQUIRE(sigma_v1_source_bytes(input, sizeof input, &good) == SIGMA_OK);
    REQUIRE(sigma_v1_source_bytes(other, sizeof other, &bad) == SIGMA_OK);
    REQUIRE(sigma_v1_verify(ctx, good, SIGMA_DIGEST, wire, n, NULL, &match) == SIGMA_OK && match == 1);
    REQUIRE(sigma_v1_verify(ctx, bad, SIGMA_DIGEST, wire, n, NULL, &match) == SIGMA_OK && match == 0);
    REQUIRE(sigma_v1_hasher_new(ctx, NULL, &h) == SIGMA_OK);
    REQUIRE(sigma_v1_hasher_update(h, input, 2) == SIGMA_OK);
    REQUIRE(sigma_v1_hasher_checkpoint(h, NULL, &offset, &provisional, &prefix) == SIGMA_OK);
    REQUIRE(offset == 2 && provisional == 1);
    REQUIRE(sigma_v1_hasher_update(h, input + 2, 2) == SIGMA_OK);
    REQUIRE(sigma_v1_hasher_finalize(h, NULL, &full) == SIGMA_OK);
    REQUIRE(sigma_v1_hasher_finalize(h, NULL, &invalid) == SIGMA_STATE && invalid == NULL);
    sigma_v1_hasher_free(h);
    h = NULL;
    REQUIRE(sigma_v1_result_copy(full, SIGMA_WIRE, 0, 0, from_stream, n, &needed) == SIGMA_OK);
    REQUIRE(needed == n && memcmp(wire, from_stream, n) == 0);
    success = 1;
cleanup:
    free(from_stream);
    free(wire);
    sigma_v1_hasher_free(h);
    sigma_v1_source_free(bad);
    sigma_v1_source_free(good);
    sigma_v1_result_free(invalid);
    sigma_v1_result_free(full);
    sigma_v1_result_free(prefix);
    sigma_v1_result_free(parsed);
    sigma_v1_result_free(direct);
    sigma_v1_context_free(ctx);
    return success;
}

int main(void) {
    return example(SIGMA_WIDE) && example(SIGMA_DEEP) && example(SIGMA_DEEP_VECTOR) ? 0 : 1;
}
