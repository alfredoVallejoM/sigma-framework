#ifndef SIGMA_CPP_V1_HPP
#define SIGMA_CPP_V1_HPP

#include <sigma.h>
#include <array>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace sigma {
using Bytes = std::vector<std::uint8_t>;

class Error : public std::runtime_error {
    sigma_status status_;
public:
    explicit Error(sigma_status status)
        : std::runtime_error("Sigma ABI status " + std::to_string(status)), status_(status) {}
    sigma_status status() const noexcept { return status_; }
};

inline void check(sigma_status status) { if (status != SIGMA_OK) throw Error(status); }
inline void require_abi() {
    if ((sigma_v1_abi() >> 16) != 1) throw std::runtime_error("incompatible Sigma ABI major");
}
inline const std::uint8_t *data(const Bytes &bytes) noexcept {
    return bytes.empty() ? nullptr : bytes.data();
}
template<class T, void (*Free)(T *)> struct Deleter {
    void operator()(T *value) const noexcept { Free(value); }
};
template<class T, void (*Free)(T *)> using Handle = std::unique_ptr<T, Deleter<T, Free>>;
template<class T, class D> T *live(const std::unique_ptr<T, D> &handle) {
    if (!handle) throw Error(SIGMA_STATE);
    return handle.get();
}
template<class Copy> Bytes copy(Copy function) {
    std::size_t needed = 0;
    check(function(nullptr, 0, &needed));
    Bytes bytes(needed);
    if (needed != 0) {
        const auto capacity = needed;
        check(function(bytes.data(), capacity, &needed));
        if (needed != capacity) throw std::runtime_error("Sigma immutable copy length changed");
    }
    return bytes;
}
inline Bytes version() {
    return copy([](std::uint8_t *dst, std::size_t cap, std::size_t *n) { return sigma_v1_version(dst, cap, n); });
}
inline std::uint64_t capabilities() noexcept { return sigma_v1_capabilities(); }

class Context {
    Handle<sigma_context, sigma_v1_context_free> handle_;
    explicit Context(sigma_context *value) : handle_(value) {}
public:
    static Context for_suite(std::uint16_t suite, const Bytes &salt = {},
                             const Bytes &challenge = {}, const Bytes &app = {}) {
        require_abi(); sigma_context *value = nullptr;
        check(sigma_v1_context_new(suite, data(salt), salt.size(), data(challenge), challenge.size(), data(app), app.size(), &value));
        return Context(value);
    }
    static Context parse(const Bytes &wire) {
        require_abi(); sigma_context *value = nullptr;
        check(sigma_v1_context_parse(data(wire), wire.size(), &value)); return Context(value);
    }
    sigma_context *native() const { return live(handle_); }
    Bytes bytes() const { return copy([&](std::uint8_t *dst, std::size_t cap, std::size_t *n) { return sigma_v1_context_copy(native(), dst, cap, n); }); }
    void close() noexcept { handle_.reset(); }
};

class Options {
    Handle<sigma_options, sigma_v1_options_free> handle_;
public:
    Options() {
        require_abi(); sigma_options *value = nullptr;
        check(sigma_v1_options_new(&value)); handle_.reset(value);
    }
    sigma_options *native() const { return live(handle_); }
    void limits(std::uint64_t ram, std::uint64_t spool, std::size_t read_size) { check(sigma_v1_options_limits(native(), ram, spool, read_size)); }
    void backend(std::uint32_t kind, std::uint32_t workers = 0) { check(sigma_v1_options_backend(native(), kind, workers)); }
    // run/user are borrowed through all derived hashers. Catch exceptions inside run.
    void custom(sigma_run_fn run, void *user) { check(sigma_v1_options_custom(native(), run, user)); }
    void observe(std::uint32_t flags, std::uint64_t limit = 0) { check(sigma_v1_options_observe(native(), flags, limit)); }
    void close() noexcept { handle_.reset(); }
};

class Cancellation {
    Handle<sigma_cancel, sigma_v1_cancel_free> handle_;
public:
    Cancellation() {
        require_abi(); sigma_cancel *value = nullptr;
        check(sigma_v1_cancel_new(&value)); handle_.reset(value);
    }
    sigma_cancel *native() const { return live(handle_); }
    void request() { sigma_v1_cancel_request(native()); }
    void close() noexcept { handle_.reset(); }
};

class Source {
    Handle<sigma_source, sigma_v1_source_free> handle_;
    explicit Source(sigma_source *value) : handle_(value) {}
public:
    static Source bytes(const Bytes &bytes) {
        require_abi(); sigma_source *value = nullptr;
        check(sigma_v1_source_bytes(data(bytes), bytes.size(), &value)); return Source(value);
    }
    static Source file(std::uint32_t encoding, const Bytes &path, std::uint32_t flags = SIGMA_SNAPSHOT) {
        require_abi(); sigma_source *value = nullptr;
        check(sigma_v1_source_file(encoding, data(path), path.size(), flags, &value)); return Source(value);
    }
    // Callbacks/user remain borrowed until close. They must never unwind through C.
    static Source reader(sigma_read_fn read, void *user) {
        require_abi(); sigma_source *value = nullptr;
        check(sigma_v1_source_reader(read, user, &value)); return Source(value);
    }
    static Source replay(std::uint64_t length, sigma_read_fn read, sigma_reset_fn reset, void *user) {
        require_abi(); sigma_source *value = nullptr;
        check(sigma_v1_source_replay(length, read, reset, user, &value)); return Source(value);
    }
    sigma_source *native() const { return live(handle_); }
    void close() noexcept { handle_.reset(); }
};

