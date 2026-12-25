# Private Python evaluation ABI 1.0

The public 43-symbol ABI is unchanged.

```c
sigma_status sigma_py_v1_hasher_new(const sigma_context*,
    const sigma_options*, sigma_hasher**);
sigma_status sigma_py_v1_evaluate(const sigma_context*, sigma_source*,
    const sigma_options*, const sigma_cancel*, sigma_result**);
```

The first constructor owns independent context/options/backend clones, as the
public Hasher constructor does. It defers the Wide/backend compatibility guard
until the core evaluates a checkpoint or finalization. A failed checkpoint
preserves the prefix; a failed finalization consumes it. This matches the
original Python constructor/evaluation boundary.

The second entry point evaluates an existing public bytes/replay/reader/file
source with the Python result-construction view. It defers the Wide/backend
guard to actual evaluation so reader capture and file construction retain the
original Python consumption order. Public C evaluate keeps its earlier guard.
Both paths use the same core source, cancellation, and native backend code.

`observed_for_python` retains the typed evaluation and constructs its result
Digest early only for immutable ownership. Compatibility observations for that
anticipatory construction are suppressed; physical work remains counted. A
subsequent public Python digest_from_evaluation validates exactly when requested.
C incremental checkpoint/finalize already request a Digest, so their normal
result projection is returned without another Digest constructor or parse.

Coordinated release batch bridge-invocation-tests-2.log passed the initial two
regressions for delayed Hasher rejection and reader capture/cancellation. The
source-with-canonical regression and eager file snapshot await the next batch.
