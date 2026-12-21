"""智能交易推荐单 · 命令行入口。

线路 2（默认，一次性条件单）：低吸买卡 + 保护卖卡，输出双卡合订底稿 + 客户版。
线路 1（--line 1，网格交易）：先过 4 条初筛硬门槛（含 3 年长期横盘），通过后按 v3.14 长期横盘版
自适应等比网格（120 日箱体 / 1×ATR 步长 / 6–12 格 / 动态底仓 / 只在下半箱开新网）计算参数，
并用底座口径 + 滚动续网状态机回测，输出单张网格交易参数包
（含价位阶梯、参数来源与续网规则、周期可切换收益曲线、回测结果、累计佣金）。

用法：
  python sto.py 600519
  python sto.py 贵州茅台 --out-dir output
  python sto.py 600519 --json
  python sto.py 000858 --line 1
  python sto.py 000858 --line 1 --json

流程：解析代码/名称 -> 拉日线（不复权）-> 策略卡 + 回测 -> 填模板 -> 写 HTML（线路2 写 2 张；线路1 只写 1 张网格交易参数包）。
同一交易日、同一只票重复运行，输出文件逐字节一致。
v3.12.0：线路 1 自适应等比网格 + 滚动续网；线路 1 只保留单张网格参数包，不再输出客户版。
v3.13.0：线路 1 回测窗口改为最新交易日前推 5 年（不足 5 年取满足 270 根预热后的最长区间），
         回测图加入「持有对照」赭金虚线（回测起点收盘买入并一直持有到期末，含现金分红）。
v3.14.0：初筛第 4 条改为「3 年长期横盘」（净涨跌 ±25% / 70% 交易日在均值±20% / 至少 2 次往返 / ATR 1.5–5%）；
         并入测试版 B（N 上限 12、只在下半箱开新网、上破保留底仓等回落续网、连续 10 日站稳旧上沿才上移）；
         回测周期选项改为全部/3年/1年/6个月/3个月/1个月，累计佣金改为按 50 万本金示例显示元金额。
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
import sto_grid as G  # noqa: E402
import sto_grid_render as GR  # noqa: E402
import sto_modes as M  # noqa: E402
import sto_render  # noqa: E402


def _safe_name(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "", name) or "股票"


_OFFLINE_FORBIDDEN = ("http://", "https://", "src=", "href=", "@import")


def _assert_offline(html: str) -> None:
    low = html.lower()
    hits = [t for t in _OFFLINE_FORBIDDEN if t in low]
    # url(...) 仅允许同文档锚点引用（如 SVG 渐变 url(#btArea-all)），其余外部 url 一律拦截
    if any(not low.startswith("#", m.end()) for m in re.finditer(r"url\(", low)):
        hits.append("url(")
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

    report_html = sto_render.render_page(pa, ra, pc, rc)
    out_dir_path = Path(out_dir)
    out_dir_path.mkdir(parents=True, exist_ok=True)
    outs = {}
    _assert_offline(report_html)
    rpath = out_dir_path / f"{pa['date']}_{_safe_name(name)}_{code}_双卡合订.html"
    rdata = report_html.encode("utf-8")
    rpath.write_bytes(rdata)
    outs["report"] = {"path": str(rpath), "sha256": hashlib.sha256(rdata).hexdigest()}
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


# =============== 线路 1：网格交易（初筛硬门槛 -> 参数 -> 回测 -> HTML） ===============

def run_grid(query: str, out_dir: str, history_start: str = sto_fetch.GRID_HISTORY_START) -> dict:
    info = sto_fetch.resolve(query)
    symbol, code, name = info["symbol"], info["code"], info["name"]
    bars = sto_fetch.fetch_daily(symbol, start=history_start, fq="")
    pk = G.build_pack_grid(bars, name, code)
    rv = G.review_grid(bars, name, code) if pk.get("ok") else None

    out_dir_path = Path(out_dir)
    out_dir_path.mkdir(parents=True, exist_ok=True)
    stem = f"{pk['date']}_{_safe_name(name)}_{code}"

    html = GR.render_grid_page(pk, rv)
    _assert_offline(html)
    apath = out_dir_path / f"{stem}_网格参数包.html"
    adata = html.encode("utf-8")
    apath.write_bytes(adata)

    res = {
        "ok": True, "line": 1, "name": name, "code": code, "symbol": symbol,
        "board": pk.get("board", ""), "date": pk["date"], "close": pk["close"],
        "chg_pct": pk.get("chg_pct", 0.0),
        "stage": pk.get("stage", ""), "why": pk.get("why", ""),
        "screen": {"ok": pk.get("ok") or pk.get("stage") == "strategy",
                   "why": "" if (pk.get("ok") or pk.get("stage") == "strategy") else pk.get("why", ""),
                   "gates": pk.get("gates", [])},
        "range_fit": pk.get("range_fit"),
        "out": {
            "pack": {"path": str(apath), "sha256": hashlib.sha256(adata).hexdigest()},
        },
    }
    if pk.get("ok"):
        res["params"] = {
            k: pk.get(k) for k in (
                "base", "lo", "hi", "width", "w_atr_box", "box_pos", "box_n",
                "n", "grid_n", "n_raw", "max_lots",
                "atr", "atr_pct", "step", "step_pct", "slot_amt", "per_amount",
                "pos_pct", "slot_pct", "shares", "amount", "cost_pct", "net_step_pct",
                "up_steps", "init_slots", "init_shares", "init_amount", "init_pct",
                "max_shares", "max_amount", "max_pos_pct", "min_shares",
                "lot_shares", "min_capital", "down_px", "up_px",
                "review_days", "review_date", "budget",
            )
        }
        res["params"]["entry_wait"] = bool(float(res["params"].get("box_pos") or 0.0) > G.GRID_ENTRY_POS_MAX + 1e-9)
        res["params"]["entry_mid"] = round((float(res["params"].get("lo") or 0.0)
                                            + float(res["params"].get("hi") or 0.0)) / 2.0, 2)
    if rv:
        res["review"] = {
            k: rv.get(k) for k in (
                "n_pairs", "n_buys", "n_sells", "win_rate", "avg_ret",
                "total_ret", "max_dd", "fees_total", "orders_count",
                "cycles", "term_reasons", "opens", "renewals", "renew_after",
                "cooldown_blocks", "manual_pauses", "entry_wait_blocks", "wait_exits", "cycle_log",
            )
        }
    return res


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
    parser = argparse.ArgumentParser(description="智能交易推荐单：线路 2 双卡合订（2 张 HTML）/ 线路 1 网格交易（单张网格参数包）")
    parser.add_argument("query", help="股票代码（600519 / sh600519）或名称（贵州茅台）")
    parser.add_argument("--out-dir", default="output", help="输出目录，默认 ./output")
    parser.add_argument("--json", action="store_true", help="只输出 JSON 摘要")
    parser.add_argument("--pool", action="store_true", help="把输入当作逗号分隔的多只票，输出组合池状态表（线路 2）")
    parser.add_argument("--line", default="2", choices=["1", "2"], help="1=网格交易，2=双卡合订（默认 2）")
    args = parser.parse_args(argv)

    if getattr(args, "pool", False):
        codes = [x.strip() for x in args.query.split(",") if x.strip()]
        try:
            run_pool(codes, args.out_dir)
        except Exception as exc:
            print(f"[失败] {exc}")
            return 2
        return 0

    if args.line == "1":
        try:
            rg = run_grid(args.query, args.out_dir)
        except (sto_fetch.FetchError, RuntimeError) as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False) if args.json else f"[失败] {exc}")
            return 2
        if args.json:
            print(json.dumps(rg, ensure_ascii=False, indent=2))
            return 0
        print(f"{rg['name']} {rg['code']} · {rg['date']} 收盘 {rg['close']:.2f}")
        sc = rg["screen"]
        gates = sc.get("gates") or []
        ok_n = sum(1 for g in gates if g.get("ok"))
        if sc.get("ok") and rg.get("params"):
            print(f"  [初筛] {ok_n}/{len(gates)} 通过 → 进入网格参数计算")
            p = rg["params"]
            print(f"    基准 {p['base']:.2f} · 120日箱体 {p['lo']:.2f}–{p['hi']:.2f}（{p['w_atr_box']:.1f}×ATR）· "
                  f"N={p['n']} 格 · 每涨跌 {p['step_pct']:.2f}%（{p['step']:.2f} 元，扣费净空间 {p['net_step_pct']:.2f}%）")
            print(f"    50 万示例：每格预算 {p['per_amount']:,.0f} 元 → 每笔 {p['shares']:,} 股（{p['amount']:,.0f} 元，占 {p['slot_pct']:.2f}%）· "
                  f"初始 {p['init_slots']} 格/{p['init_shares']:,} 股（{p['init_pct']:.2f}%）· "
                  f"最大 {p['n']} 格/{p['max_shares']:,} 股（{p['max_pos_pct']:.2f}%）· 复盘 {p['review_date']}")
            if p.get("entry_wait"):
                print(f"    当前状态：箱体上半区（位置 {p['box_pos'] * 100:.0f}%）→ 暂不开新网，"
                      f"等回落到中位价 {p['entry_mid']:.2f} 以下再评估")
            else:
                print(f"    当前状态：箱体下半区（位置 {p['box_pos'] * 100:.0f}%）→ 可按参数先买底仓再挂网格")
            rf = rg.get("range_fit") or {}
            if rf:
                print(f"    3 年横盘适配度参考 {rf.get('score', 0):.1f}/100 · 净涨跌 {rf.get('net_ret', 0) * 100:+.1f}% · "
                      f"均值±20%内 {rf.get('within20', 0) * 100:.0f}%")
            r = rg["review"]
            wr = f"{r['win_rate'] * 100:.1f}%" if r.get("win_rate") is not None else "—"
            av = f"{r['avg_ret'] * 100:+.2f}%" if r.get("avg_ret") is not None else "—"
            terms = " / ".join(f"{k} {v}" for k, v in sorted((r.get("term_reasons") or {}).items())) or "—"
            print(f"    回测：{r['cycles']} 轮 / {r['n_pairs']} 对 / 配对胜率 {wr} / 平均每对 {av} / "
                  f"总收益 {r['total_ret'] * 100:+.2f}% / 最大回撤 {r['max_dd'] * 100:.1f}% / "
                  f"累计佣金 {r['fees_total']:,.0f} 元（{r['orders_count']} 笔）")
            print(f"    续网：重开 {r['renewals']} 次 · 结束原因 {terms} · 冷却拦截 {r['cooldown_blocks']} 日 · "
                  f"入场等待 {r.get('entry_wait_blocks', 0)} 日 · 等待清仓 {r.get('wait_exits', 0)} 次 · "
                  f"失败暂停 {r['manual_pauses']} 次 · 复盘 {p['review_days']} 交易日")
        elif sc.get("ok"):
            print(f"  [初筛] {ok_n}/{len(gates)} 通过 → [策略层] 不生成网格参数 · {rg.get('why', '')}")
        else:
            print(f"  [初筛] {ok_n}/{len(gates)} 通过 → 不进入网格参数计算 · {sc.get('why', '')}")
        print(f"  输出（网格参数包）：{rg['out']['pack']['path']}  (sha256 {rg['out']['pack']['sha256'][:16]}…)")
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
    print(f"  输出（双卡合订）：{r['out']['report']['path']}  (sha256 {r['out']['report']['sha256'][:16]}…)")
    print(f"  输出（客户版）：{r['out']['client']['path']}  (sha256 {r['out']['client']['sha256'][:16]}…)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
