"""规则 r0：参数包、有效期、费用与单票体检（日线近似）。

全部为纯函数：同一份输入（同一批日线）必然得到同一份输出。
数值定义见 references/rules-r0.md，改规则只改本文件与规则文档。
"""
from __future__ import annotations

import datetime as _dt
import math
from decimal import Decimal, ROUND_HALF_UP
from statistics import median, pstdev

# ---------- 规则层参数（研究阶段定完即冻结） ----------
ATR_N = 20
RANGE_N = 60
W_MIN_ATR = 4.0
W_MAX_ATR = 8.0
MID_LO = 0.25
MID_HI = 0.75
TIER_COEF = (1.4, 0.8, 0.2)          # B1/B2/B3 距 L；S1/S2/S3 距 H（同一组系数）
INVALID_COEF = 0.7                    # 失效线 = L - 0.7*ATR
ORDER_OFFSET = 0.02                   # 买入委托价 = 触发价 + 0.02
VALID_ANCHOR_N = 120                  # 有效期锚点：最近 120 个有完整前瞻窗口的交易日
VALID_HORIZON = 60                    # 每个锚点的前瞻上限（交易日）
VALID_MULT = 1.5
VALID_MIN, VALID_MAX = 5, 20
VALID_MIN_SAMPLES = 12

# ---------- 资金与费用 ----------
POSITION_PCT = 0.30          # 单票预算 = 可用资金 × 30%
TIER_PCT = 0.10              # 每档预算 = 可用资金 × 10%（三档）
EXAMPLE_CAPITAL = 500000.0   # 页面示例：可用资金 50 万
BUDGET_TOTAL = EXAMPLE_CAPITAL * POSITION_PCT
BUDGET_TIER = EXAMPLE_CAPITAL * TIER_PCT
LOT = 100
STAR_LOT = 200                        # 科创板单笔最小 200 股
STAMP_TAX = 0.0005                    # 卖出印花税 0.05%
MIN_COMMISSION = 5.0
FEE_TIERS = (("万1", 0.0001), ("万2", 0.0002), ("万3", 0.0003), ("万5", 0.0005))
BASE_FEE = 0.0001                     # 基准档：万1

REVIEW_START = "2023-01-03"           # 策略回测（本票）起测日
REVIEW_MIN_IDX = 180                  # 需要 181 根历史才能算有效期

# 沪深休市日（周末天然休市，不列）。2027 年取自国务院办公厅 2026-11-05 通知。
HOLIDAYS = {
    "2027-01-01",
    "2027-02-05", "2027-02-08", "2027-02-09", "2027-02-10", "2027-02-11", "2027-02-12",
    "2027-04-05",
    "2027-05-03", "2027-05-04", "2027-05-05",
    "2027-06-09",
    "2027-09-15",
    "2027-10-01", "2027-10-04", "2027-10-05", "2027-10-06", "2027-10-07",
}
HOLIDAY_YEAR_MAX = 2027


