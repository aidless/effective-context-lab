"""scripts/plot_results.py 的数据装载：分两批跑完的任务不许丢掉先跑的那批格子.

2026-12-04 五问第 3 条实测：`load_latest("data/variable-tracking-*.json")` 取
`sorted(glob)[-1]`，而 `variable-tracking-1m-20261101-215955.json` 在字典序里排在
`variable-tracking-20261101-200943.json` 之前 → 选中的是只有 22 格（缺 1M 三格）的旧文件，
1M 行在热力图上是一片空白，配套的 3 格文件永远不会被读。

RED 断言：把 `load_merged` 换回 `load_latest` 语义（只读最后一个文件）时，
test_variable_tracking_grid_is_complete 与 test_merged_later_file_wins 都必须失败。
"""
import importlib.util
import json
import pathlib

REPO = pathlib.Path(__file__).resolve().parents[1]


def _load_module():
    path = REPO / "scripts" / "plot_results.py"
    spec = importlib.util.spec_from_file_location("plot_results", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


plot = _load_module()


def _write(tmp_path, name, rows, model="m"):
    p = tmp_path / name
    p.write_text(json.dumps({"model": model, "results": rows}))
    return p


def _row(seq, pf, score, latency=1.0):
    return {"seq_len": seq, "position_frac": pf, "score": score,
            "prediction": "x", "prompt_tokens": seq, "latency_ms": latency}


def test_merged_dedupes_and_later_file_wins(tmp_path):
    _write(tmp_path, "task-20260101-000000.json",
           [_row(4096, 0.0, 0.0), _row(4096, 0.5, 0.0), _row(131072, 0.0, 0.0)])
    _write(tmp_path, "task-20260102-000000.json",
           [_row(4096, 0.5, 1.0), _row(1048576, 0.0, 1.0)])
    merged = plot.load_merged(str(tmp_path / "task-*.json"))
    cells = {(r["seq_len"], r["position_frac"]): r["score"] for r in merged["results"]}
    assert len(cells) == 4                      # 3 + 2 - 1 重复
    assert cells[(4096, 0.5)] == 1.0            # 后文件覆盖前文件
    assert cells[(131072, 0.0)] == 0.0          # 先跑的那批没有被丢掉
    assert cells[(1048576, 0.0)] == 1.0


def test_missing_pattern_returns_none(tmp_path):
    assert plot.load_merged(str(tmp_path / "nope-*.json")) is None


def test_variable_tracking_grid_is_complete():
    """易变量追踪跨两个文件共 25 格，合并后 5×5 网格不许有空洞。"""
    d = plot.load_merged(str(REPO / "data" / "variable-tracking-*.json"))
    assert d is not None
    have = {(r["seq_len"], round(r["position_frac"], 9)) for r in d["results"]}
    seqs = [4096, 65536, 262144, 524288, 1000000]
    pfs = [0.0, 0.25, 0.5, 0.75, 1.0]
    missing = [(s, p) for s in seqs for p in pfs if (s, p) not in have]
    assert missing == []


def test_aggregation_and_multidoc_grids_are_complete():
    for pattern, seqs in (
        ("aggregation-*.json", [65536, 262144, 524288, 1000000]),
        ("multi-doc-qa-*.json", [65536, 262144, 524288, 1000000]),
    ):
        d = plot.load_merged(str(REPO / "data" / pattern))
        assert d is not None, pattern
        have = {(r["seq_len"], round(r["position_frac"], 9)) for r in d["results"]}
        missing = [(s, p) for s in seqs for p in (0.0, 0.25, 0.5, 0.75, 1.0)
                   if (s, p) not in have]
        assert missing == [], (pattern, missing)
