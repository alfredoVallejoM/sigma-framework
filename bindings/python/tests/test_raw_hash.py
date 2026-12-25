"""Raw provider compatibility uses frozen original provider bytes, never hashlib."""

from array import array
from pathlib import Path
import unittest

from sigma.crypto.primitives import HashAccumulator, _new_hash
from sigma.instrumentation import capture_oracle_inputs, count_primitives
from sigma.spec.ids import AlgorithmId, DomainId


ROOT = Path(__file__).resolve().parents[3]


class RawHashCompatibility(unittest.TestCase):
    def test_132_original_provider_vectors_incremental_copy_and_repeatable_digest(self):
        cases = 0
        vectors = ROOT / 'crates/sigma-core/tests/fixtures/primitives-base.tsv'
        with count_primitives() as counters, capture_oracle_inputs() as capture:
            for line in vectors.read_text().splitlines():
                fields = line.split('\t')
                if fields[0] != 'hash':
                    continue
                algorithm = AlgorithmId(int(fields[1]))
                data = b'SIGMA3DS' + int(fields[2]).to_bytes(2, 'big') + bytes.fromhex(fields[3])
                expected = bytes.fromhex(fields[4])
                provider = _new_hash(algorithm)
                provider.update(data[:5])
                copied = provider.copy()
                provider.update(bytearray(data[5:]))
                for byte in data[5:]:
                    copied.update(bytes([byte]))
                args = (64,) if algorithm is AlgorithmId.SHAKE256_512 else ()
                self.assertEqual(provider.digest(*args), expected)
                self.assertEqual(provider.hexdigest(*args), expected.hex())
                self.assertEqual(provider.digest(*args), expected)
                self.assertEqual(copied.digest(*args), expected)
                copied.update(b'independent')
                self.assertEqual(provider.digest(*args), expected)
                if args:
                    self.assertEqual(provider.digest(0), b'')
                    self.assertEqual(provider.digest(17), expected[:17])
                    self.assertEqual(provider.digest(193)[:64], expected)
                cases += 1
            self.assertEqual(cases, 132)
            self.assertEqual(counters.counts, ())
            self.assertEqual(counters.physical_counts, ())
            self.assertEqual(capture, [])

    def test_metadata_buffers_and_digest_do_not_finalize_provider(self):
        metadata = {AlgorithmId.SHA512: ('sha512', 128, 64),
            AlgorithmId.SHA3_512: ('sha3_512', 72, 64),
            AlgorithmId.BLAKE2B_512: ('blake2b', 128, 64),
            AlgorithmId.SHAKE256_512: ('shake_256', 136, 0)}
        for algorithm, expected in metadata.items():
            provider = _new_hash(algorithm)
            self.assertEqual((provider.name, provider.block_size, provider.digest_size), expected)
            provider.update(memoryview(b'abc'))
            args = (64,) if algorithm is AlgorithmId.SHAKE256_512 else ()
            before = provider.digest(*args)
            provider.update(array('B', [100]))
            self.assertNotEqual(provider.digest(*args), before)
            with self.assertRaises(BufferError):
                provider.update(memoryview(b'abcdef')[::2])
            with self.assertRaises(TypeError):
                provider.update('text')
            with self.assertRaises(AttributeError):
                provider.name = 'changed'

    def test_shake_integer_lengths_and_factory_validation(self):
        for invalid in (True, 1, '1', None):
            with self.assertRaises(TypeError):
                _new_hash(invalid)
            with self.assertRaisesRegex(TypeError, 'algorithm must be AlgorithmId'):
                HashAccumulator(invalid, DomainId.JOINT_SIGNATURE)
            with self.assertRaisesRegex(TypeError, 'domain must be DomainId'):
                HashAccumulator(AlgorithmId.SHA512, invalid)
        shake = _new_hash(AlgorithmId.SHAKE256_512)
        self.assertEqual(shake.digest(True), shake.digest(1))
        self.assertEqual(shake.digest(length=17), shake.digest(17))
        with self.assertRaises(TypeError):
            shake.digest()
        with self.assertRaises(SystemError):
            shake.digest(-1)
        with self.assertRaises(OverflowError):
            shake.digest(1 << 100)
        with self.assertRaises(TypeError):
            _new_hash(AlgorithmId.SHA512).digest(64)


if __name__ == '__main__':
    unittest.main()
