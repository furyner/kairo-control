"""Pure candidate-test selection from caller-provided static graph metadata.

No filesystem access, source indexing, execution, MCP registration or test
discovery. A partial graph, unknown change, nonrelative import or incomplete
test inventory must not be used to skip tests.
"""
from .ts_dependencies import build_graph, source_path

MAX_CHANGES = 32
MAX_TESTS = 10000
OUTPUT_LIMIT = 300


def select_test_candidates(data, changed, tests, *, inventory_complete=False):
    """Return review candidates, never an assertion that other tests are safe."""
    if type(inventory_complete) is not bool:
        raise ValueError("Invalid inventory completeness flag")
    if not isinstance(changed, (list, tuple)) or not 1 <= len(changed) <= MAX_CHANGES:
        raise ValueError("Supply 1 to 32 changed paths")
    if not isinstance(tests, (list, tuple)) or len(tests) > MAX_TESTS:
        raise ValueError("Invalid test inventory")
    changed = sorted({source_path(p) for p in changed})
    tests = sorted({source_path(p) for p in tests})
    known = {source_path(p) for p in [*data["graph_paths"], *data.get("asset_paths", [])]}
    reasons = set()
    affected = set(changed)
    if not inventory_complete:
        reasons.add("inventory_not_confirmed")
    if not set(tests) <= known:
        reasons.add("tests_missing_from_graph")
    r = build_graph(data, limit=OUTPUT_LIMIT, _changed_paths=changed)
    if r["_missing_changes"]:
        reasons.add("changed_path_missing")
    if r["graph_partial"]:
        reasons.add("partial_graph")
    if r["import_occurrences"].get("outside_root"):
        reasons.add("outside_root_imports_not_resolved")
    if r["import_occurrences"].get("nonrelative"):
        reasons.add("nonrelative_imports_not_resolved")
    affected.update(r["_affected_paths"])
    candidates = sorted(set(tests) & affected)
    if len(candidates) > OUTPUT_LIMIT:
        reasons.add("candidate_output_truncated")
    return {
        "recommendation": "run_all" if reasons else "review_candidates",
        "candidate_count": len(candidates),
        "candidates": candidates[:OUTPUT_LIMIT],
        "candidates_truncated": len(candidates) > OUTPUT_LIMIT,
        "test_inventory_count": len(tests),
        "fallback_reasons": sorted(reasons),
        "note": "Static import-based review only. No test execution or safety guarantee for skipping other tests.",
    }
