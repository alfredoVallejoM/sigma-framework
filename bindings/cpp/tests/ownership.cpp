#include <sigma.hpp>
#include <fstream>
#include <iterator>
#include <type_traits>

static_assert(!std::is_copy_constructible<sigma::Context>::value, "context owner cannot copy");
static_assert(std::is_move_constructible<sigma::Context>::value, "context owner moves");
static_assert(!std::is_copy_constructible<sigma::Result>::value, "result owner cannot copy");
static_assert(std::is_move_constructible<sigma::Result>::value, "result owner moves");

static sigma::Bytes read(const std::string &path) {
    std::ifstream input(path, std::ios::binary);
    if (!input) throw std::runtime_error("missing frozen fixture: " + path);
    return sigma::Bytes(std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>());
}

int main(int argc, char **argv) {
    try {
        if (argc != 2) throw std::runtime_error("supply frozen-kat-directory");
        for (const auto &label : {"0321", "0323", "0324"}) {
            const auto directory = std::string(argv[1]) + "/" + label + "/";
            auto context = sigma::Context::parse(read(directory + "context.bin"));
            const auto message = read(directory + "message.bin");
            const auto expected = read(directory + "digest.bin");
            auto options = sigma::Options();
            options.observe(SIGMA_TRACE | SIGMA_COUNTS | SIGMA_CAPTURE | SIGMA_AUDIT, 16 * 1024 * 1024);
            auto result = sigma::hash_bytes(context, message, &options);
            if (result.field(SIGMA_WIRE) != expected || !result.verify_prepared(expected)) return 1;
            result.validate_trace();
            if (result.counts_len() == 0 || result.capture_len() == 0 || result.count(0).calls == 0) return 1;
            auto hasher = sigma::Hasher(context, &options);
            options.close(); context.close();
            hasher.update(message);
            auto checkpoint = hasher.checkpoint();
            auto final = hasher.finalize(); hasher.close();
            if (!checkpoint.provisional || checkpoint.offset != message.size() || final.field(SIGMA_WIRE) != expected) return 1;
            auto moved = std::move(final);
            if (moved.field(SIGMA_WIRE) != expected) return 1;
            try { final.field(SIGMA_WIRE); return 1; } catch (const sigma::Error &error) { if (error.status() != SIGMA_STATE) return 1; }
            auto inspected = sigma::Result::inspect(SIGMA_DIGEST, expected);
            try { inspected.verify_prepared(expected); return 1; } catch (const sigma::Error &error) { if (error.status() != SIGMA_STATE) return 1; }
        }
        return 0;
    } catch (const std::exception &) { return 1; }
}
