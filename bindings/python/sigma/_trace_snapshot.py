"""Pack saved public trace fields for the native auditor; create no result owner."""

from sigma import _native as n, _values
from sigma.binding import PreparedBinding


def validate(evaluation, profile=None):
    from sigma.rounds.trajectory import _require_history_context
    _require_history_context(evaluation.context, profile)
    if not isinstance(evaluation.prepared, PreparedBinding):
        raise TypeError("prepared must be PreparedBinding")

    keepalive = []

    def blob(value):
        buffer = n.byte_input(value)
        keepalive.append(buffer)
        return n.BytesArg(n.C.cast(buffer, n.P(n.U8)), len(value))

    def blobs(values):
        # The original auditor requires saved sequences with a defined length.
        len(values)
        array = (n.BytesArg * len(values))(*(blob(value) for value in values))
        keepalive.append(array)
        return array

    layouts = blobs(tuple(_values.fresh_encode(value) for value in evaluation.round_layouts))
    histories = blobs(tuple(_values.fresh_encode(value) for value in evaluation.histories))
    states = blobs(evaluation.states)
    branch_values = () if profile is None else getattr(evaluation, "branch_outputs", ())
    groups = tuple(blobs(values) for values in branch_values)
    branches = (n.BranchGroupArg * len(groups))(*(n.BranchGroupArg(values, len(values)) for values in groups))
    keepalive.append(branches)
    value = n.TraceSnapshotArg(
        blob(_values.fresh_encode(evaluation.context)), blob(_values.fresh_encode(evaluation.prepared.binding)),
        blob(evaluation.prepared.source_sha256), blob(_values.fresh_encode(evaluation.parameters)),
        blob(_values.fresh_encode(evaluation.init_layout)), blob(_values.fresh_encode(evaluation.header)),
        blob(_values.fresh_encode(evaluation.window)), layouts, len(layouts), histories, len(histories),
        states, len(states), branches, len(branches),
    )
    n.call("sigma_py_v1_trace_audit", 0 if profile is None else int(profile), n.C.byref(value))
