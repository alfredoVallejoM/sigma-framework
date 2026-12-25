#!/usr/bin/env python3
"""Exercise the Linux cdylib ABI with ctypes, without importing Sigma Python.

Run only against a coordinated, already-built candidate. The library must be an
absolute path and its installed sigma-worker sibling must exist for PROCESS.
This checks the foreign ABI and ownership; original-only conformance is separate.
"""

from __future__ import annotations

import argparse
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


H, Z, U8, U16, U32, U64, I32 = (C.c_void_p, C.c_size_t, C.c_uint8,
    C.c_uint16, C.c_uint32, C.c_uint64, C.c_int32)
P = C.POINTER
READ = C.CFUNCTYPE(I32, H, P(U8), Z, P(Z))
RESET = C.CFUNCTYPE(I32, H)
RUN = C.CFUNCTYPE(I32, H, H)
OK, ARGUMENT, DECODE, LIMIT, IO, CHANGED, STATE, CANCELLED = range(8)
BACKEND, BUFFER, UNSUPPORTED, CALLBACK, INTERNAL, RANGE = range(8, 14)
SUITES = (0x0321, 0x0323, 0x0324)

# Explicit widths match the public C header; handles remain opaque void pointers.
SIGNATURES = {
    'abi': (U32, []), 'capabilities': (U64, []),
    'version': (I32, [P(U8), Z, P(Z)]),
    'context_new': (I32, [U16, P(U8), Z, P(U8), Z, P(U8), Z, P(H)]),
    'context_parse': (I32, [P(U8), Z, P(H)]),
    'context_copy': (I32, [H, P(U8), Z, P(Z)]), 'context_free': (None, [H]),
    'options_new': (I32, [P(H)]), 'options_limits': (I32, [H, U64, U64, Z]),
    'options_backend': (I32, [H, U32, U32]), 'options_custom': (I32, [H, RUN, H]),
    'options_observe': (I32, [H, U32, U64]), 'options_free': (None, [H]),
    'cancel_new': (I32, [P(H)]), 'cancel_request': (None, [H]), 'cancel_free': (None, [H]),
    'source_bytes': (I32, [P(U8), Z, P(H)]),
    'source_file': (I32, [U32, P(U8), Z, U32, P(H)]),
    'source_reader': (I32, [READ, H, P(H)]),
    'source_replay': (I32, [U64, READ, RESET, H, P(H)]), 'source_free': (None, [H]),
    'hash_bytes': (I32, [H, P(U8), Z, H, H, P(H)]),
    'evaluate': (I32, [H, H, H, H, P(H)]),
    'inspect': (I32, [U32, P(U8), Z, P(H)]),
    'verify': (I32, [H, H, U32, P(U8), Z, H, P(U8)]),
    'verify_prepared': (I32, [H, P(U8), Z, P(U8)]), 'validate_trace': (I32, [H]),
    'result_info': (I32, [H, P(U16), P(U64), P(U64), P(U64), P(U32)]),
    'result_copy': (I32, [H, U32, U64, U32, P(U8), Z, P(Z)]),
    'counts_len': (I32, [H, P(Z)]),
    'counts_get': (I32, [H, Z, P(U16), P(U16), P(U64), P(U64), P(U64)]),
    'capture_len': (I32, [H, P(Z)]), 'capture_algorithm': (I32, [H, Z, P(U16)]),
    'result_free': (None, [H]), 'hasher_new': (I32, [H, H, P(H)]),
    'hasher_update': (I32, [H, P(U8), Z]), 'hasher_info': (I32, [H, P(U64), P(U8)]),
    'hasher_checkpoint': (I32, [H, H, P(U64), P(U8), P(H)]),
    'hasher_finalize': (I32, [H, H, P(H)]), 'hasher_free': (None, [H]),
    'tasks_len': (I32, [H, P(Z)]),
    'task_get': (I32, [H, Z, P(U16), P(U16), P(U16), P(U8), Z, P(Z)]),
    'task_submit': (I32, [H, U16, P(U8), Z]),
}


