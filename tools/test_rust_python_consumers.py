"""Static discovery does not execute consumer modules or embedded programs."""
import unittest

from tools.rust_python_consumers import consumers, normalized, scan_source


class ConsumerImports(unittest.TestCase):
    def test_scanner_keeps_nested_aliases_and_embedded_program_imports(self):
        source = '''
import sigma.api as api
def unused():
    from sigma.binding import PreparedBinding as Prepared
program = "from sigma import Context, Suite\\nraise RuntimeError('must never execute')"
raise RuntimeError('must never execute')
'''
        result = scan_source(source)
        self.assertEqual(normalized(result['static_imports']), [
            ('sigma.api',()),('sigma.binding',('PreparedBinding',))])
        self.assertEqual(normalized(result['parseable_embedded_string_imports']), [
            ('sigma',('Context','Suite'))])

    def test_literal_and_computed_dynamic_imports_are_distinct(self):
        result = scan_source('''
importlib.import_module('sigma.rounds.trajectory')
__import__('sigma.binding')
importlib.import_module(computed_name)
''')
        self.assertEqual(result['literal_dynamic_modules'], ['sigma.rounds.trajectory','sigma.binding'])
        self.assertEqual(result['unresolved_dynamic_calls'], [{'line':4,'function':'import_module'}])

    def test_frozen_sources_are_authenticated_without_importing_them(self):
        rows,requests=consumers()
        self.assertEqual(sum(row['file'].startswith('experiments/') for row in rows),7)
        self.assertEqual(sum(row['file'].startswith('scripts/') for row in rows),3)
        self.assertTrue(any(row['module']=='sigma.rounds.trajectory'
                            and '_history_deep_transition' in row['names'] for row in requests))
        self.assertTrue(any(row['scope']=='parseable_embedded_string_imports' for row in requests))


if __name__ == '__main__':
    unittest.main()
