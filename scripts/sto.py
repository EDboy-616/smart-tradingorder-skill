"""智能交易推荐单 · 命令行入口。

用法：
  python sto.py 600519
  python sto.py 贵州茅台 --out-dir output
  python sto.py 600519 --json

流程：解析代码/名称 -> 拉日线（不复权）-> 规则 r0 参数包 -> 本票体检 -> 填 v5 模板 -> 写 HTML。
同一交易日、同一只票重复运行，输出文件逐字节一致（不含时间戳/随机数）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sto_fetch  # noqa: E402
import sto_render  # noqa: E402
import sto_rule  # noqa: E402


def _safe_name(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "", name) or "股票"


_OFFLINE_FORBIDDEN = ("http://", "https://", "src=", "href=", "@import", "url(")


def _assert_offline(html: str) -> None:
    """离线单文件闸门：出现外链 / 外链资源引用就拒绝写出。"""
    low = html.lower()
    hits = [t for t in _OFFLINE_FORBIDDEN if t in low]
    if hits:
        raise RuntimeError("输出含外部引用（" + ", ".join(hits) + "），不符合离线单文件要求")


def run(query: str, out_dir: str, history_start: str = sto_fetch.HISTORY_START) -> dict:
    info = sto_fetch.resolve(query)
    symbol, code, name = info["symbol"], info["code"], info["name"]

    bars = sto_fetch.fetch_daily(symbol, start=history_start, fq="")
    bench = sto_rule.total_return_series(bars)   # 含分红持有净值：只用同一份不复权日线，确定性、少一次请求

    pack = sto_rule.build_pack(bars, None, name=name, code=code)
    periods = sto_rule.run_review(bars, fee=sto_rule.BASE_FEE, budget=sto_rule.BUDGET_TOTAL)
    review = sto_rule.summarize(periods, bars, bench)

    html = sto_render.render_html(pack, review, {"symbol": symbol})
    _assert_offline(html)
    out_dir_path = Path(out_dir)
    out_dir_path.mkdir(parents=True, exist_ok=True)
    filename = f"{pack['date']}_{_safe_name(name)}_{code}.html"
    out_path = out_dir_path / filename
    data = html.encode("utf-8")
    out_path.write_bytes(data)

    result = {
        "ok": True,
        "name": name, "code": code, "symbol": symbol, "board": pack.get("board", ""),
        "date": pack["date"], "close": pack["close"],
        "verdict": "回踩分批" if pack.get("ok") else "不做",
        "why": pack.get("why", ""),
        "gates": pack.get("gates", []),
        "b": pack.get("b"), "order": pack.get("order"), "s": pack.get("s"),
        "invalid": pack.get("invalid"),
        "shares": pack.get("shares"), "amounts": pack.get("amounts"),
        "total_shares": pack.get("total_shares"), "total_amount": pack.get("total_amount"),
        "valid_D": (pack.get("valid") or {}).get("D"),
        "valid_to": (pack.get("valid") or {}).get("to_date"),
        "gross": pack.get("gross"),
        "fees": pack.get("fees"),
        "review": {
            "n_periods": review["n_periods"], "n_traded": review["n_traded"],
            "win_rate": review["win_rate"], "avg_ret": review["avg_ret"],
            "total_ret": review["total_ret"], "max_dd": review["max_dd"],
        },
        "out": str(out_path),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="智能交易推荐单：输入股票代码或名称，输出 v5 展示页 HTML")
    parser.add_argument("query", help="股票代码（600519 / sh600519）或名称（贵州茅台）")
    parser.add_argument("--out-dir", default="output", help="输出目录，默认 ./output")
    parser.add_argument("--json", action="store_true", help="只输出 JSON 摘要")
    args = parser.parse_args(argv)

    try:
        result = run(args.query, args.out_dir)
    except (sto_fetch.FetchError, RuntimeError) as exc:
        payload = {"ok": False, "error": str(exc)}
        print(json.dumps(payload, ensure_ascii=False) if args.json else f"[失败] {exc}")
        return 2

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        r = result
        print(f"{r['name']} {r['code']} · {r['date']} 收盘 {r['close']:.2f} · 操作建议：{r['verdict']}")
        if r["why"]:
            print(f"  原因：{r['why']}")
        if r["b"]:
            for k in range(3):
                print(f"  B{k + 1} 触发 {r['b'][k]:.2f} → 委托 {r['order'][k]:.2f} · {r['shares'][k]:,} 股 · {r['amounts'][k]:,.0f} 元 → 卖出 {r['s'][k]:.2f}")
            print(f"  失效线 {r['invalid']:.2f} · 有效期 {r['valid_D']} 个交易日（至 {r['valid_to']}）")
        rv = r["review"]
        win_txt = f"{rv['win_rate'] * 100:.0f}%" if rv["win_rate"] is not None else "—"
        avg_txt = f"{rv['avg_ret'] * 100:+.2f}%" if rv["avg_ret"] is not None else "—"
        print(f"  本票体检：{rv['n_periods']} 期 / 成交 {rv['n_traded']} 期 / 胜率 {win_txt} / 平均每期 {avg_txt} / 最大回撤 {rv['max_dd'] * 100:.1f}%")
        print(f"  输出：{r['out']}  (sha256 {r['sha256'][:16]}…)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