def sha(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def data(value: bytes):
    return (U8 * len(value)).from_buffer_copy(value) if value else None


class Contract:
    def __init__(self, library: Path, header: Path):
        self.assertions = 0
        self.calls: dict[str, int] = {}
        self.live: dict[int, tuple[str, H]] = {}
        self.callbacks = []  # Own every CFUNCTYPE through the last foreign use.
        self.callback_errors: list[str] = []
        self.sections: list[str] = []
        self.library = C.CDLL(str(library))
        expected = set(re.findall(r'\b(sigma_v1_\w+)\s*\(', header.read_text()))
        declarations = {'sigma_v1_' + name for name in SIGNATURES}
        self.require(expected == declarations, 'ctypes declarations differ from public header')
        command = ['nm', '-D', '--defined-only', str(library)]
        listing = subprocess.run(command, capture_output=True, text=True, check=True).stdout
        actual = {line.split()[-1].split('@')[0] for line in listing.splitlines()
            if line.split() and line.split()[-1].startswith('sigma_v1_')}
        self.require(actual == expected, f'export mismatch: missing={expected-actual}, extra={actual-expected}')
        self.symbols = sorted(actual)
        self.symbol_listing = listing
        for name, (returns, arguments) in SIGNATURES.items():
            function = getattr(self.library, 'sigma_v1_' + name)
            function.restype, function.argtypes = returns, arguments
            setattr(self, name, self.wrap(name, function))

    def wrap(self, name, function):
        def call(*arguments):
            self.calls[name] = self.calls.get(name, 0) + 1
            return function(*arguments)
        return call

    def require(self, condition, message):
        self.assertions += 1
        if not condition:
            raise AssertionError(message)

    def status(self, value, expected=OK):
        self.require(value == expected, f'status {value}, expected {expected}')

    def owner(self, kind, value):
        self.require(value.value is not None, f'{kind} did not publish an owner')
        self.require(value.value not in self.live, 'duplicate live handle address')
        self.live[value.value] = (kind, value)
        return value

    def make(self, kind, function, *arguments):
        value = H()
        self.status(function(*arguments, C.byref(value)))
        return self.owner(kind, value)

    def release(self, value):
        kind, owned = self.live.pop(value.value)
        getattr(self, kind + '_free')(owned)

    def close(self):
        for address, (kind, value) in list(self.live.items())[::-1]:
            getattr(self, kind + '_free')(value)
            del self.live[address]

    def context_for(self, suite, salt=b'ctypes ABI\0salt'):
        return self.make('context', self.context_new, suite, data(salt), len(salt),
            None, 0, None, 0)

    def hashed(self, context, message, options=None, token=None):
        return self.make('result', self.hash_bytes, context, data(message), len(message), options, token)

    def copied(self, function, *prefix):
        needed = Z(99)
        self.status(function(*prefix, None, 0, C.byref(needed)))
        length = needed.value
        destination = (U8 * (length + 3))(*([0xa5] * (length + 3)))
        if length:
            self.status(function(*prefix, destination, length - 1, C.byref(needed)), BUFFER)
            self.require(bytes(destination) == b'\xa5' * (length + 3), 'short copy changed destination')
            self.require(needed.value == length, 'short copy changed required length')
        self.status(function(*prefix, destination, length, C.byref(needed)))
        self.require(needed.value == length, 'exact copy changed required length')
        self.require(bytes(destination)[length:] == b'\xa5' * 3, 'copy wrote beyond exact length')
        return bytes(destination)[:length]

    def field(self, result, selector, index=0, branch=0):
        return self.copied(self.result_copy, result, selector, index, branch)

    def missing(self, result, selector, expected, index=0, branch=0):
        destination = (U8 * 8)(*([0xa5] * 8))
        needed = Z(99)
        self.status(self.result_copy(result, selector, index, branch, destination, 8,
            C.byref(needed)), expected)
        self.require(needed.value == 0 and bytes(destination) == b'\xa5' * 8,
            'failed field copy published data')

    def info(self, result):
        values = (U16(), U64(), U64(), U64(), U32())
        self.status(self.result_info(result, *(C.byref(value) for value in values)))
        return tuple(value.value for value in values)

    def observations(self, result):
        length = Z()
        self.status(self.counts_len(result, C.byref(length)))
        self.require(length.value > 0, 'COUNTS was requested but empty')
        rows = []
        for index in range(length.value):
            values = (U16(), U16(), U64(), U64(), U64())
            self.status(self.counts_get(result, index, *(C.byref(value) for value in values)))
            rows.append(tuple(value.value for value in values))
        self.require(all(row[2] > 0 and row[4] > 0 for row in rows), 'invalid primitive count')
        self.require([row[:2] for row in rows] == sorted(set(row[:2] for row in rows)),
            'counts are not unique and numerically sorted')
        self.status(self.capture_len(result, C.byref(length)))
        self.require(length.value > 0, 'CAPTURE was requested but empty')
        algorithm = U16()
        self.status(self.capture_algorithm(result, length.value, C.byref(algorithm)), RANGE)
        self.require(algorithm.value == 0, 'capture error did not clear algorithm')
        for index in {0, length.value - 1}:
            self.status(self.capture_algorithm(result, index, C.byref(algorithm)))
            self.require(algorithm.value != 0 and self.field(result, 12, index), 'invalid captured input')
        return rows

    def evaluate_sources(self, context, message, expected):
        source = self.make('source', self.source_bytes, data(message), len(message))
        result = self.make('result', self.evaluate, context, source, None, None)
        self.release(source)
        self.require(self.field(result, 1) == expected, 'owned byte source differs')
        self.release(result)

        # Constructors copy native path bytes; opening remains lazy.
        path = Path('input.bin').resolve()
        path.write_bytes(message)
        raw_path = os.fsencode(path)
        for flags in (0, 1, 3):
            source = self.make('source', self.source_file, 1, data(raw_path), len(raw_path), flags)
            result = self.make('result', self.evaluate, context, source, None, None)
            self.require(self.field(result, 1) == expected, 'file route differs')
            self.release(result)
            self.release(source)

        def reader(replay=False, fail=False):
            state = {'position': 0, 'reads': 0, 'resets': 0}
            @READ
            def read(_user, destination, capacity, written):
                try:
                    state['reads'] += 1
                    if fail:
                        written[0] = Z(-1).value
                        return IO
                    count = min(capacity, 2, len(message) - state['position'])
                    block = message[state['position']:state['position'] + count]
                    if count:
                        C.memmove(destination, block, count)
                    written[0] = count
                    state['position'] += count
                    return OK
                except BaseException as error:
                    self.callback_errors.append(repr(error))
                    return CALLBACK
            @RESET
            def reset(_user):
                state['position'] = 0
                state['resets'] += 1
                return OK
            self.callbacks.extend((read, reset))
            source = (self.make('source', self.source_replay, len(message), read, reset, None)
                if replay else self.make('source', self.source_reader, read, None))
            return source, state

        wire = data(expected)
        other = self.context_for(self.info_suite, b'another context')
        source, state = reader()
        matched = U8(99)
        self.status(self.verify(other, source, 1, wire, len(expected), None, C.byref(matched)))
        self.require(matched.value == 0 and state['reads'] == 0, 'context mismatch consumed reader')
        self.status(self.verify(context, source, 1, wire, len(expected), None, C.byref(matched)))
        self.require(matched.value == 1 and state['reads'] > 0, 'reader verification failed')
        self.status(self.verify(context, source, 1, wire, len(expected), None, C.byref(matched)), STATE)
        self.require(matched.value == 0, 'consumed reader verification published match')
        self.release(source)
        self.release(other)
        source, state = reader(replay=True)
        result = self.make('result', self.evaluate, context, source, None, None)
        self.require(self.field(result, 1) == expected and state['resets'] == 3,
            'replay does not match the three-pass contract')
        self.release(result)
        self.release(source)
        source, state = reader(fail=True)
        result = H(1)
        self.status(self.evaluate(context, source, None, None, C.byref(result)), CALLBACK)
        self.require(result.value is None and state['reads'] == 1, 'callback failure published a result')
        self.release(source)

    def lifecycle(self, suite):
        self.info_suite = suite
        message = b'ab\0c'
        context = self.context_for(suite)
        encoded = self.copied(self.context_copy, context)
        parsed = self.make('context', self.context_parse, data(encoded), len(encoded))
        self.require(self.copied(self.context_copy, parsed) == encoded, 'context parse/copy differs')
        self.release(parsed)
        ordinary = self.hashed(context, message)
        expected = self.field(ordinary, 1)
        self.require(self.info(ordinary)[-1] == 0, 'ordinary result retained optional fields')
        for selector in (5, 6, 7, 8, 9, 10, 11, 12, 14):
            self.missing(ordinary, selector, STATE)
        self.missing(ordinary, 99, ARGUMENT)
        self.missing(ordinary, 1, RANGE, 1)
        self.missing(ordinary, 1, RANGE, 0, 1)
        matched = U8(99)
        self.status(self.verify_prepared(ordinary, data(expected), len(expected), C.byref(matched)))
        self.require(matched.value == 1, 'ordinary evaluated provenance was lost')
        self.status(self.validate_trace(ordinary), STATE)
        self.evaluate_sources(context, message, expected)

        options = self.make('options', self.options_new)
        self.status(self.options_observe(options, 15, 8 << 20))
        self.status(self.options_observe(options, 16, 0), ARGUMENT)
        self.status(self.options_limits(options, 0, 0, 0), ARGUMENT)
        rich = self.hashed(context, message, options)
        self.require(self.field(rich, 1) == expected, 'observation flags changed digest wire')
        self.require(self.info(rich) == (suite, *self.info(ordinary)[1:4], 15), 'result metadata differs')
        counts = self.observations(rich)
        self.status(self.validate_trace(rich))
        _, target, states, _, _ = self.info(rich)
        rounds = target + states - 1
        for selector in (2, 3, 4, 5, 8, 11, 13, 14):
            self.require(bool(self.field(rich, selector)), 'requested scalar field missing')
        for selector in (6, 7):
            self.field(rich, selector, rounds)
            self.missing(rich, selector, RANGE, rounds + 1)
        self.field(rich, 9, rounds - 1)
        if suite == SUITES[0]:
            self.missing(rich, 10, STATE)
        else:
            self.require(len(self.field(rich, 10, rounds - 1, 3)) == 64, 'branch width differs')
            self.missing(rich, 10, RANGE, 0, 4)
        audit = self.field(rich, 11)
        for kind, blob, flags in ((1, expected, 0), (2, audit, 8)):
            inspected = self.make('result', self.inspect, kind, data(blob), len(blob))
            self.require(self.field(inspected, 1) == expected and self.info(inspected)[-1] == flags,
                'inspect metadata or inner wire differs')
            self.status(self.verify_prepared(inspected, data(expected), len(expected), C.byref(matched)), STATE)
            self.require(matched.value == 0, 'inspected result gained evaluated provenance')
            self.status(self.validate_trace(inspected), STATE)
            self.missing(inspected, 14, STATE)
            self.release(inspected)
            for value, matches in ((message, 1), (b'wrong', 0)):
                source = self.make('source', self.source_bytes, data(value), len(value))
                self.status(self.verify(context, source, kind, data(blob), len(blob), None, C.byref(matched)))
                self.require(matched.value == matches, 'full verification match differs')
                self.release(source)
        self.require(self.observations(rich) == counts, 'copy queries changed frozen counts')

        # Hasher owns a logical options clone and returns independent prefix owners.
        self.status(self.options_limits(options, 2, 128, 4))
        hasher = self.make('hasher', self.hasher_new, context, options)
        self.release(options)
        self.status(self.hasher_update(hasher, data(message[:3]), 3))
        offset, rolled = U64(99), U8(99)
        self.status(self.hasher_info(hasher, C.byref(offset), C.byref(rolled)))
        self.require((offset.value, rolled.value) == (3, 1), 'spool threshold or offset differs')
        provisional, prefix = U8(99), H()
        self.status(self.hasher_checkpoint(hasher, None, C.byref(offset), C.byref(provisional), C.byref(prefix)))
        self.owner('result', prefix)
        self.require((offset.value, provisional.value) == (3, 1), 'checkpoint metadata differs')
        repeated = H()
        self.status(self.hasher_checkpoint(hasher, None, C.byref(offset), C.byref(provisional), C.byref(repeated)))
        self.owner('result', repeated)
        self.require(self.field(repeated, 1) == self.field(prefix, 1), 'checkpoint is not repeatable')
        self.release(repeated)
        self.status(self.hasher_update(hasher, data(message[3:]), 1))
        final = self.make('result', self.hasher_finalize, hasher, None)
        self.status(self.hasher_update(hasher, None, 0), STATE)
        discarded = H(1)
        self.status(self.hasher_finalize(hasher, None, C.byref(discarded)), STATE)
        self.require(discarded.value is None, 'second finalize published an owner')
        self.release(hasher)
        self.release(context)
        self.release(ordinary)
        self.require(self.field(final, 1) == expected, 'final result depends on destroyed inputs')
        self.require(self.info(prefix)[3:] == (3, 15), 'prefix result depends on destroyed Hasher')
        self.status(self.validate_trace(prefix))
        self.require(self.field(rich, 1) == expected, 'rich result depends on destroyed options/context')
        for result in (prefix, final, rich):
            self.release(result)
        self.sections.append(f'suite-{suite:04x}: sources, observations, evidence, ownership and incremental lifecycle')

    def cancellation_and_backends(self):
        context = self.context_for(SUITES[1])
        expected_result = self.hashed(context, b'abc')
        expected = self.field(expected_result, 1)
        self.release(expected_result)
        token = self.make('cancel', self.cancel_new)
        self.cancel_request(token)
        hasher = self.make('hasher', self.hasher_new, context, None)
        offset, provisional, out = U64(99), U8(99), H(1)
        self.status(self.hasher_checkpoint(hasher, token, C.byref(offset), C.byref(provisional), C.byref(out)), CANCELLED)
        self.require((offset.value, provisional.value, out.value) == (0, 0, None), 'cancelled checkpoint published outputs')
        self.status(self.hasher_update(hasher, data(b'abc'), 3))
        self.status(self.hasher_finalize(hasher, token, C.byref(out)), CANCELLED)
        self.status(self.hasher_update(hasher, None, 0), STATE)
        self.release(hasher)
        self.release(token)
        options = self.make('options', self.options_new)
        for kind in (2, 3):
            self.status(self.options_backend(options, kind, 2))
            result = self.hashed(context, b'abc', options)
            self.require(self.field(result, 1) == expected, 'native backend differs from serial')
            self.release(result)
        self.status(self.options_backend(options, 99, 0), ARGUMENT)
        result = self.hashed(context, b'abc', options)
        self.require(self.field(result, 1) == expected, 'failed setter changed backend')
        self.release(result)

        @RUN
        def failed(_user, _tasks):
            return IO
        @RUN
        def ignored_bad(_user, tasks):
            try:
                length = Z()
                self.status(self.tasks_len(tasks, C.byref(length)))
                position, algorithm, domain, needed = U16(), U16(), U16(), Z()
                self.status(self.task_get(tasks, 0, C.byref(position), C.byref(algorithm),
                    C.byref(domain), None, 0, C.byref(needed)))
                self.require(needed.value > 0 and algorithm.value > 0 and domain.value > 0,
                    'task query did not publish metadata')
                self.status(self.task_submit(tasks, position, None, 1), ARGUMENT)
                # Ignore this malformed response and report callback success.
                return OK
            except BaseException as error:
                self.callback_errors.append(repr(error))
                return CALLBACK
        self.callbacks.extend((failed, ignored_bad))
        for callback, status in ((failed, CALLBACK), (ignored_bad, BACKEND)):
            self.status(self.options_custom(options, callback, None))
            out = H(1)
            self.status(self.hash_bytes(context, data(b'abc'), 3, options, None, C.byref(out)), status)
            self.require(out.value is None, 'foreign backend failure published an owner')
        self.release(options)
        self.release(context)
        self.sections.append('cancelled checkpoint/finalize; native worker lookup from another cwd; foreign callback categories')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--library', type=Path, required=True)
    parser.add_argument('--header', type=Path,
        default=Path(__file__).resolve().parents[1] / 'crates/sigma-ffi/include/sigma.h')
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != 'linux' or not args.library.is_absolute():
        parser.error('This harness requires Linux and an absolute cdylib path.')
    library, header, report = args.library.resolve(strict=True), args.header.resolve(strict=True), args.report.resolve()
    worker = library.parent / 'sigma-worker'
    before = {str(path): sha(path) for path in (library, header, worker)}
    contract = None
    result = dict(schema='sigma-ctypes-abi-contract-v1', status='failed', library=str(library),
        artifacts_sha256=before, interpreter=sys.version, platform=sys.platform,
        native_compilation_executed=False, python_engine_imported=False,
        limitations=['Linux host ABI/ownership checks; original-only algorithm conformance and separate C/C++ linkage are independent.'])
    previous_cwd = Path.cwd()
    try:
        contract = Contract(library, header)
        contract.require(contract.abi() == 1 << 16, 'ABI version differs')
        contract.require(contract.capabilities() & 31 == 31, 'required Linux capabilities missing')
        version = contract.copied(contract.version).decode('utf-8')
        contract.require(version == '3.0.0-alpha.1', 'package version differs')
        # The installed worker must resolve beside the library, independent of cwd.
        with tempfile.TemporaryDirectory(prefix='sigma-ctypes-contract-') as temporary:
            os.chdir(temporary)
            for suite in SUITES:
                contract.lifecycle(suite)
            contract.cancellation_and_backends()
        contract.require(not contract.live, 'native owners leaked by the client')
        contract.require(not contract.callback_errors, f'Python callback failed: {contract.callback_errors}')
        contract.require('sigma' not in sys.modules, 'Python Sigma engine was imported')
        for kind in ('context', 'options', 'source', 'result', 'hasher', 'cancel'):
            getattr(contract, kind + '_free')(None)
        after = {str(path): sha(path) for path in (library, header, worker)}
        contract.require(before == after, 'candidate changed during ABI checks')
        result.update(status='ok', version=version, symbols=contract.symbols,
            nm_defined_symbols=contract.symbol_listing, assertions=contract.assertions,
            calls=contract.calls, sections=contract.sections,
            uncalled_exports=sorted(set(SIGNATURES) - set(contract.calls)))
    except BaseException as error:
        result['error'] = repr(error)
        raise
    finally:
        os.chdir(previous_cwd)
        if contract is not None:
            contract.close()
            result.update(assertions=contract.assertions, calls=contract.calls,
                callback_errors=contract.callback_errors)
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(json.dumps({'status': result['status'], 'assertions': contract.assertions,
        'exports': len(contract.symbols), 'report_sha256': sha(report)}, sort_keys=True))


if __name__ == '__main__':
    main()
