# Functional consumer integration

`python-consumer-classification.json` authenticates the seven experimental
consumers, the two codec-fuzz entry points, and the embedded packaging client
against the sealed original inventory. Their source bytes remain unchanged.
AST discovery finds 55 import rows, including imports nested in functions and
the two imports embedded in `scripts/validate_project.py`. The current ten
files contain no discovered literal dynamic Sigma imports or unresolved
computed import calls. That observation does not prove arbitrary dynamic
attribute or monkeypatch coverage.

`tools/rust_python_consumers.py` resolves those Sigma dependencies in isolated
installed original/native packages on the same Python version. It requires the
original package's 38 module hashes to match the freeze, compares imported
symbol kinds and types, verifies the candidate's installed Sigma bytes against
the audited wheel, and records the native library identity, ABI, requested and
actual backend. The subprocess runs from an empty directory with the checkout
excluded from `sys.path` and an empty runtime PATH.

The functional portion reuses two existing tests: the three original complete
KATs and their canonical continuation helpers in `test_low_level_native.py`,
and the frozen typed values/codecs in `test_values.py`. It requires nonzero
physical provider counts from the native engine. It does not duplicate the
canonical engine or generate expectations from the candidate.

```console
python3 -B tools/rust_python_consumers.py \
  --python /path/py310-native/bin/python \
  --reference-python /path/py310-base/bin/python \
  --wheel /path/sigma_framework-3.0.0a1-py3-none-linux_x86_64.whl \
  --stage /path/prepared-stage --output /path/fresh-consumer-run
```

Study modules and entry points are not executed. Job expansion, acquisition,
fuzz campaigns, performance studies, attack controls, and hardness work are
outside this harness. Its receipt establishes the declared import/type/fixture
integration only and makes no formal whole-phase acceptance claim. Linux
x86_64 is the only host considered here; other host results remain pending.

The three scanner tests deliberately include raising code in a source and an
embedded string, ensuring discovery parses rather than executes them:

```console
python3 -B -m unittest tools.test_rust_python_consumers -v
```