struct ResultInfo { std::uint16_t suite; std::uint64_t target_round, state_count, message_bytes; std::uint32_t flags; };
struct Count { std::uint16_t algorithm, domain; std::uint64_t calls, input_bytes, output_bytes; };

class Result {
    Handle<sigma_result, sigma_v1_result_free> handle_;
public:
    // Adopts a sole ABI owner. Never pass a borrowed or already-owned pointer.
    explicit Result(sigma_result *owned) : handle_(owned) {}
    static Result inspect(std::uint32_t kind, const Bytes &wire) {
        require_abi(); sigma_result *value = nullptr;
        check(sigma_v1_inspect(kind, data(wire), wire.size(), &value)); return Result(value);
    }
    sigma_result *native() const { return live(handle_); }
    ResultInfo info() const {
        ResultInfo value{};
        check(sigma_v1_result_info(native(), &value.suite, &value.target_round, &value.state_count, &value.message_bytes, &value.flags)); return value;
    }
    Bytes field(std::uint32_t field, std::uint64_t index = 0, std::uint32_t branch = 0) const {
        return copy([&](std::uint8_t *dst, std::size_t cap, std::size_t *n) { return sigma_v1_result_copy(native(), field, index, branch, dst, cap, n); });
    }
    bool verify_prepared(const Bytes &wire) const {
        std::uint8_t matched = 0; check(sigma_v1_verify_prepared(native(), data(wire), wire.size(), &matched)); return matched != 0;
    }
    void validate_trace() const { check(sigma_v1_validate_trace(native())); }
    std::size_t counts_len() const { std::size_t n = 0; check(sigma_v1_counts_len(native(), &n)); return n; }
    Count count(std::size_t index) const {
        Count value{}; check(sigma_v1_counts_get(native(), index, &value.algorithm, &value.domain, &value.calls, &value.input_bytes, &value.output_bytes)); return value;
    }
    std::size_t capture_len() const { std::size_t n = 0; check(sigma_v1_capture_len(native(), &n)); return n; }
    std::uint16_t capture_algorithm(std::size_t index) const {
        std::uint16_t value = 0; check(sigma_v1_capture_algorithm(native(), index, &value)); return value;
    }
    void close() noexcept { handle_.reset(); }
};

inline const sigma_options *native(const Options *options) { return options ? options->native() : nullptr; }
inline const sigma_cancel *native(const Cancellation *cancel) { return cancel ? cancel->native() : nullptr; }
inline Result hash_bytes(const Context &context, const Bytes &message, const Options *options = nullptr, const Cancellation *cancel = nullptr) {
    sigma_result *value = nullptr;
    check(sigma_v1_hash_bytes(context.native(), data(message), message.size(), native(options), native(cancel), &value)); return Result(value);
}
inline Result evaluate(const Context &context, Source &source, const Options *options = nullptr, const Cancellation *cancel = nullptr) {
    sigma_result *value = nullptr;
    check(sigma_v1_evaluate(context.native(), source.native(), native(options), native(cancel), &value)); return Result(value);
}
inline bool verify(const Context &context, Source &source, std::uint32_t kind, const Bytes &wire, const Cancellation *cancel = nullptr) {
    std::uint8_t matched = 0;
    check(sigma_v1_verify(context.native(), source.native(), kind, data(wire), wire.size(), native(cancel), &matched)); return matched != 0;
}

struct Checkpoint { std::uint64_t offset; bool provisional; Result result; };
struct HasherInfo { std::uint64_t offset; bool rolled; };
class Hasher {
    Handle<sigma_hasher, sigma_v1_hasher_free> handle_;
public:
    explicit Hasher(const Context &context, const Options *options = nullptr) {
        sigma_hasher *value = nullptr;
        check(sigma_v1_hasher_new(context.native(), sigma::native(options), &value)); handle_.reset(value);
    }
    sigma_hasher *native() const { return live(handle_); }
    void update(const Bytes &bytes) { check(sigma_v1_hasher_update(native(), data(bytes), bytes.size())); }
    HasherInfo info() const {
        std::uint64_t offset = 0; std::uint8_t rolled = 0;
        check(sigma_v1_hasher_info(native(), &offset, &rolled)); return {offset, rolled != 0};
    }
    Checkpoint checkpoint(const Cancellation *cancel = nullptr) {
        sigma_result *value = nullptr; std::uint64_t offset = 0; std::uint8_t provisional = 0;
        check(sigma_v1_hasher_checkpoint(native(), sigma::native(cancel), &offset, &provisional, &value));
        return {offset, provisional != 0, Result(value)};
    }
    Result finalize(const Cancellation *cancel = nullptr) {
        sigma_result *value = nullptr;
        check(sigma_v1_hasher_finalize(native(), sigma::native(cancel), &value)); return Result(value);
    }
    void close() noexcept { handle_.reset(); }
};

struct Task { std::uint16_t position, algorithm, domain; Bytes frame; };
// Borrowed only for the duration and thread of the run callback; never owns tasks.
class TaskBatch {
    sigma_tasks *tasks_;
public:
    explicit TaskBatch(sigma_tasks *borrowed) : tasks_(borrowed) {}
    std::size_t size() const { std::size_t n = 0; check(sigma_v1_tasks_len(tasks_, &n)); return n; }
    Task get(std::size_t index) const {
        Task value{};
        value.frame = copy([&](std::uint8_t *dst, std::size_t cap, std::size_t *n) {
            return sigma_v1_task_get(tasks_, index, &value.position, &value.algorithm, &value.domain, dst, cap, n);
        }); return value;
    }
    void submit(std::uint16_t position, const std::array<std::uint8_t, 64> &bytes) {
        check(sigma_v1_task_submit(tasks_, position, bytes.data(), bytes.size()));
    }
};
} // namespace sigma
#endif