def round2(x: float) -> float:
    return float(Decimal(repr(float(x))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def board_of(code: str) -> str:
    if code.startswith("688"):
        return "科创板"
    if code.startswith("60"):
        return "沪市主板"
    if code.startswith("300") or code.startswith("301"):
        return "创业板"
    if code.startswith("00"):
        return "深市主板"
    return "沪深 A 股"


# ---------- 指标 ----------
def _tr(bars: list[dict], i: int) -> float:
    if i == 0:
        return bars[0]["high"] - bars[0]["low"]
    pc = bars[i - 1]["close"]
    return max(
        bars[i]["high"] - bars[i]["low"],
        abs(bars[i]["high"] - pc),
        abs(bars[i]["low"] - pc),
    )


def atr_at(bars: list[dict], i: int) -> float:
    return sum(_tr(bars, k) for k in range(i - ATR_N + 1, i + 1)) / ATR_N


def daily_vol(bars: list[dict], i: int, n: int = 20) -> float:
    rets = [math.log(bars[k]["close"] / bars[k - 1]["close"]) for k in range(i - n + 1, i + 1)]
    return pstdev(rets)


def add_trading_days(date_str: str, k: int) -> tuple[str, bool]:
    """从 date_str 往后数 k 个交易日，返回 (日期, 是否在已收录休市表范围内)。"""
    d = _dt.date.fromisoformat(date_str)
    counted = 0
    while counted < k:
        d += _dt.timedelta(days=1)
        if d.weekday() >= 5 or d.isoformat() in HOLIDAYS:
            continue
        counted += 1
    return d.isoformat(), d.year <= HOLIDAY_YEAR_MAX


def compute_validity(bars: list[dict], i: int, gain: float) -> dict | None:
    """有效期：近 120 个「有完整前瞻窗口」的交易日里，从收盘价出发首次涨到 close*(1+gain) 的
    交易日数中位数 m；D = clip(ceil(1.5*m), 5, 20)。样本 < 12 时用随机游走公式兜底。"""
    start_k = i - VALID_HORIZON - VALID_ANCHOR_N + 1
    if start_k < 0:
        return None
    hits: list[int] = []
    for k in range(start_k, i - VALID_HORIZON + 1):
        target = bars[k]["close"] * (1.0 + gain)
        for j in range(k + 1, min(k + VALID_HORIZON, len(bars) - 1) + 1):
            if bars[j]["high"] >= target:
                hits.append(j - k)
                break
    if len(hits) >= VALID_MIN_SAMPLES:
        m = median(hits)
        raw = 1.5 * m
        mode = "median"
        sigma = None
        n_hit = len(hits)
    else:
        sigma = daily_vol(bars, i)
        if sigma <= 0:
            return None
        m = None
        raw = (gain / sigma) ** 2 * VALID_MULT
        mode = "fallback"
        n_hit = len(hits)
    d = int(math.ceil(raw - 1e-12))
    clipped = min(max(d, VALID_MIN), VALID_MAX)
    to_date, exact = add_trading_days(bars[i]["date"], clipped)
    return {
        "D": clipped,
        "raw_ceil": d,
        "m": m,
        "n_hit": n_hit,
        "mode": mode,
        "sigma": sigma,
        "gain": gain,
        "to_date": to_date,
        "to_date_exact": exact,
        "clipped": clipped != d,
    }


# ---------- 参数包 ----------
def _tier_shares(order_price: float, code: str) -> int:
    if order_price <= 0:
        return 0
    if code.startswith("688"):
        return max(STAR_LOT, int(BUDGET_TIER // order_price)) if BUDGET_TIER >= order_price * STAR_LOT else 0
    return int(BUDGET_TIER // order_price // LOT) * LOT


def build_pack(bars: list[dict], i: int | None = None, name: str = "", code: str = "",
               light: bool = False) -> dict:
    """light=True 时，前置条件不满足就提前返回（用于体检筛选，避免逐日算有效期）。"""
    n = len(bars)
    if i is None:
        i = n - 1
    close = bars[i]["close"]
    prev_close = bars[i - 1]["close"] if i > 0 else close
    pack: dict = {
        "i": i, "date": bars[i]["date"], "close": close, "prev_close": prev_close,
        "chg_pct": (close / prev_close - 1.0) * 100.0 if prev_close else 0.0,
        "name": name, "code": code, "board": board_of(code),
        "gates": [], "ok": False, "why": "",
    }

    def gate(label: str, ok: bool, text: str) -> bool:
        pack["gates"].append({"label": label, "ok": ok, "text": text})
        return ok

    if i < REVIEW_MIN_IDX:
        gate("历史数据", False, f"历史不足（{i + 1} 个交易日，需 ≥ {REVIEW_MIN_IDX + 1}）")
        pack["why"] = pack["gates"][0]["text"]
        return pack

    a = atr_at(bars, i)
    seg = bars[i - RANGE_N + 1: i + 1]
    low60 = min(b["low"] for b in seg)
    high60 = max(b["high"] for b in seg)
    width = high60 - low60
    w_atr = width / a if a > 0 else 0.0

    b = [round2(low60 + c * a) for c in TIER_COEF]
    s = [round2(high60 - c * a) for c in TIER_COEF]
    order = [round2(x + ORDER_OFFSET) for x in b]
    invalid_line = round2(low60 - INVALID_COEF * a)

    gate("历史数据", True, f"{i + 1} 个交易日")
    st_flag = "ST" in name.upper() or name.startswith("退")
    gate("基本面", not st_flag, "ST / 退市风险" if st_flag else "非 ST")
    if w_atr < W_MIN_ATR:
        w_text = f"{w_atr:.1f}×ATR，低于 {W_MIN_ATR:g}×ATR 下限（区间太窄）"
    elif w_atr > W_MAX_ATR:
        w_text = f"{w_atr:.1f}×ATR，高于 {W_MAX_ATR:g}×ATR 上限（区间过宽）"
    else:
        w_text = f"{w_atr:.1f}×ATR（合格区 {W_MIN_ATR:g}–{W_MAX_ATR:g}）"
    gate("区间宽度", W_MIN_ATR <= w_atr <= W_MAX_ATR, w_text)
    pos = (close - low60) / width if width > 0 else 0.5
    mid_ok = MID_LO <= pos <= MID_HI
    if pos < MID_LO:
        pos_text = f"收盘在区间下沿 {MID_LO * 100:.0f}% 以内（位置 {pos * 100:.0f}%，太低）"
    elif pos > MID_HI:
        pos_text = f"收盘在区间上沿 {MID_HI * 100:.0f}% 以内（位置 {pos * 100:.0f}%，太高）"
    else:
        pos_text = f"区间位置 {pos * 100:.0f}%（中段 25–75%）"
    gate("收盘位置", mid_ok, pos_text)
    edge_ok = b[0] < close < s[0]
    if b[0] >= close:
        edge_text = "现价已低于买一档 B1，回踩前提不成立"
    elif s[0] <= close:
        edge_text = "现价已高于卖一档 S1"
    else:
        edge_text = "买一档 < 现价 < 卖一档"
    gate("档位边界", edge_ok, edge_text)

    shares = [_tier_shares(op, code) for op in order]
    lot_ok = all(x > 0 for x in shares)
    gate("手数", lot_ok, "三档均可整手买入" if lot_ok else f"单档 5 万不足一手（现价 {close:.2f} 元）")

    if light and not all(g["ok"] for g in pack["gates"]):
        pack["ok"] = False
        pack["why"] = next(g["text"] for g in pack["gates"] if not g["ok"])
        return pack

    gain = (s[1] - b[1]) / b[1] if b[1] > 0 else 0.0
    valid = compute_validity(bars, i, gain)
    gate("有效期", valid is not None, f"{valid['D']} 个交易日" if valid else "无法计算有效期")

    amounts = [round2(sh * op) for sh, op in zip(shares, order)]
    total_shares = sum(shares)
    total_amount = round2(sum(amounts))
    avg_price = total_amount / total_shares if total_shares else 0.0
    gross = sum(sh * (sv - op) for sh, op, sv in zip(shares, order, s))

    fee_rows = []
    for fname, rate in FEE_TIERS:
        cost = 0.0
        for k in range(3):
            if shares[k] == 0:
                continue
            buy_amt = shares[k] * order[k]
            sell_amt = shares[k] * s[k]
            cost += max(buy_amt * rate, MIN_COMMISSION)
            cost += max(sell_amt * rate, MIN_COMMISSION)
            cost += sell_amt * STAMP_TAX
        fee_rows.append({"name": fname, "rate": rate, "cost": cost, "net": gross - cost})
    cost_max = max((r["cost"] for r in fee_rows), default=1.0) or 1.0
    for r in fee_rows:
        r["width_pct"] = max(6, int(round(r["cost"] / cost_max * 100)))

    pack.update({
        "atr": a, "low60": low60, "high60": high60, "width": width, "w_atr": w_atr, "pos": pos,
        "b": b, "order": order, "s": s, "invalid": invalid_line,
        "shares": shares, "amounts": amounts, "total_shares": total_shares,
        "total_amount": total_amount, "avg_price": avg_price,
        "gross": round2(gross), "fees": fee_rows, "valid": valid,
    })
    pack["ok"] = all(g["ok"] for g in pack["gates"])
    if not pack["ok"]:
        pack["why"] = next(g["text"] for g in pack["gates"] if not g["ok"])
    return pack


def total_return_series(bars: list[dict]) -> list[dict]:
    """用不复权日线 + 除权日每股派现，构造含分红的持有净值序列（首日 = 1.0）。
    含送转的除权日不做现金调整（退回纯价格口径），避免把送转当暴跌。"""
    nav = 1.0
    prev = None
    out = []
    for b in bars:
        if prev is None or prev <= 0:
            out.append({"date": b["date"], "close": 1.0})
            prev = b["close"]
            continue
        div = 0.0
        if b.get("ex_div") and not any(k in (b.get("div_text") or "") for k in ("转", "送")):
            div = b.get("div_cash") or 0.0
        nav *= (b["close"] + div) / prev
        out.append({"date": b["date"], "close": nav})
        prev = b["close"]
    return out


# ---------- 单票体检（日线近似） ----------
def _tier_pnl(shares: int, buy: float, sell: float, fee: float) -> float:
    buy_amt = shares * buy
    sell_amt = shares * sell
    cost = max(buy_amt * fee, MIN_COMMISSION) + max(sell_amt * fee, MIN_COMMISSION) + sell_amt * STAMP_TAX
    return (sell - buy) * shares - cost


def _simulate(bars: list[dict], i: int, pack: dict, fee: float, budget: float) -> dict:
    n = len(bars)
    d_days = pack["valid"]["D"]
    last = min(i + d_days, n - 1)
    tiers = [{"k": k, "status": "pending"} for k in range(3)]
    inval_next = False
    reason = None
    j = i + 1
    while j <= last:
        bar = bars[j]
        if bar.get("ex_div"):
            # 除权除息日：条件单自动失效；未成交作废，持仓按前收盘了结
            for t in tiers:
                if t["status"] == "pending":
                    t["status"] = "void"
                elif t["status"] == "held":
                    t.update(status="closed", sell=bars[j - 1]["close"], sell_j=j - 1, exit="ex_div")
            reason = "ex_div"
            break
        if inval_next:
            for t in tiers:
                if t["status"] == "held":
                    t.update(status="closed", sell=bar["open"], sell_j=j, exit="invalid")
                elif t["status"] == "pending":
                    t["status"] = "void"
            reason = "invalid"
            break
        for t in tiers:
            if t["status"] == "pending" and bar["low"] <= pack["b"][t["k"]] and pack["shares"][t["k"]] > 0:
                t.update(status="held", buy=pack["order"][t["k"]], buy_j=j, shares=pack["shares"][t["k"]])
        for t in tiers:
            if t["status"] == "held" and t["buy_j"] < j and bar["high"] >= pack["s"][t["k"]]:
                t.update(status="closed", sell=pack["s"][t["k"]], sell_j=j, exit="target")
        if bar["close"] < pack["invalid"] and any(t["status"] in ("pending", "held") for t in tiers):
            inval_next = True
        if j == i + d_days:
            for t in tiers:
                if t["status"] == "pending":
                    t["status"] = "void"
            for t in tiers:
                if t["status"] == "held":
                    if t["buy_j"] == j:
                        if j + 1 <= n - 1:
                            t.update(status="closed", sell=bars[j + 1]["open"], sell_j=j + 1,
                                     exit="expiry_next_open")
                        else:
                            return {"status": "open", "start_idx": i, "start_date": bars[i]["date"],
                                    "end_idx": j, "D": d_days, "net": 0.0, "ret": 0.0, "trades": 0,
                                    "reason": "running"}
                    else:
                        t.update(status="closed", sell=bar["close"], sell_j=j, exit="expiry_close")
            reason = "expiry"
            break
        j += 1
    if reason is None:
        return {"status": "open", "start_idx": i, "start_date": bars[i]["date"], "end_idx": j,
                "D": d_days, "net": 0.0, "ret": 0.0, "trades": 0, "reason": "running"}

    net = 0.0
    trades = 0
    exits: dict[str, int] = {}
    for t in tiers:
        if t["status"] == "closed":
            trades += 1
            net += _tier_pnl(t["shares"], t["buy"], t["sell"], fee)
            exits[t.get("exit", "?")] = exits.get(t.get("exit", "?"), 0) + 1
    end_idx = max([t.get("sell_j", j) for t in tiers] + [j])
    end_idx = min(end_idx, n - 1)
    return {
        "status": "closed", "start_idx": i, "start_date": bars[i]["date"],
        "end_idx": end_idx, "end_date": bars[end_idx]["date"], "D": d_days,
        "net": net, "ret": net / budget, "trades": trades, "reason": reason, "exits": exits,
        "invalid_line": pack["invalid"],
    }


def run_review(bars: list[dict], fee: float = BASE_FEE, budget: float = BUDGET_TOTAL) -> list[dict]:
    n = len(bars)
    i = REVIEW_MIN_IDX
    while i < n and bars[i]["date"] < REVIEW_START:
        i += 1
    periods: list[dict] = []
    while i < n - 1:
        pack = build_pack(bars, i, light=True)
        if not pack["ok"]:
            i += 1
            continue
        res = _simulate(bars, i, pack, fee, budget)
        periods.append(res)
        if res["status"] != "closed":
            break
        i = res["end_idx"] + 1
    return periods


def _underwater(vals: list[float]) -> dict:
    """最大回撤与最长水下（套牢）段；返回下标。"""
    peak, peak_i = vals[0], 0
    max_dd, dd_p, dd_t = 0.0, 0, 0
    run_start = None
    best_len, best_s, best_e = 0, 0, 0
    recovered = True
    for i, v in enumerate(vals):
        if v >= peak - 1e-12:
            if run_start is not None:
                if i - run_start > best_len:
                    best_len, best_s, best_e = i - run_start, run_start, i
                run_start = None
            peak, peak_i = v, i
        else:
            if run_start is None:
                run_start = peak_i
            dd = v / peak - 1.0
            if dd < max_dd:
                max_dd, dd_p, dd_t = dd, peak_i, i
    if run_start is not None:
        recovered = False
        if len(vals) - 1 - run_start > best_len:
            best_len, best_s, best_e = len(vals) - 1 - run_start, run_start, len(vals) - 1
    return {"max_dd": max_dd, "dd_peak_i": dd_p, "dd_trough_i": dd_t,
            "lw_len": best_len, "lw_start": best_s, "lw_end": best_e, "recovered": recovered}


def summarize(periods: list[dict], bars: list[dict], bench: list[dict] | None) -> dict:
    closed = [p for p in periods if p["status"] == "closed"]
    running = [p for p in periods if p["status"] != "closed"]
    traded = [p for p in closed if p["trades"] > 0]
    wins = [p for p in traded if p["net"] > 0]

    eq = [1.0]
    pts_idx = [closed[0]["start_idx"] - 1 if closed else len(bars) - 1]
    for p in closed:
        eq.append(eq[-1] * (1.0 + p["ret"]))
        pts_idx.append(p["end_idx"])

    peak = eq[0]
    max_dd = 0.0
    for v in eq:
        peak = max(peak, v)
        max_dd = min(max_dd, v / peak - 1.0)

    bench_map = {b["date"]: b["close"] for b in (bench or [])}
    bench_vals = None
    if bench_map and len(pts_idx) > 0:
        base = bench_map.get(bars[pts_idx[0]]["date"])
        if base:
            vals = [bench_map.get(bars[k]["date"]) for k in pts_idx]
            if all(v is not None for v in vals):
                bench_vals = [v / base for v in vals]

    exit_counts: dict[str, int] = {}
    for p in traded:
        for k, v in (p.get("exits") or {}).items():
            exit_counts[k] = exit_counts.get(k, 0) + v

    daily = None
    bench_stats = None
    if closed:
        i0, i1 = pts_idx[0], len(bars) - 1
        dts = [bars[k]["date"] for k in range(i0, i1 + 1)]
        step_eq = {p["end_idx"]: eq[idx + 1] * 100.0 for idx, p in enumerate(closed)}
        cur = 100.0
        strat_d = []
        for k in range(i0, i1 + 1):
            if k in step_eq:
                cur = step_eq[k]
            strat_d.append(round(cur, 2))
        base = bench_map.get(bars[i0]["date"]) if bench_map else None
        bench_d = None
        if base:
            vals_d = [bench_map.get(bars[k]["date"]) for k in range(i0, i1 + 1)]
            if all(v is not None for v in vals_d):
                bench_d = [round(v / base * 100.0, 2) for v in vals_d]
                uw = _underwater(vals_d)
                seg = bars[i0:i1 + 1]
                hi_b = max(seg, key=lambda x: x["high"])
                lo_b = min(seg, key=lambda x: x["low"])
                bench_stats = {
                    "total": vals_d[-1] / vals_d[0] - 1.0,
                    "max_dd": uw["max_dd"],
                    "dd_peak_date": dts[uw["dd_peak_i"]], "dd_trough_date": dts[uw["dd_trough_i"]],
                    "lw_len": uw["lw_len"], "lw_start": dts[uw["lw_start"]], "lw_end": dts[uw["lw_end"]],
                    "recovered": uw["recovered"],
                    "hi": hi_b["high"], "hi_date": hi_b["date"], "lo": lo_b["low"], "lo_date": lo_b["date"],
                    "start": dts[0], "end": dts[-1],
                }
        daily = {"dates": dts, "strat": strat_d, "bench": bench_d}

    uw_eq = _underwater(eq) if len(eq) > 1 else None
    return {
        "n_periods": len(closed),
        "n_traded": len(traded),
        "n_running": len(running),
        "exit_counts": exit_counts,
        "win_rate": (len(wins) / len(traded)) if traded else None,
        "avg_ret": (sum(p["ret"] for p in closed) / len(closed)) if closed else None,
        "total_ret": eq[-1] - 1.0 if len(eq) > 1 else 0.0,
        "max_dd": max_dd,
        "equity": eq,
        "points_date": [bars[k]["date"] for k in pts_idx],
        "bench": bench_vals,
        "start_date": bars[pts_idx[0]]["date"] if pts_idx else None,
        "end_date": bars[pts_idx[-1]]["date"] if pts_idx else None,
        "daily": daily,
        "bench_stats": bench_stats,
        "eq_lw_len": uw_eq["lw_len"] if uw_eq else 0,
        "eq_lw_start": [bars[k]["date"] for k in pts_idx][uw_eq["lw_start"]] if uw_eq and uw_eq["lw_len"] else None,
        "eq_lw_end": [bars[k]["date"] for k in pts_idx][uw_eq["lw_end"]] if uw_eq and uw_eq["lw_len"] else None,
    }
