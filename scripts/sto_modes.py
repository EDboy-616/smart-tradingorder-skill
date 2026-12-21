"""线 2 一次性条件单（v2 · 单卡闭环）：
  A「低吸买卡」—— 反弹买入，监控价 = 收盘 − 5×ATR20，跌破后从低点反弹 0.3×ATR20 确认成交；
                  单卡单次（一笔未了不发新卡），每 5 交易日一期、20 日有效、单卡 15 万；
                  成交后第 5 个交易日收盘手动卖同股数（客户经理提醒）
  C「保护卖卡」—— 止盈止损，基准价 = 前收盘，止损幅度 = 固定 9%（基准价 × 91%），不设止盈，
                  委托价 即时买一价，数量 全部持仓，40 交易日有效期
  B「网格交易」（线 1，未上线，保留函数）—— 初始基准价 = 收盘，步长 0.5×ATR，区间 ±3 步，每笔 5 万，最大 3 格，20 日一期

输出：参数包（给客户照填）+ 策略回测（本票，该票 2023 年起滚动回放，日线近似、T+1、扣费）。
"""
from __future__ import annotations

from statistics import mean

import sto_rule as R

# ---------- A：低吸买卡 ----------
A_ATR_K = 5.0        # 监控价 = 收盘 − 5 × ATR20（波动归一化）
A_GAP = 5            # 每 5 个交易日一期（单卡单次）
A_VALID = 20         # 每张有效期 20 交易日
A_HOLD = 5           # 成交后第 5 个交易日收盘卖
A_SLOTS = 1          # 单卡单次：手上无活卡才发新卡（v2）
A_BOUNCE = 0.3       # 反弹确认幅度：从低点反弹 0.3×ATR20 才成交（底座「反弹买入」）
A_BUDGET = R.BUDGET_TOTAL          # 15 万
A_PER = A_BUDGET                    # 单卡 = 整笔预算 15 万（单卡单次）
A_OFFSET = R.ORDER_OFFSET
A_MIN_AMT = 0.5e8    # 近 60 日日均成交额下限（元）

# ---------- 期号日历 ----------
PERIOD_ANCHOR = "2026-12-21"   # 第 1 期发卡日
PERIOD_GAP = 5                 # 每 5 交易日一期

# ---------- C：保护卖卡 ----------
C_STOP_PCT = 9.0      # 止损幅度 = 固定 9%（止损价 = 基准价 × (1 − 9%)）
C_HOLD = 40           # 有效期 40 交易日（体检：每 5 交易日入场、持 40 日）
C_VALID = 40

# ---------- B：网格交易（线 1，未上线） ----------
B_STEP_K = 0.5
B_RANGE_K = 3
B_PER = 50000.0
B_SLOTS = 3
B_VALID = 20
B_MIN_ATR_PCT = 1.5
B_W_LO, B_W_HI = 4.0, 8.0
B_POS_LO, B_POS_HI = 0.25, 0.75

REVIEW_START = R.REVIEW_START
REVIEW_MIN_IDX = R.REVIEW_MIN_IDX


