"""Cost preflight transport and counter capabilities, without native execution."""
import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import rust_native_cost_check as checker


class CostPreflightTests(unittest.TestCase):
    def test_observation_capabilities_and_canonical_counter_rows(self):
        row={'algorithm':1,'domain':2,'calls':3,'input_bytes':4,'output_bytes':5}
        native={'counts':[row],'physical_counts':[row]}
        checker.validate_counters(native,'B','observe_hash_bytes')
        checker.validate_counters({'counts':[row],'physical_counts':None},'C','observe_hash_bytes')
        checker.validate_counters({'counts':None,'physical_counts':None},'B','hash_bytes')
        invalid=[]
        for field in ('counts','physical_counts'):
            value=copy.deepcopy(native);del value[field];invalid.append((value,'B','observe_hash_bytes'))
        invalid.extend([(native,'C','observe_hash_bytes'),(native,'B','hash_bytes'),
            ({'counts':[],'physical_counts':[]},'B','observe_hash_bytes')])
        for name,value in [('calls',False),('domain',65536),('calls',0),('input_bytes',-1)]:
            modified=copy.deepcopy(native);modified['counts'][0][name]=value
            invalid.append((modified,'B','observe_hash_bytes'))
        duplicate=copy.deepcopy(native);duplicate['counts']*=2
        invalid.append((duplicate,'B','observe_hash_bytes'))
        for value,client,operation in invalid:
            with self.subTest(value=value,client=client,operation=operation),self.assertRaises(ValueError):
                checker.validate_counters(value,client,operation)

    def test_duplicate_json_response_key_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'duplicate'):
            json.loads('{"lot":1,"lot":2}',object_pairs_hook=checker.unique_object)

    def test_first_native_disagreement_preserves_both_complete_streams(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);bundle=root/'bundle';bundle.mkdir()
            for name in ('libsigma.so','sigma-worker','client-B','client-C'):
                (bundle/name).write_bytes(name.encode())
            (bundle/'manifest.json').write_text(json.dumps({'files':{
                name:checker.sha256(bundle/name) for name in ('libsigma.so','sigma-worker')}}))
            outgoing=b'{"client":"B","operation":"incorrect"}\n'
            errors=b'first line\nlast diagnostic line\n'
            original_run=subprocess.run
            clients={'B':bundle/'client-B','C':bundle/'client-C'}
            def execute(arguments,**kwargs):
                if arguments[0] not in tuple(map(str,clients.values())):
                    return original_run(arguments,**kwargs)
                kwargs['stdout'].write(outgoing);kwargs['stderr'].write(errors)
                return subprocess.CompletedProcess(arguments,0)
            with patch.object(checker.subprocess,'run',side_effect=execute):
                with self.assertRaisesRegex(ValueError,'functional cost result differs'):
                    checker.run(clients,bundle,root/'run')
            run=root/'run'
            self.assertEqual((run/'responses/000.stdout').read_bytes(),outgoing)
            self.assertEqual((run/'responses/000.stderr').read_bytes(),errors)
            diagnostic=json.loads((run/'first-diagnostic.json').read_text())
            self.assertEqual(diagnostic['case_id'],'B/kat/0321/hash_bytes')
            self.assertEqual(diagnostic['response_index'],0)
            self.assertEqual(diagnostic['difference']['field'],'operation')
            self.assertEqual(len((run/'results.jsonl').read_text().splitlines()),1)

    def test_wire_disagreement_records_first_byte_and_lengths(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);bundle=root/'bundle';bundle.mkdir()
            for name in ('libsigma.so','sigma-worker','client-B','client-C'):
                (bundle/name).write_bytes(name.encode())
            (bundle/'manifest.json').write_text(json.dumps({'files':{
                name:checker.sha256(bundle/name)['sha256'] for name in ('libsigma.so','sigma-worker')}}))
            response={'client':'B','operation':'hash_bytes','backend_requested':'serial',
                'backend_used':'serial','lot':1,'wire_hex':'00','verdict':True}
            clients={'B':bundle/'client-B','C':bundle/'client-C'}
            original_run=subprocess.run
            def execute(arguments,**kwargs):
                if arguments[0] not in tuple(map(str,clients.values())):
                    return original_run(arguments,**kwargs)
                kwargs['stdout'].write(json.dumps(response).encode())
                kwargs['stderr'].write(b'complete original diagnostic\n')
                return subprocess.CompletedProcess(arguments,0)
            with patch.object(checker.subprocess,'run',side_effect=execute):
                with self.assertRaisesRegex(ValueError,'functional cost result differs'):
                    checker.run(clients,bundle,root/'run')
            diagnostic=json.loads((root/'run/first-diagnostic.json').read_text())
            difference=diagnostic['difference']
            self.assertEqual(difference['field'],'wire_hex')
            self.assertEqual(difference['offset'],0)
            self.assertEqual(difference['actual_length'],1)
            self.assertGreater(difference['expected_length'],1)
            self.assertEqual(difference['actual_hex'],'00')
            self.assertTrue(difference['expected_hex'])
            self.assertEqual((root/'run/responses/000.stderr').read_bytes(),b'complete original diagnostic\n')


if __name__=='__main__':unittest.main()
