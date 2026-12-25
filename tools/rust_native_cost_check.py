"""Functional preflight of real B/C cost paths; not a pilot or speed estimate."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess

from conformance.driver import canonical
from conformance.native import sha256
from tools.rust_ffi_client_fixtures import prepare
from tools.rust_wrapper_conformance import negative_fixtures

ROOT = Path(__file__).resolve().parents[1]
OPERATIONS = ('hash_bytes','hash_reader','incremental','structure_from_wire','verify_from_wire','hash_file_snapshot')
MISSING = ('aggregate_rss_bytes','allocations','copies','source_bytes','internal_bytes',
    'source_replays','spool_bytes','aggregate_temporary_bytes')
METRICS = ('elapsed_ns','own_cpu_ns','child_cpu_ns','rss_bytes','child_rss_bytes')


def unique_object(items):
    values = {}
    for key,value in items:
        if key in values: raise ValueError('duplicate cost response key')
        values[key]=value
    return values


def validate_counters(value, client, operation):
    for field in ('counts','physical_counts'):
        if field not in value:raise ValueError('counter capability field is missing')
        rows=value[field]
        available=operation=='observe_hash_bytes' and (field=='counts' or client=='B')
        if not available:
            if rows is not None:raise ValueError('unavailable or disabled counter must be null')
            continue
        if not isinstance(rows,list) or not rows:raise ValueError('enabled counters must contain real rows')
        keys=[]
        for row in rows:
            if not isinstance(row,dict) or set(row)!={'algorithm','domain','calls','input_bytes','output_bytes'}:
                raise ValueError('invalid counter row fields')
            if any(type(number) is not int or not 0<=number<(1<<64) for number in row.values()):
                raise ValueError('invalid counter row number')
            if row['algorithm']>65535 or row['domain']>65535 or row['calls']==0:
                raise ValueError('invalid counter identity or empty provider call')
            keys.append((row['algorithm'],row['domain']))
        if keys!=sorted(set(keys)):raise ValueError('counter rows must have unique canonical order')


def run(clients,bundle,destination):
    destination=Path(destination).resolve();destination.mkdir(parents=True,exist_ok=False)
    bundle=Path(bundle).resolve();manifest=json.loads((bundle/'manifest.json').read_text())
    clients={name:Path(path).resolve() for name,path in clients.items()}
    if set(clients)!={'B','C'}:raise ValueError('both native cost clients are required')
    identity={str(Path(__file__)):sha256(Path(__file__)),str(bundle/'manifest.json'):sha256(bundle/'manifest.json')}
    for client,binary in clients.items():
        identity[str(binary)]=sha256(binary)
        for name in ('libsigma.so','sigma-worker'):
            path=binary.parent/name
            recorded=manifest['files'][name]
            actual=sha256(path)
            if (actual!=recorded if isinstance(recorded,dict) else actual['sha256']!=recorded):
                raise ValueError('installed cost library/worker differs from preserved bundle')
            identity[str(path)]=sha256(path)
    for name in ('benchmarks/native/rust_client.rs','benchmarks/native/c_client.c',
            'benchmarks/native/protocol.md','crates/sigma-core/examples/native_cost.rs'):
        identity[str(ROOT/name)]=sha256(ROOT/name)
    cases=prepare(destination/'kat')
    empty=destination/'empty';empty.mkdir()
    raw=destination/'responses';raw.mkdir()
    commands=[];current='setup';difference=None
    with (destination/'results.jsonl').open('x') as output:
        def command(client,case_id,args,expected_wire=None,expected_verdict=True,reject=False):
            nonlocal current,difference
            current=client+'/'+case_id;difference=None
            inputs={str(Path(value)):sha256(Path(value)) for value in args[1:4] if value!='-'}
            argv=[str(clients[client]),*map(str,args)]
            index=len(commands);stdout,stderr=raw/f'{index:03d}.stdout',raw/f'{index:03d}.stderr'
            with stdout.open('xb') as outgoing,stderr.open('xb') as errors:
                process=subprocess.run(argv,cwd=empty,env={'PATH':'','LANG':'C'},stdout=outgoing,stderr=errors)
            row={'case_id':current,'command':argv,'status':process.returncode,
                'stdout':sha256(stdout),'stderr':sha256(stderr),'inputs':inputs,
                'scope':'preliminary functional validation, not pilot/final acquisition'}
            commands.append(row);output.write(canonical(row)+'\n');output.flush()
            if inputs!={name:sha256(Path(name)) for name in inputs}:raise ValueError('cost client changed borrowed input')
            if reject:
                if process.returncode==0 or stdout.stat().st_size!=0 or ('native-cost '+client+':').encode() not in stderr.read_bytes():
                    raise ValueError('cost client did not reject invalid input through its own error path')
                return
            if process.returncode:raise ValueError('functional cost operation failed; complete output preserved')
            if stdout.stat().st_size>1<<20:raise ValueError('cost response exceeded bounded transport')
            observed=json.loads(stdout.read_text(),object_pairs_hook=unique_object)
            wanted={'client':client,'operation':args[0],'backend_requested':args[4],
                'backend_used':args[4],'lot':int(args[5]),'wire_hex':None if expected_wire is None else expected_wire.hex(),
                'verdict':expected_verdict}
            for name,value in wanted.items():
                if observed.get(name)!=value or (name=='verdict' and type(observed[name]) is not bool):
                    actual=observed.get(name)
                    difference={'field':name,'expected':value,'actual':actual}
                    if name=='wire_hex' and isinstance(actual,str) and expected_wire is not None:
                        try:
                            wire=bytes.fromhex(actual);offset=next((i for i,(left,right) in enumerate(zip(expected_wire,wire)) if left!=right),min(len(expected_wire),len(wire)))
                            difference={'field':name,'offset':offset,'expected_length':len(expected_wire),'actual_length':len(wire),
                                'expected_hex':expected_wire[offset:offset+32].hex(),'actual_hex':wire[offset:offset+32].hex()}
                        except ValueError:pass
                    raise ValueError('functional cost result differs')
            if any(type(observed.get(name)) is not int or observed[name]<0 for name in METRICS):
                raise ValueError('real cost collector did not produce nonnegative integer metrics')
            if any(name not in observed or observed[name] is not None for name in MISSING):
                raise ValueError('unmeasured counter was not declared null')
            if observed.get('rss_method')!='Linux getrusage ru_maxrss KiB; process-lifetime peaks, including warmups':
                raise ValueError('cost RSS method differs')
            validate_counters(observed,client,args[0])
            if args[4].startswith('processes') and observed['child_cpu_ns']<=0:
                raise ValueError('process backend did not report actual waited-child CPU')
            return observed
        try:
            for suite in ('0321','0323','0324'):
                folder=destination/'kat'/suite;context,message,evidence=(str(folder/(name+'.bin')) for name in ('context','message','digest'))
                wire=(folder/'digest.bin').read_bytes()
                counts={}
                for client in clients:
                    for operation in OPERATIONS:
                        verification=operation in ('structure_from_wire','verify_from_wire')
                        args=[operation,context,message,evidence if verification else '-','serial','1',
                            '4096' if operation=='incremental' else '0']
                        command(client,f'kat/{suite}/{operation}',args,None if verification else wire)
                    command(client,f'kat/{suite}/incremental-1048576',
                        ['incremental',context,message,'-','serial','1','1048576'],wire)
                    observed=command(client,f'kat/{suite}/observe_hash_bytes',
                        ['observe_hash_bytes',context,message,'-','serial','1','0'],wire)
                    counts[client]=observed['counts']
                    if len(counts)==2 and counts['B']!=counts['C']:
                        difference={'field':'counts','B':counts['B'],'C':counts['C']}
                        raise ValueError('native direct and public ABI compatible counters differ')
                    if suite!='0321':
                        for backend in ('threads2','threads4','processes2','processes4'):
                            command(client,f'kat/{suite}/{backend}',
                                ['hash_bytes',context,message,'-',backend,'1','0'],wire)
            _,negatives=negative_fixtures()
            for fixture in negatives:
                label=f"{fixture['suite']:04x}";folder=destination/'negative'/label;folder.mkdir(parents=True)
                _,message,wire,context=next(row for row in fixture['full'] if row[0].endswith('/message'))
                for name,data in (('message',message),('digest',wire),('context',context)):
                    (folder/(name+'.bin')).write_bytes(data)
                for client in clients:
                    command(client,f'original-negative/{label}/message',['verify_from_wire',str(folder/'context.bin'),
                        str(folder/'message.bin'),str(folder/'digest.bin'),'serial','1','0'],expected_verdict=False)
            folder=destination/'kat/0321';context,message,evidence=(str(folder/(name+'.bin')) for name in ('context','message','digest'))
            invalid=destination/'invalid-wire';invalid.write_bytes((folder/'digest.bin').read_bytes()[:-1])
            for client in clients:
                for name,args in [
                    ('lot-zero',['hash_bytes',context,message,'-','serial','0','0']),
                    ('lot-large',['hash_bytes',context,message,'-','serial','8193','0']),
                    ('reader-lot',['hash_reader',context,message,'-','serial','2','0']),
                    ('observe-lot',['observe_hash_bytes',context,message,'-','serial','2','0']),
                    ('incremental-chunk',['incremental',context,message,'-','serial','1','0']),
                    ('nonincremental-chunk',['hash_bytes',context,message,'-','serial','1','4096']),
                    ('backend',['hash_bytes',context,message,'-','missing','1','0']),
                    ('wire-missing',['verify_from_wire',context,message,'-','serial','1','0']),
                    ('wire-malformed',['structure_from_wire',context,message,str(invalid),'serial','1','0']),
                ]:command(client,'rejection/'+name,args,reject=True)
            if any(sha256(Path(name))!=value for name,value in identity.items()):raise ValueError('cost preflight custody changed')
            receipt={'schema':'sigma-native-cost-functional-preflight-v1','status':'ok','identity':identity,
                'commands':len(commands),'client_commands':{client:sum(row['case_id'].startswith(client+'/') for row in commands) for client in clients},
                'original_kat_manifest':sha256(destination/'kat/manifest.json'),'results':sha256(destination/'results.jsonl'),
                'warmups_per_successful_call':2,'lot':1,'measured_for_functional_validation_only':True,
                'pilot_acquisition':False,'confirmation_acquisition':False,'performance_conclusions':False,
                'scope':'Real normal client path: three original KATs/six ordinary operations, a separate observed byte hash, both incremental chunks, all applicable parallel backends, original negative verification, argument/wire failures. Compatible diagnostic counters agree across B/C; comparison with historical Python belongs to the outer observation phase. Resource fields checked for shape/method, not interpreted as cost evidence.'}
            (destination/'receipt.json').write_text(canonical(receipt)+'\n');return receipt
        except Exception as error:
            (destination/'first-diagnostic.json').write_text(canonical({'case_id':current,'response_index':len(commands)-1,
                'error':str(error),'difference':difference})+'\n');raise


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rust',type=Path,required=True);parser.add_argument('--c',type=Path,required=True)
    parser.add_argument('--bundle',type=Path,required=True);parser.add_argument('--run',type=Path,required=True)
    args=parser.parse_args();value=run({'B':args.rust,'C':args.c},args.bundle,args.run)
    print(canonical({name:value[name] for name in ('status','commands','client_commands','pilot_acquisition','confirmation_acquisition')}))
