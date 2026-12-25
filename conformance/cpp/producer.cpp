// Inputs only. Original expectations and byte comparison stay in the runner.
#include <sigma.hpp>
#include <algorithm>
#include <atomic>
#include <cstring>
#include <fstream>
#include <iostream>
#include <iterator>
#include <optional>
#include <thread>

using sigma::Bytes;
static Bytes read_file(const char *path) {
    std::ifstream input(path, std::ios::binary);
    if (!input) throw std::runtime_error("cannot open input");
    Bytes bytes{std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
    if (input.bad()) throw std::runtime_error("cannot read input");
    return bytes;
}
static void hex(const Bytes &bytes) {
    constexpr char digits[] = "0123456789abcdef";
    for (auto byte : bytes) std::cout << digits[byte >> 4] << digits[byte & 15];
    std::cout << '\n';
}
static void emit(const sigma::Result &result, unsigned field, std::uint64_t index = 0, unsigned branch = 0) {
    std::cout << field << ' ' << index << ' ' << branch << ' ';
    hex(result.field(field, index, branch));
}
struct Reader {
    const Bytes &bytes;
    std::size_t offset = 0, calls = 0, resets = 0;
    unsigned mode = 0;
    sigma::Cancellation *cancel = nullptr;
};
static sigma_status SIGMA_CALL read_callback(void *user, std::uint8_t *dst, std::size_t cap, std::size_t *written) noexcept {
    auto &reader = *static_cast<Reader *>(user);
    ++reader.calls; *written = 0;
    if (reader.mode == 1) return SIGMA_IO;
    if (reader.mode == 2) { *written = cap + 1; return SIGMA_OK; }
    try { if (reader.cancel) { std::thread request([&] { reader.cancel->request(); }); request.join(); } }
    catch (...) { return SIGMA_CALLBACK; }
    const auto n = std::min(cap, reader.bytes.size() - reader.offset);
    if (n) {
        std::memcpy(dst, reader.bytes.data() + reader.offset, n);
        if (reader.mode == 3 && reader.resets >= 2 && reader.offset == 0) dst[0] ^= 1;
    }
    reader.offset += n; *written = n; return SIGMA_OK;
}
static sigma_status SIGMA_CALL reset_callback(void *user) noexcept {
    auto &reader = *static_cast<Reader *>(user); reader.offset = 0; ++reader.resets; return SIGMA_OK;
}
static sigma_status SIGMA_CALL custom_callback(void *user, sigma_tasks *raw) noexcept {
    try {
        auto &mode = *static_cast<unsigned *>(user);
        sigma::TaskBatch batch(raw);
        if (batch.size() != 4) return SIGMA_CALLBACK;
        const auto first = batch.get(0);
        if (first.position != 0 || first.frame.empty()) return SIGMA_CALLBACK;
        if (mode == 1) return SIGMA_IO;
        std::array<std::uint8_t, 64> zeros{};
        if (mode == 2) {
            batch.submit(first.position, zeros);
            try { batch.submit(first.position, zeros); return SIGMA_CALLBACK; }
            catch (const sigma::Error &error) { if (error.status() != SIGMA_BACKEND) return SIGMA_CALLBACK; }
        }
        // Incomplete/invalid submissions must be rejected even when run says OK.
        return SIGMA_OK;
    } catch (...) { return SIGMA_CALLBACK; }
}
static std::size_t suffix(const std::string &route, const std::string &prefix) {
    if (route.rfind(prefix, 0) != 0) return 0;
    const auto digits = route.substr(prefix.size());
    if (digits.empty() || digits.find_first_not_of("0123456789") != std::string::npos) throw std::runtime_error("bad route");
    const auto value = std::stoull(digits);
    if (!value || value > 1u << 24) throw std::runtime_error("bad route size");
    return static_cast<std::size_t>(value);
}
static void produce(const char *context_file, const char *message_file, const std::string &route) {
    auto context = sigma::Context::parse(read_file(context_file));
    auto message = read_file(message_file);
    auto options = sigma::Options();
    std::optional<sigma::Source> source;
    std::optional<sigma::Hasher> hasher;
    std::optional<sigma::Result> result, direct;
    Reader reader{message};
    std::size_t step = 0;
    if (route == "bytes") {
        options.observe(SIGMA_TRACE);
        direct.emplace(sigma::hash_bytes(context, message));
        source.emplace(sigma::Source::bytes(message));
        result.emplace(sigma::evaluate(context, *source, &options));
        std::cout << "direct "; hex(direct->field(SIGMA_WIRE));
    } else if (route == "file" || route == "mmap") {
        const Bytes path(message_file, message_file + std::strlen(message_file));
        source.emplace(sigma::Source::file(SIGMA_PATH_UNIX, path, SIGMA_SNAPSHOT | (route == "mmap" ? SIGMA_MMAP : 0)));
        result.emplace(sigma::evaluate(context, *source, &options));
    } else if ((step = suffix(route, "reader-"))) {
        options.limits(1u << 20, 1u << 30, step);
        source.emplace(sigma::Source::reader(read_callback, &reader));
        result.emplace(sigma::evaluate(context, *source, &options));
    } else if (route == "replay") {
        source.emplace(sigma::Source::replay(message.size(), read_callback, reset_callback, &reader));
        result.emplace(sigma::evaluate(context, *source, &options));
    } else if ((step = suffix(route, "incremental-"))) {
        hasher.emplace(context, &options);
        for (std::size_t offset = 0; offset < message.size(); offset += step) {
            const auto end = std::min(offset + step, message.size());
            hasher->update(Bytes(message.begin() + offset, message.begin() + end));
        }
        result.emplace(hasher->finalize());
    } else {
        if ((step = suffix(route, "thread-"))) options.backend(SIGMA_THREADS, static_cast<std::uint32_t>(step));
        else if ((step = suffix(route, "process-"))) options.backend(SIGMA_PROCESSES, static_cast<std::uint32_t>(step));
        else if (route == "serial") options.backend(SIGMA_SERIAL);
        else throw std::runtime_error("unknown route");
        result.emplace(sigma::hash_bytes(context, message, &options));
    }
    direct.reset(); source.reset(); hasher.reset(); context.close(); options.close(); message.clear();
    const auto info = result->info();
    std::cout << "info " << info.suite << ' ' << info.target_round << ' ' << info.state_count << ' ' << info.message_bytes << ' ' << info.flags << '\n';
    for (auto field : {SIGMA_WIRE, SIGMA_CONTEXT, SIGMA_HEADER, SIGMA_WINDOW, SIGMA_PARAMETERS}) emit(*result, field);
    if (info.flags & SIGMA_TRACE) {
        result->validate_trace();
        for (auto field : {SIGMA_BINDING, SIGMA_INIT_PLAN, SIGMA_SOURCE_ID}) emit(*result, field);
        for (std::uint64_t round = 0; round < info.target_round + info.state_count; ++round) {
            emit(*result, SIGMA_HISTORY, round); emit(*result, SIGMA_STATE_BYTES, round);
            if (round) {
                emit(*result, SIGMA_PLAN, round - 1);
                if (info.suite != SIGMA_WIDE) for (unsigned branch = 0; branch < 4; ++branch) emit(*result, SIGMA_BRANCH, round - 1, branch);
            }
        }
    }
}
template<class Function> static void contract(const char *name, Function function) {
    try { const auto matched = function(); std::cout << "contract " << name << " 0 " << matched << '\n'; }
    catch (const sigma::Error &error) { std::cout << "contract " << name << ' ' << error.status() << " 0\n"; }
}
static void contracts(const char *context_file, const char *message_file) {
    const auto context_wire = read_file(context_file), message = read_file(message_file);
    auto context = sigma::Context::parse(context_wire);
    sigma::Options options; options.observe(SIGMA_TRACE | SIGMA_COUNTS | SIGMA_CAPTURE | SIGMA_AUDIT, 16u << 20);
    auto baseline = sigma::hash_bytes(context, message, &options);
    const auto wire = baseline.field(SIGMA_WIRE);
    contract("abi-version", [&] { return sigma_v1_abi() == 65536 && sigma::version() == Bytes({'3','.','0','.','0','-','a','l','p','h','a','.','1'}) && (sigma::capabilities() & 31) == 31; });
    contract("context-roundtrip", [&] { return context.bytes() == context_wire; });
    contract("context-suite", [&] { auto bad = sigma::Context::for_suite(0); return false; });
    contract("context-oversize", [&] { auto bad = sigma::Context::for_suite(SIGMA_WIDE, Bytes(4097)); return false; });
    contract("context-decode", [&] { auto bad = sigma::Context::parse(Bytes(context_wire.begin(), context_wire.end() - 1)); return false; });
    contract("bad-limits", [&] { sigma::Options value; value.limits(1, 0, 0); return false; });
    contract("bad-backend", [&] { sigma::Options value; value.backend(99); return false; });
    contract("bad-observation", [&] { sigma::Options value; value.observe(16); return false; });
    contract("nil-reader", [&] { auto value = sigma::Source::reader(nullptr, nullptr); return false; });
    contract("nil-replay", [&] { auto value = sigma::Source::replay(0, read_callback, nullptr, nullptr); return false; });
    contract("nil-custom", [&] { sigma::Options value; value.custom(nullptr, nullptr); return false; });
    contract("inspect-roundtrip", [&] { auto value = sigma::Result::inspect(SIGMA_DIGEST, wire); return value.field(SIGMA_WIRE) == wire; });
    contract("inspect-unprepared", [&] { auto value = sigma::Result::inspect(SIGMA_DIGEST, wire); return value.verify_prepared(wire); });
    contract("inspect-no-trace", [&] { auto value = sigma::Result::inspect(SIGMA_DIGEST, wire); value.validate_trace(); return false; });
    contract("bad-field", [&] { return baseline.field(99).empty(); });
    contract("bad-index", [&] { return baseline.field(SIGMA_WIRE, 1).empty(); });
    contract("count-range", [&] { baseline.count(baseline.counts_len()); return false; });
    contract("capture-range", [&] { baseline.capture_algorithm(baseline.capture_len()); return false; });
    contract("observations", [&] { return baseline.counts_len() > 0 && baseline.count(0).calls > 0 && baseline.capture_len() > 0 && baseline.capture_algorithm(0) != 0 && !baseline.field(SIGMA_ORACLE_INPUT).empty(); });
    contract("prepared", [&] { return baseline.verify_prepared(wire); });
    contract("verify", [&] { auto source = sigma::Source::bytes(message); return sigma::verify(context, source, SIGMA_DIGEST, wire); });
    contract("verify-wrong-message", [&] { auto changed = message; changed.push_back('x'); auto source = sigma::Source::bytes(changed); return !sigma::verify(context, source, SIGMA_DIGEST, wire); });
    contract("explicit-roundtrip", [&] { const auto audit = baseline.field(SIGMA_AUDIT_WIRE); auto parsed = sigma::Result::inspect(SIGMA_EXPLICIT, audit); auto source = sigma::Source::bytes(message); return parsed.field(SIGMA_AUDIT_WIRE) == audit && sigma::verify(context, source, SIGMA_EXPLICIT, audit); });
    contract("source-copies", [&] { auto changed = message; auto source = sigma::Source::bytes(changed); std::fill(changed.begin(), changed.end(), 0); return sigma::evaluate(context, source).field(SIGMA_WIRE) == wire; });
    contract("reader-used", [&] { Reader reader{message}; auto source = sigma::Source::reader(read_callback, &reader); auto value = sigma::evaluate(context, source); auto again = sigma::evaluate(context, source); return false; });
    for (unsigned mode : {1u, 2u}) contract(mode == 1 ? "callback-failure" : "callback-capacity", [&] { Reader reader{message}; reader.mode = mode; auto source = sigma::Source::reader(read_callback, &reader); auto value = sigma::evaluate(context, source); return false; });
    contract("replay-length", [&] { Reader reader{message}; auto source = sigma::Source::replay(message.size() + 1, read_callback, reset_callback, &reader); auto value = sigma::evaluate(context, source); return false; });
    contract("replay-changed", [&] { Reader reader{message}; reader.mode = 3; auto source = sigma::Source::replay(message.size(), read_callback, reset_callback, &reader); auto value = sigma::evaluate(context, source); return false; });
    contract("spool-limit", [&] { Reader reader{message}; auto source = sigma::Source::reader(read_callback, &reader); sigma::Options limited; limited.limits(1, 0, 4096); auto value = sigma::evaluate(context, source, &limited); return false; });
    contract("capture-limit", [&] { sigma::Options limited; limited.observe(SIGMA_CAPTURE, 1); auto value = sigma::hash_bytes(context, message, &limited); return false; });
    contract("cancel-before", [&] { sigma::Cancellation cancel; cancel.request(); auto value = sigma::hash_bytes(context, message, nullptr, &cancel); return false; });
    contract("cancel-reader", [&] { sigma::Cancellation cancel; Reader reader{message}; reader.cancel = &cancel; auto source = sigma::Source::reader(read_callback, &reader); auto value = sigma::evaluate(context, source, nullptr, &cancel); return false; });
    contract("checkpoint", [&] { sigma::Hasher value(context); value.update(message); auto checkpoint = value.checkpoint(); const auto info = value.info(); return checkpoint.provisional && checkpoint.offset == message.size() && info.offset == message.size() && checkpoint.result.field(SIGMA_WIRE) == wire && value.finalize().field(SIGMA_WIRE) == wire; });
    contract("cancel-checkpoint", [&] { sigma::Hasher value(context); value.update(message); sigma::Cancellation cancel; cancel.request(); auto checkpoint = value.checkpoint(&cancel); return false; });
    contract("cancel-finalize", [&] { sigma::Hasher value(context); value.update(message); sigma::Cancellation cancel; cancel.request(); auto final = value.finalize(&cancel); return false; });
    contract("hasher-consumed", [&] { sigma::Hasher value(context); auto result = value.finalize(); value.update({}); return false; });
    contract("owner-independent", [&] { auto copied = sigma::Context::parse(context_wire); sigma::Options local; sigma::Hasher value(copied, &local); copied.close(); local.close(); value.update(message); auto result = value.finalize(); value.close(); auto moved = std::move(result); return moved.field(SIGMA_WIRE) == wire; });
    contract("closed-owner", [&] { auto result = sigma::hash_bytes(context, message); result.close(); result.close(); return result.field(SIGMA_WIRE).empty(); });
    contract("concurrent-immutable", [&] {
        std::atomic<bool> valid{true}; std::vector<std::thread> threads;
        for (unsigned i = 0; i < 4; ++i) threads.emplace_back([&] { try { for (unsigned j = 0; j < 3; ++j) { auto result = sigma::hash_bytes(context, message, &options); if (context.bytes() != context_wire || baseline.field(SIGMA_WIRE) != wire || result.field(SIGMA_WIRE) != wire || result.counts_len() != baseline.counts_len()) valid = false; } } catch (...) { valid = false; } });
        for (auto &thread : threads) thread.join();
        return valid.load();
    });
    if (baseline.info().suite != SIGMA_WIDE) {
        for (unsigned mode : {0u, 1u, 2u}) contract(mode == 0 ? "custom-incomplete" : mode == 1 ? "custom-failure" : "custom-duplicate", [&] { sigma::Options custom; custom.custom(custom_callback, &mode); auto value = sigma::hash_bytes(context, message, &custom); return false; });
    }
}
int main(int argc, char **argv) {
    try {
        sigma::require_abi();
        if (argc == 4 && std::string(argv[1]) == "--contracts") contracts(argv[2], argv[3]);
        else if (argc == 4 && std::string(argv[1]) == "--inspect") {
            try { const auto kind = static_cast<std::uint32_t>(std::stoul(argv[2])); auto result = sigma::Result::inspect(kind, read_file(argv[3])); std::cout << "status 0\nwire "; hex(result.field(kind == SIGMA_EXPLICIT ? SIGMA_AUDIT_WIRE : SIGMA_WIRE)); }
            catch (const sigma::Error &error) { std::cout << "status " << error.status() << '\n'; }
        } else if (argc == 4 && std::string(argv[1]) == "--evidence") {
            auto context = sigma::Context::parse(read_file(argv[2])); sigma::Options options; options.observe(SIGMA_AUDIT); auto result = sigma::hash_bytes(context, read_file(argv[3]), &options); std::cout << "status 0\nwire "; hex(result.field(SIGMA_AUDIT_WIRE));
        } else if (argc == 6 && std::string(argv[1]) == "--context") {
            auto context = sigma::Context::for_suite(static_cast<std::uint16_t>(std::stoul(argv[2])), read_file(argv[3]), read_file(argv[4]), read_file(argv[5])); std::cout << "status 0\nwire "; hex(context.bytes());
        } else if (argc == 6 && (std::string(argv[1]) == "--verify" || std::string(argv[1]) == "--verify-file")) {
            try { auto context = sigma::Context::parse(read_file(argv[2])); const Bytes path(argv[3], argv[3] + std::strlen(argv[3])); auto source = std::string(argv[1]) == "--verify-file" ? sigma::Source::file(SIGMA_PATH_UNIX, path) : sigma::Source::bytes(read_file(argv[3])); const auto matched = sigma::verify(context, source, static_cast<std::uint32_t>(std::stoul(argv[4])), read_file(argv[5])); std::cout << "status 0\nmatch " << matched << '\n'; }
            catch (const sigma::Error &error) { std::cout << "status " << error.status() << '\n'; }
        } else if (argc == 4) produce(argv[1], argv[2], argv[3]);
        else throw std::runtime_error("producer context message route, --inspect kind wire, --verify context message kind wire, or --contracts context message");
        std::cout.flush(); if (!std::cout) throw std::runtime_error("output failed");
        return 0;
    } catch (const std::exception &error) { std::cerr << error.what() << '\n'; return 2; }
}
