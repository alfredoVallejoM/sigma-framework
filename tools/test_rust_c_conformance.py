import unittest

from tools.rust_c_conformance import field_difference, parse_response


class CTransportTests(unittest.TestCase):
    def test_first_disagreement_preserves_offset_and_lengths(self):
        key = (7, 3, 0)
        for actual, offset in [(b"abX", 2), (b"ab", 2), (b"abcd", 3)]:
            difference = field_difference({key: b"abc"}, {key: actual})
            self.assertEqual(difference['offset'], offset)
            self.assertEqual(difference['actual_length'], len(actual))
        self.assertEqual(field_difference({key: b"abc"}, {key: b"abc"}), None)

    def test_duplicates_missing_metadata_and_malformed_fields_are_rejected(self):
        for raw in [b"1 0 0 aa\n", b"info 1 2 3 4 0\ninfo 1 2 3 4 0\n",
                    b"info 1 2 3 4 0\n1 0 0 aa\n1 0 0 aa\n",
                    b"info 1 2 3 4 0\n1 0 0 AA\n", b"info 1 2 3 4 0\n1 0 00\n"]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_response(raw)

    def test_empty_fields_and_direct_hash_are_unambiguous(self):
        info, direct, fields = parse_response(b"direct aa\ninfo 1 2 3 4 0\n1 0 0 aa\n2 0 0 \n")
        self.assertEqual(info, (1, 2, 3, 4, 0))
        self.assertEqual(direct, b"\xaa")
        self.assertEqual(fields, {(1, 0, 0): b"\xaa", (2, 0, 0): b""})


if __name__ == "__main__":
    unittest.main()
