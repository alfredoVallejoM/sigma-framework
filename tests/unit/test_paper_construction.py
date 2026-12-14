"""Research continuations reuse the canonical core and cannot mint forced digests."""

import pytest

from experiments.construction import MODES, continue_prepared, prepare
from experiments.seeds import paper_context
from sigma import Suite, hash_bytes
from sigma.binding import HistoryCommitment
from sigma.instrumentation import count_primitives
from sigma.rounds.control import CancellationToken, EvaluationCancelled
from sigma.sources import BytesSource
from sigma.spec.ids import DomainId


@pytest.mark.parametrize("suite", tuple(Suite))
def test_prepared_continuation_matches_public_digest(suite):
    context = paper_context(suite, bytes(range(32)))
    data = b"research continuation fixture"
    preparation = prepare(context, BytesSource(data))
    result = continue_prepared(preparation, BytesSource(data), retain_trace=True)
    assert result["canonical"] is True
    assert result["wire"] == hash_bytes(data, context).to_bytes()
    assert len(result["states"]) == result["t"] + result["k"]
    assert result["window"] == result["states"][result["t"] :]


@pytest.mark.parametrize("suite", tuple(Suite))
def test_forced_controls_keep_init_and_exclude_history_updates(suite):
    context = paper_context(suite, b"c" * 32)
    source = BytesSource(b"paired treatment")
    preparation = prepare(context, source)
    traces = {}
    for mode in MODES:
        with count_primitives() as counters:
            traces[mode] = continue_prepared(
                preparation, source, forced=(4, 2), mode=mode, retain_trace=True
            )
        assert traces[mode]["wire"] is None
        assert traces[mode]["canonical"] is False
        assert len(traces[mode]["window"]) == 2
        steps = sum(item.calls for item in counters.counts if item.domain is DomainId.HISTORY_STEP)
        assert steps == (5 if mode == "HistoryAdaptive" else 0)
        if mode == "BindingFixed":
            assert not any(item.domain is DomainId.HISTORY_LAYOUT_ROUND for item in counters.counts)
    assert len({trace["states"][0] for trace in traces.values()}) == 1
    frozen = [HistoryCommitment.from_bytes(raw) for raw in traces["HistoryFixed"]["histories"]]
    assert [history.round_index for history in frozen] == list(range(6))
    assert len({history.digest for history in frozen}) == 1
    assert traces["HistoryAdaptive"]["states"] != traces["HistoryFixed"]["states"]
    assert traces["BindingFixed"]["states"] != traces["HistoryFixed"]["states"]


def test_source_identity_and_cancellation_remain_checked():
    context = paper_context(Suite.WIDE, b"c" * 32)
    preparation = prepare(context, BytesSource(b"original"))
    with pytest.raises(ValueError, match="source content"):
        continue_prepared(preparation, BytesSource(b"modified"))
    token = CancellationToken()
    token.cancel()
    with pytest.raises(EvaluationCancelled):
        continue_prepared(preparation, BytesSource(b"original"), cancellation=token)
    with pytest.raises(ValueError):
        continue_prepared(preparation, BytesSource(b"original"), forced=(33, 2))
