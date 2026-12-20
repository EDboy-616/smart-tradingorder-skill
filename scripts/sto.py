"""智能交易推荐单 · 命令行入口（线 2 一次性条件单：低吸买卡 + 保护卖卡）。

每只票输出 3 张单文件 HTML：
  投顾底稿（含 01–05、费率影响、本票体检）2 张 + 客户参数卡 1 张（合并两卡：① 低吸买·空仓用；② 保护卖·已持仓用）。

用法：
  python sto.py 600519
  python sto.py 贵州茅台 --out-dir output
  python sto.py 600519 --json

流程：解析代码/名称 -> 拉日线（不复权）-> 两张卡（A 低吸买 / C 保护卖）+ 本票体检 -> 填 v5 底稿模板与客户版模板 -> 写 3 张 HTML。
同一交易日、同一只票重复运行，输出文件逐字节一致。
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
import sto_modes as M  # noqa: E402
import sto_render  # noqa: E402


def _safe_name(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "", name) or "股票"


_OFFLINE_FORBIDDEN = ("http://", "https://", "src=", "href=", "@import", "url(")


def _assert_offline(html: str) -> None:
    low = html.lower()
    hits = [t for t in _OFFLINE_FORBIDDEN if t in low]
    if hits:
        raise RuntimeError("输出含外部引用（" + ", ".join(hits) + "），不符合离线单文件要求")


def _mode_summary(pk: dict, rv: dict) -> dict:
    out = {"ok": pk.get("ok"), "why": pk.get("why", ""), "gates": pk.get("gates", [])}
    if pk["mode"] == "A":
        out.update({
            "verdict": f'跌 {pk.get("atr_k", 5):g}×ATR 挂单' if pk.get("ok") else "不做",
            "trigger": pk.get("trigger"), "order": pk.get("order"),
            "bounce_pct": pk.get("bounce_pct"), "fill_ref": pk.get("fill_ref"),
            "shares": pk.get("shares"), "amount": pk.get("amount"),
            "period_no": pk.get("period_no"), "period_date": pk.get("period_date"),
            "valid_D": (pk.get("valid") or {}).get("D"),
            "valid_to": (pk.get("valid") or {}).get("to_date"),
            "next_reset": pk.get("next_reset"),
            "review": {k: rv.get(k) for k in ("n_trades", "n_orders", "win_rate", "avg_ret", "total_ret", "max_dd")},
        })
    elif pk["mode"] == "C":
        out.update({
            "verdict": f'挂止损 {pk.get("stop_pct", 9):g}%' if pk.get("ok") else "不做",
            "base": pk.get("base"), "stop_price": pk.get("stop_price"),
            "stop_pct": pk.get("stop_pct"),
            "valid_D": (pk.get("valid") or {}).get("D"),
            "valid_to": (pk.get("valid") or {}).get("to_date"),
            "review": {k: rv.get(k) for k in ("n_trades", "win_rate", "avg_ret", "total_ret", "max_dd")},
        })
    else:
        out.update({
            "verdict": "网格交易" if pk.get("ok") else "不做",
            "base": pk.get("close"), "step": pk.get("step"), "step_pct": pk.get("step_pct"),
            "lo": pk.get("lo"), "hi": pk.get("hi"), "shares": pk.get("shares"),
            "amount": pk.get("amount"), "max_lots": pk.get("max_lots"),
            "valid_D": (pk.get("valid") or {}).get("D"),
            "valid_to": (pk.get("valid") or {}).get("to_date"),
            "review": {k: rv.get(k) for k in ("n_periods", "n_traded", "win_rate", "avg_ret", "triggers", "total_ret", "max_dd")},
        })
    return out


def run(query: str, out_dir: str, history_start: str = sto_fetch.HISTORY_START) -> dict:
    info = sto_fetch.resolve(query)
    symbol, code, name = info["symbol"], info["code"], info["name"]

    bars = sto_fetch.fetch_daily(symbol, start=history_start, fq="")
    pa = M.build_pack_a(bars, name, code)
    pc = M.build_pack_c(bars, name, code)
    ra = M.review_a(bars, code=code)
    rc = M.review_c(bars, code=code)

    pages = sto_render.render_pages(pa, ra, pc, rc)
    out_dir_path = Path(out_dir)
    out_dir_path.mkdir(parents=True, exist_ok=True)
    outs = {}
    for key, tag in (("a", "低吸买"), ("c", "保护卖")):
        html = pages[key]
        _assert_offline(html)
        out_path = out_dir_path / f"{pa['date']}_{_safe_name(name)}_{code}_{tag}.html"
        data = html.encode("utf-8")
        out_path.write_bytes(data)
        outs[key] = {"path": str(out_path), "sha256": hashlib.sha256(data).hexdigest()}
    chtml = sto_render.render_client_page(pa, pc)
    _assert_offline(chtml)
    cout = out_dir_path / f"{pa['date']}_{_safe_name(name)}_{code}_客户版.html"
    cdata = chtml.encode("utf-8")
    cout.write_bytes(cdata)
    outs["client"] = {"path": str(cout), "sha256": hashlib.sha256(cdata).hexdigest()}

    return {
        "ok": True, "name": name, "code": code, "symbol": symbol,
        "board": pa.get("board", ""), "date": pa["date"], "close": pa["close"],
        "a": _mode_summary(pa, ra), "c": _mode_summary(pc, rc),
        "out": outs,
    }



# =============== 组合池（低吸池：一次跑 N 只票，出一张状态总表） ===============

def run_pool(queries: list[str], out_dir: str = "output") -> dict:
    rows = []
    for q in queries:
        try:
            r = run(q, out_dir)
        except Exception as exc:  # 单票失败不拖垮整池
            rows.append({"code": q, "name": q, "ok": False, "why": str(exc)})
            continue
        a = r["a"]
        rv = a.get("review") or {}
        rows.append({
            "code": r["code"], "name": r["name"], "ok": a.get("ok"), "why": a.get("why", ""),
            "close": r["close"], "date": r["date"],
            "trigger": a.get("trigger"), "bounce_pct": a.get("bounce_pct"),
            "fill_ref": a.get("fill_ref"), "shares": a.get("shares"), "amount": a.get("amount"),
            "valid_to": a.get("valid_to"), "period_no": a.get("period_no"),
            "period_date": a.get("period_date"), "next_reset": a.get("next_reset"),
            "n_trades": rv.get("n_trades"), "win_rate": rv.get("win_rate"),
            "total_ret": rv.get("total_ret"), "max_dd": rv.get("max_dd"),
        })
    html = sto_render.render_pool_page(rows)
    out_path = Path(out_dir) / "组合池_低吸状态表.html"
    data = html.encode("utf-8")
    out_path.write_bytes(data)
    ok_n = sum(1 for x in rows if x.get("ok"))
    print(f"组合池：{len(queries)} 只 · 本期可发卡 {ok_n} · 输出 {out_path}")
    return {"ok": True, "n": len(queries), "ok_n": ok_n, "path": str(out_path)}

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="智能交易推荐单：输入股票代码或名称，输出两张 v5 展示页 HTML（低吸买 / 保护卖各一张）")
    parser.add_argument("query", help="股票代码（600519 / sh600519）或名称（贵州茅台）")
    parser.add_argument("--out-dir", default="output", help="输出目录，默认 ./output")
    parser.add_argument("--json", action="store_true", help="只输出 JSON 摘要")
    parser.add_argument("--pool", action="store_true", help="把输入当作逗号分隔的多只票，输出组合池状态表")
    args = parser.parse_args(argv)

    if getattr(args, "pool", False):
        codes = [x.strip() for x in args.query.split(",") if x.strip()]
        try:
            run_pool(codes, args.out_dir)
        except Exception as exc:
            print(f"[失败] {exc}")
            return 2
        return 0

    try:
        r = run(args.query, args.out_dir)
    except (sto_fetch.FetchError, RuntimeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False) if args.json else f"[失败] {exc}")
        return 2

    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0

    print(f"{r['name']} {r['code']} · {r['date']} 收盘 {r['close']:.2f}")
    a = r["a"]
    print(f"  [低吸买卡] {a['verdict']}" + (f" · {a['why']}" if a.get('why') else ""))
    if a.get("ok"):
        print(f"    第 {a['period_no']} 期（发卡 {a['period_date']}）· 监控 {a['trigger']:.2f} · 反弹 {a.get('bounce_pct', 0):.2f}% 成交 · "
              f"{a['shares']:,} 股 · {a['amount']:,.0f} 元 · 有效期 {a['valid_D']} 日至 {a['valid_to']} · "
              f"下期重设 {a['next_reset']}")
    ar = a["review"]
    print(f"    体检：成交 {ar['n_trades']} 笔 / 胜率 "
          f"{(ar['win_rate'] * 100 if ar['win_rate'] is not None else 0):.0f}% / 平均每笔 "
          f"{(ar['avg_ret'] * 100 if ar['avg_ret'] is not None else 0):+.2f}% / 4 年总收益 "
          f"{ar['total_ret'] * 100:+.2f}% / 最大回撤 {ar['max_dd'] * 100:.1f}%")
    c = r["c"]
    print(f"  [保护卖卡] {c['verdict']}" + (f" · {c['why']}" if c.get('why') else ""))
    if c.get("ok"):
        print(f"    基准价 {c['base']:.2f} · 止损价 {c['stop_price']:.2f}（−{c['stop_pct']:.2f}%）· "
              f"有效期 {c['valid_D']} 日至 {c['valid_to']}")
    cr = c["review"]
    print(f"    体检：平仓 {cr['n_trades']} 笔 / 胜率 "
          f"{(cr['win_rate'] * 100 if cr['win_rate'] is not None else 0):.0f}% / 平均每笔 "
          f"{(cr['avg_ret'] * 100 if cr['avg_ret'] is not None else 0):+.2f}% / 4 年总收益 "
          f"{cr['total_ret'] * 100:+.2f}% / 最大回撤 {cr['max_dd'] * 100:.1f}%")
    print(f"  输出（低吸买）：{r['out']['a']['path']}  (sha256 {r['out']['a']['sha256'][:16]}…)")
    print(f"  输出（保护卖）：{r['out']['c']['path']}  (sha256 {r['out']['c']['sha256'][:16]}…)")
    print(f"  输出（客户版）：{r['out']['client']['path']}  (sha256 {r['out']['client']['sha256'][:16]}…)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
