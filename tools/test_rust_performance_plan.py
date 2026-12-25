"""The engineering matrix preserves counts, pairing and balanced client order."""
from collections import Counter
import unittest

from tools.rust_performance_plan import CLIENTS, expand


class CostMatrixTests(unittest.TestCase):
    def test_exact_protocol_counts_and_unique_blocks(self):
        plan = expand()
        cells = {cell['cell_id']: cell for cell in plan['cells']}
        self.assertEqual(len(cells), 74)
        self.assertEqual(len({block['block_id'] for block in plan['blocks']}), 1030)
        self.assertEqual(Counter(cells[block['cell_id']]['work'] for block in plan['blocks']),
            dict(P1=240, P5=45, P6=60, P7=240, P8=400, file=45))
        self.assertEqual(expand(), plan)
        self.assertFalse(plan['executed'])

    def test_pairing_balance_and_shared_inputs(self):
        plan = expand()
        cells = {cell['cell_id']: cell for cell in plan['cells']}
        inputs = {block['case_id'] for block in plan['blocks']
            if cells[block['cell_id']]['work'] == 'P1'}
        orders = {}
        for block in plan['blocks']:
            self.assertCountEqual(block['clients'], CLIENTS)
            if cells[block['cell_id']]['work'] in ('P7', 'P8'):
                self.assertIn(block['case_id'], inputs)
            orders.setdefault(block['cell_id'], []).append(block['clients'])
        for order in orders.values():
            for position in range(4):
                counts = Counter(clients[position] for clients in order)
                self.assertLessEqual(max(counts.values()) - min(counts.values()), 1)


if __name__ == '__main__':
    unittest.main()