def _shares(budget: float, price: float, code: str) -> int:
    if price <= 0:
        return 0
    if code.startswith("688"):
        n = int(budget // price)
        return n if n >= R.STAR_LOT else 0
    return int(budget // price // R.LOT) * R.LOT


def _comm(amount: float, fee: float) -> float:
    return max(amount * fee, R.MIN_COMMISSION)


def _max_dd(vals: list[float]) -> float:
    peak = vals[0]
    dd = 0.0
    for v in vals:
        peak = max(peak, v)
        dd = min(dd, v / peak - 1.0)
    return dd


def _bench_daily(bars: list[dict], start: int) -> list[float]:
    nav = [x["close"] for x in R.total_return_series(bars)]
    base = nav[start] or 1.0
    return [round(v / base * 100.0, 2) for v in nav[start:]]


def _daily_from(bars, start, budget, dates, strat):
    """把「只在有记录的交易日」的权益序列铺成与 bars[start:] 对齐的逐日序列（缺的日沿用前值）。"""
    by = dict(zip(dates, strat))
    out = []
    cur = budget
    for b in bars[start:]:
        cur = by.get(b["date"], cur)
        out.append(round(cur / budget * 100.0, 2))
    return {"dates": [b["date"] for b in bars[start:]], "strat": out,
            "px": [round(b["close"], 2) for b in bars[start:]], "bench": _bench_daily(bars, start)}


# =============== 公共：活跃度 / 期号 ===============
def amt60_at(bars: list[dict], i: int, code: str) -> float:
    """含第 i 根在内的近 60 个交易日日均成交额（元）。688 成交量单位=股，其余=手(×100)。"""
    mult = 1 if code.startswith("688") else 100
    lo = max(0, i - R.RANGE_N + 1)
    seg = bars[lo:i + 1]
    if not seg:
        return 0.0
    return sum(b["close"] * b["volume"] * mult for b in seg) / len(seg)


def next_period(date_str: str) -> tuple[int, str]:
    """date_str 所属期：返回 (期号, 本期起始日)。第 1 期 = 2026-12-21，每 5 个交易日一期。"""
    k, d = 0, PERIOD_ANCHOR
    while k < 400:
        nxt, _ = R.add_trading_days(PERIOD_ANCHOR, PERIOD_GAP * (k + 1))
        if date_str < nxt:
            break
        k += 1
        d = nxt
    return k + 1, d


# =============== A：条件单 · 5 天重设 ===============
def build_pack_a(bars: list[dict], name: str = "", code: str = "") -> dict:
    n = len(bars)
    i = n - 1
    close = bars[i]["close"]
    pc = bars[i - 1]["close"] if i > 0 else close
    pk = {
        "mode": "A", "i": i, "date": bars[i]["date"], "close": close,
        "chg_pct": (close / pc - 1.0) * 100.0 if pc else 0.0,
        "name": name, "code": code, "board": R.board_of(code),
        "gates": [], "ok": False, "why": "",
    }

    def gate(label: str, ok: bool, text: str) -> bool:
        pk["gates"].append({"label": label, "ok": ok, "text": text})
        return ok

    if i < REVIEW_MIN_IDX:
        gate("历史数据", False, f"历史不足（{i + 1} 个交易日，需 ≥ {REVIEW_MIN_IDX + 1}）")
        pk["why"] = pk["gates"][0]["text"]
        return pk

    st = ("ST" in name.upper()) or name.startswith("退")
    gate("基本面", not st, "ST / 退市风险" if st else "非 ST")

    a = R.atr_at(bars, i)
    trig = R.round2(close - A_ATR_K * a) if a > 0 else 0.0
    gate("监控价", trig > 0.01,
         f"收盘 − {A_ATR_K:g}×ATR20（{a:.2f}）＝ {trig:.2f}"
         if trig > 0.01 else f"波动过大：{A_ATR_K:g}×ATR（{a:.2f}）已超过股价")
    bounce_pct = round(A_BOUNCE * a / trig * 100, 2) if trig > 0.01 else 0.0
    gate("反弹幅度", 0.5 <= bounce_pct <= 10.0,
         f"从低点反弹 {bounce_pct:.2f}%（0.3×ATR20）成交"
         if 0.5 <= bounce_pct <= 10.0 else
         f"反弹幅度 {bounce_pct:.2f}% 超出底座可行区 0.5%–10%，本期不适用")
    fill_ref = R.round2(trig + A_BOUNCE * a) if trig > 0.01 else 0.0
    order = fill_ref
    sh = _shares(A_PER, order, code) if order > 0 else 0
    gate("手数", sh > 0,
         f"参考成交 {sh:,} 股 × {order:.2f} 元 ≈ {sh * order:,.0f} 元" if sh > 0
         else f"单卡 {A_PER:,.0f} 元不足一手（参考价 {order:.2f}）")
    amt60 = amt60_at(bars, i, code)
    gate("活跃度", amt60 >= A_MIN_AMT,
         f"近 60 日日均成交额 {amt60 / 1e8:.2f} 亿（≥ {A_MIN_AMT / 1e8:g} 亿）" if amt60 >= A_MIN_AMT
         else f"近 60 日日均成交额 {amt60 / 1e8:.2f} 亿（需 ≥ {A_MIN_AMT / 1e8:g} 亿）")
    vd, _ = R.add_trading_days(pk["date"], A_VALID)
    pno, pdate = next_period(pk["date"])
    nr, _ = R.add_trading_days(pdate, A_GAP)
    pk.update({
        "trigger": trig, "order": order, "shares": sh,
        "amount": R.round2(sh * order), "valid": {"D": A_VALID, "to_date": vd},
        "next_reset": nr, "hold": A_HOLD, "per_order": A_PER, "slots": A_SLOTS,
        "atr": a, "atr_k": A_ATR_K, "bounce_pct": bounce_pct, "fill_ref": fill_ref,
        "drop_pct": (close - trig) / close * 100.0 if trig > 0 else 0.0,
        "amt60": amt60, "period_no": pno, "period_date": pdate, "gap": A_GAP,
    })
    pk["ok"] = all(g["ok"] for g in pk["gates"])
    if not pk["ok"]:
        pk["why"] = next(g["text"] for g in pk["gates"] if not g["ok"])
    return pk


def review_a(bars: list[dict], fee: float = R.BASE_FEE, code: str = "", budget: float | None = None) -> dict:
    """v2 单卡体检：反弹买入（P=close−5×ATR20，跌破后从低点反弹 0.3×ATR20 成交）
    + 第 5 交易日收盘卖 + 单卡单次（一笔未了不发新卡）。除权清仓、无未来函数。"""
    budget = A_BUDGET if budget is None else budget
    n = len(bars)
    start = REVIEW_MIN_IDX
    while start < n and bars[start]["date"] < REVIEW_START:
        start += 1
    empty = {"n_trades": 0, "n_orders": 0, "win_rate": None, "avg_ret": None,
             "total_ret": 0.0, "max_dd": 0.0, "daily": None}
    if start >= n - 2:
        return empty

    cash = budget
    lots: list[dict] = []
    orders: list[dict] = []
    trades: list[dict] = []
    ods: list[str] = []
    dates: list[str] = []
    strat: list[float] = []
    n_orders = 0

    for j in range(start, n):
        b = bars[j]
        active = bool(lots) or bool(orders)
        if b.get("ex_div"):
            px = bars[j - 1]["close"]
            for L in lots:
                proceeds = L["sh"] * px - _comm(L["sh"] * px, fee) - L["sh"] * px * R.STAMP_TAX
                cost = L["sh"] * L["buy"] + _comm(L["sh"] * L["buy"], fee)
                cash += proceeds
                trades.append({"d": b["date"], "net": proceeds - cost,
                               "ret": (proceeds - cost) / cost if cost else 0.0})
            lots = []
            orders = []
        else:
            if (not active) and (j - start) % A_GAP == 0:
                a = R.atr_at(bars, j)
                trig = R.round2(b["close"] - A_ATR_K * a) if a > 0 else 0.0
                if trig > 0.01:
                    sh = _shares(A_PER, R.round2(trig + A_BOUNCE * a), code)
                    if sh > 0:
                        orders.append({"j0": j, "P": trig, "sh": sh, "a": a,
                                       "deadline": j + A_VALID, "trough": None})
                        ods.append(b["date"])
                        n_orders += 1
            for o in list(orders):
                if j <= o["j0"]:
                    continue
                done = False
                if b["low"] <= o["P"]:
                    o["trough"] = b["low"] if o["trough"] is None else min(o["trough"], b["low"])
                    target = R.round2(o["trough"] + A_BOUNCE * o["a"])
                    if b["high"] >= target and o["trough"] < o["P"]:
                        fp = target
                        cost = o["sh"] * fp + _comm(o["sh"] * fp, fee)
                        if cost <= cash + 1e-6:
                            cash -= cost
                            lots.append({"buy": fp, "sh": o["sh"], "bj": j})
                        done = True
                if done or j >= o["deadline"]:
                    orders.remove(o)
            for L in list(lots):
                if j - L["bj"] >= A_HOLD:
                    px = b["close"]
                    proceeds = L["sh"] * px - _comm(L["sh"] * px, fee) - L["sh"] * px * R.STAMP_TAX
                    cost = L["sh"] * L["buy"] + _comm(L["sh"] * L["buy"], fee)
                    cash += proceeds
                    trades.append({"d": b["date"], "net": proceeds - cost,
                                   "ret": (proceeds - cost) / cost if cost else 0.0})
                    lots.remove(L)
        eq = cash + sum(L["sh"] * b["close"] for L in lots)
        dates.append(b["date"])
        strat.append(eq)

    if lots:  # 期末按收盘清算，并把清算后权益补进曲线
        for L in lots:
            px = bars[-1]["close"]
            proceeds = L["sh"] * px - _comm(L["sh"] * px, fee) - L["sh"] * px * R.STAMP_TAX
            cost = L["sh"] * L["buy"] + _comm(L["sh"] * L["buy"], fee)
            cash += proceeds
            trades.append({"d": bars[-1]["date"], "net": proceeds - cost,
                           "ret": (proceeds - cost) / cost if cost else 0.0})
        lots = []
        strat[-1] = cash
        eq = cash

    daily = _daily_from(bars, start, budget, dates, strat)
    daily["per_amt"] = A_PER
    daily["trades"] = [{"d": t["d"], "ret": round(t["ret"], 4)} for t in trades]
    daily["orders"] = ods
    total_ret = strat[-1] / budget - 1.0 if strat else 0.0
    wins = sum(1 for t in trades if t["net"] > 0)
    return {
        "n_trades": len(trades),
        "n_orders": n_orders,
        "win_rate": (wins / len(trades)) if trades else None,
        "avg_ret": (mean(t["ret"] for t in trades)) if trades else None,
        "total_ret": total_ret,
        "max_dd": _max_dd(strat) if strat else 0.0,
        "daily": daily,
    }


# =============== C：保护卖卡 ===============
def build_pack_c(bars: list[dict], name: str = "", code: str = "") -> dict:
    n = len(bars)
    i = n - 1
    close = bars[i]["close"]
    pc = bars[i - 1]["close"] if i > 0 else close
    pk = {
        "mode": "C", "i": i, "date": bars[i]["date"], "close": close,
        "chg_pct": (close / pc - 1.0) * 100.0 if pc else 0.0,
        "name": name, "code": code, "board": R.board_of(code),
        "gates": [], "ok": False, "why": "",
    }

    def gate(label: str, ok: bool, text: str) -> bool:
        pk["gates"].append({"label": label, "ok": ok, "text": text})
        return ok

    if i < REVIEW_MIN_IDX:
        gate("历史数据", False, f"历史不足（{i + 1} 个交易日，需 ≥ {REVIEW_MIN_IDX + 1}）")
        pk["why"] = pk["gates"][0]["text"]
        return pk

    pct = C_STOP_PCT
    stop_price = R.round2(close * (1 - pct / 100.0)) if close > 0.01 else 0.0
    gate("止损价", stop_price > 0.01,
         f"基准价 {close:.2f} × (1 − {pct:g}%) ＝ {stop_price:.2f}")
    vd, _ = R.add_trading_days(pk["date"], C_VALID)
    pk.update({
        "base": close, "stop_pct": pct,
        "stop_price": stop_price, "hold": C_HOLD,
        "valid": {"D": C_VALID, "to_date": vd},
    })
    pk["ok"] = all(g["ok"] for g in pk["gates"])
    if not pk["ok"]:
        pk["why"] = next(g["text"] for g in pk["gates"] if not g["ok"])
    return pk


def review_c(bars: list[dict], fee: float = R.BASE_FEE, code: str = "", budget: float | None = None) -> dict:
    """保护卖体检：每 5 交易日入场（收盘）、最多 8 个名额（40 日 ÷ 5 日）、每名额 15 万 ÷ 8；
    止损 = 入场收盘 × (1 − 9%)（次日起 low ≤ 止损价 → 按 min(止损价, 开盘) 卖，跳空按开盘）；
    未触发则第 40 交易日收盘卖；除权除息清仓；对照 = 同样入场、不挂止损、持有 40 日。"""
    budget = R.BUDGET_TOTAL if budget is None else budget
    n = len(bars)
    start = REVIEW_MIN_IDX
    while start < n and bars[start]["date"] < REVIEW_START:
        start += 1
    empty = {"n_trades": 0, "win_rate": None, "avg_ret": None,
             "total_ret": 0.0, "max_dd": 0.0, "daily": None}
    if start >= n - 2:
        return empty

    slots = max(1, C_HOLD // A_GAP)     # 8
    per = budget / slots

    def sim(use_stop: bool):
        cash = budget
        lots: list[dict] = []
        trades: list[dict] = []
        eqs: list[float] = []
        for j in range(start, n):
            b = bars[j]
            if b.get("ex_div"):
                px = bars[j - 1]["close"]
                for L in list(lots):
                    proceeds = L["sh"] * px - _comm(L["sh"] * px, fee) - L["sh"] * px * R.STAMP_TAX
                    cost = L["sh"] * L["buy"] + _comm(L["sh"] * L["buy"], fee)
                    cash += proceeds
                    trades.append({"d": b["date"], "ret": (proceeds - cost) / cost if cost else 0.0})
                    lots.remove(L)
            else:
                for L in list(lots):
                    if L["bj"] >= j:
                        continue
                    px = None
                    if use_stop and L["stop"] > 0 and b["low"] <= L["stop"]:
                        px = min(L["stop"], b["open"])
                    elif j - L["bj"] >= C_HOLD:
                        px = b["close"]
                    if px is not None:
                        proceeds = L["sh"] * px - _comm(L["sh"] * px, fee) - L["sh"] * px * R.STAMP_TAX
                        cost = L["sh"] * L["buy"] + _comm(L["sh"] * L["buy"], fee)
                        cash += proceeds
                        trades.append({"d": b["date"], "ret": (proceeds - cost) / cost if cost else 0.0})
                        lots.remove(L)
                if (j - start) % A_GAP == 0:
                    px = b["close"]
                    sh = _shares(per, px, code)
                    cost = sh * px + _comm(sh * px, fee)
                    if sh > 0 and cost <= cash + 1e-6:
                        cash -= cost
                        lots.append({"buy": px, "sh": sh, "bj": j,
                                     "stop": R.round2(px * (1 - C_STOP_PCT / 100.0))})
            eqs.append(cash + sum(L["sh"] * b["close"] for L in lots))
        if lots:
            px = bars[-1]["close"]
            for L in list(lots):
                proceeds = L["sh"] * px - _comm(L["sh"] * px, fee) - L["sh"] * px * R.STAMP_TAX
                cost = L["sh"] * L["buy"] + _comm(L["sh"] * L["buy"], fee)
                cash += proceeds
                trades.append({"d": bars[-1]["date"], "ret": (proceeds - cost) / cost if cost else 0.0})
                lots.remove(L)
        return eqs, trades

    strat_eq, trades = sim(True)
    bench_eq, _ = sim(False)
    dates = [b["date"] for b in bars[start:]]
    strat = [round(v / budget * 100.0, 2) for v in strat_eq]
    bench = [round(v / budget * 100.0, 2) for v in bench_eq]
    total_ret = strat_eq[-1] / budget - 1.0 if strat_eq else 0.0
    wins = sum(1 for t in trades if t["ret"] > 0)
    daily = {"dates": dates, "strat": strat, "bench": bench,
             "px": [round(b["close"], 2) for b in bars[start:]], "per_amt": per,
             "trades": [{"d": t["d"], "ret": round(t["ret"], 4)} for t in trades]}
    return {
        "n_trades": len(trades),
        "win_rate": (wins / len(trades)) if trades else None,
        "avg_ret": (mean(t["ret"] for t in trades)) if trades else None,
        "total_ret": total_ret,
        "max_dd": _max_dd(strat) if strat else 0.0,
        "daily": daily,
    }


# =============== B：网格交易 ===============
def build_pack_b(bars: list[dict], name: str = "", code: str = "") -> dict:
    n = len(bars)
    i = n - 1
    close = bars[i]["close"]
    pc = bars[i - 1]["close"] if i > 0 else close
    pk = {
        "mode": "B", "i": i, "date": bars[i]["date"], "close": close,
        "chg_pct": (close / pc - 1.0) * 100.0 if pc else 0.0,
        "name": name, "code": code, "board": R.board_of(code),
        "gates": [], "ok": False, "why": "",
    }

    def gate(label: str, ok: bool, text: str) -> bool:
        pk["gates"].append({"label": label, "ok": ok, "text": text})
        return ok

    if i < REVIEW_MIN_IDX:
        gate("历史数据", False, f"历史不足（{i + 1} 个交易日，需 ≥ {REVIEW_MIN_IDX + 1}）")
        pk["why"] = pk["gates"][0]["text"]
        return pk

    st = ("ST" in name.upper()) or name.startswith("退")
    gate("基本面", not st, "ST / 退市风险" if st else "非 ST")
    a = R.atr_at(bars, i)
    atr_pct = a / close * 100.0 if close else 0.0
    gate("波动", atr_pct >= B_MIN_ATR_PCT, f"ATR20 {atr_pct:.1f}% 价格（需 ≥ {B_MIN_ATR_PCT:g}%）")
    seg = bars[i - R.RANGE_N + 1:i + 1]
    low60 = min(x["low"] for x in seg)
    high60 = max(x["high"] for x in seg)
    width = high60 - low60
    w_atr = width / a if a > 0 else 0.0
    gate("区间宽度", B_W_LO <= w_atr <= B_W_HI, f"{w_atr:.1f}×ATR（合格区 {B_W_LO:g}–{B_W_HI:g}）")
    pos = (close - low60) / width if width > 0 else 0.5
    gate("位置", B_POS_LO <= pos <= B_POS_HI, f"区间位置 {pos * 100:.0f}%（中段 25–75%）")

    step = R.round2(B_STEP_K * a)
    step_pct = step / close * 100.0 if close else 0.0
    lo, hi = R.round2(low60), R.round2(high60)
    sh = _shares(B_PER, close, code)
    gate("手数", sh > 0, f"每笔 {sh:,} 股 ≈ {sh * close:,.0f} 元" if sh > 0 else "每笔 5 万不足一手")
    vd, _ = R.add_trading_days(pk["date"], B_VALID)
    pk.update({
        "atr": a, "atr_pct": atr_pct, "low60": low60, "high60": high60, "w_atr": w_atr, "pos": pos,
        "step": step, "step_pct": step_pct, "lo": lo, "hi": hi,
        "shares": sh, "amount": R.round2(sh * close), "max_lots": B_SLOTS, "max_shares": sh * B_SLOTS,
        "valid": {"D": B_VALID, "to_date": vd},
    })
    pk["ok"] = all(g["ok"] for g in pk["gates"])
    if not pk["ok"]:
        pk["why"] = next(g["text"] for g in pk["gates"] if not g["ok"])
    return pk


def review_b(bars: list[dict], fee: float = R.BASE_FEE, code: str = "", budget: float | None = None) -> dict:
    """20 交易日一期：T 日 base=收、step=0.5×ATR、区间 ±3 步；期内低买高卖、基准价随触发更新；
    T+1；到期按收盘清仓；越出区间 / 除权除息 → 结束本期。"""
    budget = R.BUDGET_TOTAL if budget is None else budget
    n = len(bars)
    start = REVIEW_MIN_IDX
    while start < n and bars[start]["date"] < REVIEW_START:
        start += 1
    empty = {"n_periods": 0, "n_traded": 0, "win_rate": None, "avg_ret": None,
             "total_ret": 0.0, "max_dd": 0.0, "triggers": 0.0, "daily": None}
    if start >= n - 2:
        return empty

    eq = budget
    dates: list[str] = []
    strat: list[float] = []
    periods: list[dict] = []

    i = start
    while i < n - 1:
        a = R.atr_at(bars, i)
        base = bars[i]["close"]
        step = R.round2(B_STEP_K * a)
        sh = _shares(B_PER, base, code)
        if step <= 0 or sh <= 0:
            i += 1
            continue
        seg = bars[i - R.RANGE_N + 1:i + 1]
        lo = min(x["low"] for x in seg)
        hi = max(x["high"] for x in seg)
        cash = eq
        lots: list[dict] = []
        trig = 0
        start_eq = eq
        last = min(i + B_VALID, n - 1)
        j = i + 1
        ended = "expiry"
        end_date = bars[i]["date"]
        while j <= last:
            b = bars[j]
            if b.get("ex_div"):
                ended = "ex_div"
                end_date = b["date"]
                break
            if b["low"] <= base - step and len(lots) < B_SLOTS:
                px = R.round2(base - step)
                cost = sh * px + _comm(sh * px, fee)
                if cash >= cost - 1e-6:
                    cash -= cost
                    lots.append({"buy": px, "sh": sh, "bj": j})
                    base = px
                    trig += 1
            for L in list(lots):
                if L["bj"] < j and b["high"] >= base + step:
                    px = R.round2(base + step)
                    cash += L["sh"] * px - _comm(L["sh"] * px, fee) - L["sh"] * px * R.STAMP_TAX
                    lots.remove(L)
                    base = px
                    trig += 1
                    break
            eq_mark = cash + sum(L["sh"] * b["close"] for L in lots)
            dates.append(b["date"])
            strat.append(eq_mark)
            end_date = b["date"]
            if b["close"] < lo or b["close"] > hi:
                ended = "range"
                break
            j += 1
        ex_px = bars[min(j, n - 1)]["close"] if ended != "expiry" else bars[last]["close"]
        for L in lots:
            cash += L["sh"] * ex_px - _comm(L["sh"] * ex_px, fee) - L["sh"] * ex_px * R.STAMP_TAX
        lots = []
        eq = cash
        pret = (eq / start_eq - 1.0) if start_eq else 0.0
        periods.append({"s": bars[i]["date"], "e": end_date, "ret": pret,
                        "trig": trig, "traded": trig > 0})
        if ended == "expiry":
            i += B_VALID
        else:
            i = j + 1
            if ended == "ex_div":
                i = j + 1

    total_ret = strat[-1] / budget - 1.0 if strat else 0.0
    traded = [p for p in periods if p["traded"]]
    wins = sum(1 for p in traded if p["ret"] > 0)
    daily = _daily_from(bars, start, budget, dates, strat)
    daily["periods"] = [{"s": p["s"], "e": p["e"], "r": round(p["ret"], 4),
                         "t": p["trig"]} for p in periods]
    return {
        "n_periods": len(periods),
        "n_traded": len(traded),
        "win_rate": (wins / len(traded)) if traded else None,
        "avg_ret": (mean(p["ret"] for p in periods)) if periods else None,
        "total_ret": total_ret,
        "max_dd": _max_dd(strat) if strat else 0.0,
        "triggers": (mean(p["trig"] for p in periods)) if periods else 0.0,
        "daily": daily,
    }
