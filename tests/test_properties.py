import sys
from pathlib import Path
from hypothesis import given, settings, strategies as st

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bridge"))
import qbt


HASH_ST = st.text(alphabet="0123456789abcdef", min_size=40, max_size=40)
STATE_ST = st.sampled_from(list(qbt.KINDS.keys()) + ["unknown", "customState"])

TORRENT_ST = st.fixed_dictionaries({
    "hash": HASH_ST,
    "name": st.text(min_size=0, max_size=40),
    "state": STATE_ST,
    "progress": st.one_of(st.floats(min_value=-0.5, max_value=1.5, allow_nan=False, allow_infinity=False), st.sampled_from([float("nan"), float("inf")])),
    "dlspeed": st.integers(min_value=-10, max_value=10**8),
    "upspeed": st.integers(min_value=-10, max_value=10**8),
    "eta": st.integers(min_value=-10, max_value=10**7),
    "size": st.integers(min_value=0, max_value=10**11),
    "amount_left": st.integers(min_value=0, max_value=10**11),
    "ratio": st.floats(min_value=0, max_value=100, allow_nan=False, allow_infinity=False),
    "num_seeds": st.integers(min_value=0, max_value=1000),
    "num_leechs": st.integers(min_value=0, max_value=1000),
    "added_on": st.integers(min_value=0, max_value=2 * 10**9),
    "completion_on": st.integers(min_value=1_700_000_000, max_value=1_700_002_000),
})


@settings(max_examples=80)
@given(st.lists(TORRENT_ST, min_size=0, max_size=220))
def test_summarize_top_k_matches_full_sort_oracle(raw_list):
    now = 1_700_001_000
    counts, top, done = qbt.summarize(raw_list, now)

    # Full-sort oracle
    shaped = [t for t in (qbt.shape(r) for r in raw_list) if t]
    shaped.sort(key=qbt.order)
    assert top == shaped[:qbt.LIST_MAX]
    assert counts["total"] == len(shaped)
    assert counts["incomplete"] == sum(1 for t in shaped if t["progress"] < 1 and t["kind"] != "done")
    assert counts["active"] == sum(1 for t in shaped if t["dl"] > 0 or t["up"] > 0)
    assert len(done) <= qbt.DONE_MAX
    assert all(done[i]["completed"] >= done[i + 1]["completed"] for i in range(len(done) - 1))


def test_stopped_up_with_partial_progress_not_counted_incomplete():
    """Regression for Z3 counterexample: stoppedUP (kind='done') with progress < 1."""
    raw = [{"hash": "a" * 40, "state": "stoppedUP", "progress": 0.99, "name": "partial-done"}]
    counts, top, _ = qbt.summarize(raw, 1_700_000_000)
    assert top[0]["kind"] == "done"
    assert counts["incomplete"] == 0


@given(st.text(min_size=0, max_size=120), st.integers(min_value=1, max_value=60))
def test_clean_removes_markup_and_controls(text, limit):
    out = qbt.clean(text, limit)
    assert len(out) <= limit
    for bad in ("<", ">", "&", "\x00", "\n", "\r"):
        assert bad not in out
