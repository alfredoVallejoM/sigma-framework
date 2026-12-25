# Runtime interface comparison

`tools/rust_python_signatures.py` imports the installed package in isolated
Python and uses the exact introspection program from `tools.rust_freeze.SNAPSHOT`.
It requires each original function, class, and own class method, with its exact
runtime signature and defaults, and each original module's exact `__all__`.
New private implementation members are reported but do not replace original
entries. Ported Python files intentionally have different bytes; their SHA256
values are provenance, not an equality requirement for the candidate.

The immutable Python 3.12 freeze remains the inventory of 38 modules and 648
entries. Its complete comparison is always preserved in
`frozen_312_comparison`. CPython generates some Enum and Protocol methods with
different runtime signatures across interpreter versions. For a cross-version
check, `--reference-python` loads the original package on the same interpreter
version as the candidate. Every one of its 38 module files must have the frozen
original file name and SHA256, its package must import from its isolated
interpreter prefix, and interpreter implementation, three-component version,
and cache tag must match the candidate. The original source-byte check occurs
before that baseline can pass. The report retains the baseline snapshot and
the full drift from the 3.12 freeze in `reference.frozen_312_to_reference`.

No generated signature, annotation, default, or enum is rewritten. The only
normalization is the original freeze's removal of the process address from the
stateless SerialDeepBranchBackend default. An unauthenticated baseline or
interpreter mismatch fails the check.

Example, using separate original and native isolated environments:

```console
python3 -B tools/rust_python_signatures.py \
  --installed-python /path/py310-native/bin/python \
  --reference-python /path/py310-base/bin/python \
  --output /path/new-preserved-report.json
```

Existing output files are never overwritten. `--snapshot` can replay an
already preserved runtime snapshot; it makes no new installed acceptance
claim. `--stage-root` is an explicit staging diagnostic and also makes no
installed acceptance claim. Failed imports are recorded per module so an
early import failure cannot hide later missing entries. A successful interface
comparison alone does not establish native-engine or whole-library acceptance.

Six standard-library tests exercise changed candidate bytes, additional
implementation members, missing modules/functions/methods, exact defaults and
annotations, `__all__` presence/order, and original-baseline authentication:

```console
python3 -B -m unittest tools.test_rust_python_signatures -v
```
