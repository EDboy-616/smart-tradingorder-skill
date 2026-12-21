"""线路 1 · 网格交易：前置筛选 → 参数计算 → 底座口径回测。

核心口径（一创智富通 App · 网格交易）：
- 先筛选，只有全部条件通过才进入参数计算；
- 仓位按总资金百分比：每格 10%，最多 3 格（单票上限 30%），初始先买 2 格底仓（20%），避免 1 格底仓卖出一次后无货可卖导致网格提前结束；
- 初始基准价 = T 日收盘；区间 = 近 60 日高低点；每涨/跌幅度 = 0.5×ATR20 换算的两位小数百分比；
- 最小底仓 0；每次触发后基准价更新为触发价；盘中越界、最大持仓/最小底仓、除权除息、触发失败均结束；
- 20 个交易日只是人工复盘日，App 不会自动到期。
"""
from __future__ import annotations

import copy
from statistics import mean

import sto_modes as M
import sto_rule as R

# ---------- 线路 1 参数（旧参数口径） ----------
GRID_STEP_K = 0.5
GRID_RANGE_N = 60
GRID_MIN_HISTORY = 270           # 历史数据下限（需算 MA250 及其 20 日斜率、250 日涨跌）
GRID_W_LO, GRID_W_HI = 4.0, 8.0
GRID_POS_LO, GRID_POS_HI = 0.30, 0.70
GRID_MIN_ATR_PCT = 1.5
GRID_MAX_ATR_PCT = 4.5
GRID_MA_N = 250                  # 长期均线（年线）
GRID_MA_SLOPE_N = 20             # 均线斜率回看天数
GRID_MAX_MA_SLOPE = 0.01         # MA250 20 日斜率绝对值上限（1%）
GRID_MAX_MA_DEV = 0.10           # 收盘价偏离 MA250 绝对值上限（10%）
GRID_MAX_RET_250 = 0.20          # 近 250 日涨跌幅绝对值上限（20%）
GRID_ADX_N = 14
GRID_MAX_ADX = 25.0              # ADX 上限（趋势强度过滤）
GRID_MAX_TREND_60 = 0.12         # 近 60 日涨跌幅绝对值上限
GRID_CROSS_N = 20                # 穿越统计用均线
GRID_CROSS_LOOK = 60             # 穿越统计回看天数
GRID_MIN_MA20_CROSS = 4          # 近 60 日收盘穿越 MA20 次数下限
GRID_MIN_NET_STEP_PCT = 0.50     # 单格净空间下限（策略层使用；筛选层先不卡）
GRID_PER = 50000.0              # 回测内部名义每格金额（仅用于手数与回测折算，不对外展示）
GRID_SLOTS = 3
GRID_INIT_SLOTS = 2             # 初始底仓 2 格（20%），留出卖出库存，避免 1 格卖出后即断货
GRID_BUDGET = 500000.0          # 回测内部名义总资金（每格 10% = 5 万；最大 3 格 = 30%）
GRID_MIN_AMT = 1.0e8            # 近 60 日日均成交额下限（元）
GRID_POS_PCT = 0.10             # 每格仓位占总资金比例
GRID_REVIEW_D = 20              # 仅人工复盘日，不是 App 截止日期
SLIP_RATE = 0.0005              # 回测滑点估算：单边 0.05%（另设 1 分钱最小滑点）

# ---------- 基础工具 ----------
def _shares(budget: float, price: float, code: str) -> int:
    if price <= 0:
        return 0
    if code.startswith("688"):
        n = int(budget // price)
        return n if n >= R.STAR_LOT else 0
    return int(budget // price // R.LOT) * R.LOT


def _comm(amount: float, rate: float) -> float:
    return max(amount * rate, R.MIN_COMMISSION)


def _sell_fee(amount: float, rate: float) -> float:
    return _comm(amount, rate) + amount * R.STAMP_TAX


def _slip(px: float, side: str) -> float:
    d = max(0.01, R.round2(px * SLIP_RATE))
    return R.round2(px + d if side == "buy" else px - d)


def _amt60(bars: list[dict], i: int, code: str) -> float:
    mult = 1 if code.startswith("688") else 100
    lo = max(0, i - GRID_RANGE_N + 1)
    seg = bars[lo:i + 1]
    if not seg:
        return 0.0
    return sum(b["close"] * b["volume"] * mult for b in seg) / len(seg)


def _max_dd(vals: list[float]) -> float:
    if not vals:
        return 0.0
    peak = vals[0]
    dd = 0.0
    for v in vals:
        peak = max(peak, v)
        dd = min(dd, v / peak - 1.0 if peak else 0.0)
    return dd


def _ma20_crosses(bars: list[dict], i: int, n: int = 20, look: int = 60) -> int:
    """近 look 日收盘价穿越 MA20 的次数（只用到 i 及以前的数据）。"""
    if i + 1 < n:
        return 0
    start = max(n - 1, i - look + 1)
    prev = None
    cnt = 0
    for k in range(start, i + 1):
        ma = mean(x["close"] for x in bars[k - n + 1:k + 1])
        side = 1 if bars[k]["close"] >= ma else -1
        if prev is not None and side != prev:
            cnt += 1
        prev = side
    return cnt


def _adx_series(bars: list[dict], n: int = 14) -> list[float | None]:
    """Wilder ADX(n) 序列；前 2n 根为 None。"""
    out: list[float | None] = [None] * len(bars)
    if len(bars) < 2 * n + 1:
        return out
    trs: list[float] = []
    pdms: list[float] = []
    ndms: list[float] = []
    for k in range(1, len(bars)):
        h, l, pc = bars[k]["high"], bars[k]["low"], bars[k - 1]["close"]
        ph, pl = bars[k - 1]["high"], bars[k - 1]["low"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
        up, dn = h - ph, pl - l
        pdms.append(up if (up > dn and up > 0) else 0.0)
        ndms.append(dn if (dn > up and dn > 0) else 0.0)
    atr = sum(trs[:n])
    p = sum(pdms[:n])
    m = sum(ndms[:n])
    dxs: list[float] = []
    adx = None
    for day in range(n, len(bars)):
        if day > n:
            j = day - 1
            atr = atr - atr / n + trs[j]
            p = p - p / n + pdms[j]
            m = m - m / n + ndms[j]
        pdi = 100.0 * p / atr if atr else 0.0
        mdi = 100.0 * m / atr if atr else 0.0
        dx = 100.0 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) else 0.0
        dxs.append(dx)
        if len(dxs) == n:
            adx = sum(dxs) / n
            out[day] = adx
        elif len(dxs) > n and adx is not None:
            adx = (adx * (n - 1) + dx) / n
            out[day] = adx
    return out


# ---------- 前置筛选（不通过就不计算网格参数） ----------
def _grid_cost_pct(price: float, sh: int) -> float:
    """按当前价估算一格往返成本（佣金 + 印花税 + 双边滑点）占本金比例。"""
    if price <= 0 or sh <= 0:
        return 0.0
    buy_fill = _slip(price, "buy")
    sell_fill = _slip(price, "sell")
    buy_amt = buy_fill * sh
    sell_amt = sell_fill * sh
    fee = _comm(buy_amt, R.BASE_FEE) + _sell_fee(sell_amt, R.BASE_FEE)
    slip = (buy_fill - sell_fill) * sh
    return (fee + slip) / (price * sh) * 100.0


def screen_grid_at(bars: list[dict], i: int, name: str = "", code: str = "",
                   adx14: float | None = None) -> dict:
    gates: list[dict] = []

    def gate(label: str, ok: bool, text: str) -> bool:
        gates.append({"label": label, "ok": bool(ok), "text": text})
        return bool(ok)

    if i < 0 or i >= len(bars):
        return {"ok": False, "gates": [{"label": "历史数据", "ok": False, "text": "无行情数据"}],
                "why": "无行情数据", "vals": None}

    if i + 1 < GRID_MIN_HISTORY:
        txt = f"历史不足（{i + 1} 个交易日，需 ≥ {GRID_MIN_HISTORY}）"
        gate("历史数据", False, txt)
        return {"ok": False, "gates": gates, "why": txt, "vals": None}

    gate("历史数据", True, f"{i + 1} 个交易日")

    close = bars[i]["close"]
    st = ("ST" in name.upper()) or name.startswith("退")
    vol = float(bars[i].get("volume") or 0.0)
    if st:
        gate("风险标记", False, "ST / 退市风险")
    elif vol <= 0:
        gate("风险标记", False, "最新交易日无成交（停牌）")
    else:
        gate("风险标记", True, "非 ST · 正常交易")

    # 长期横盘：250 日涨跌不大、价格贴近年线、年线本身走平
    ma_now = mean(x["close"] for x in bars[i - GRID_MA_N + 1:i + 1])
    prev_end = i - GRID_MA_SLOPE_N
    ma_prev = mean(x["close"] for x in bars[prev_end - GRID_MA_N + 1:prev_end + 1])
    c250 = bars[i - 250]["close"]
    ret250 = close / c250 - 1.0 if c250 > 0 else 0.0
    ma_dev = close / ma_now - 1.0 if ma_now > 0 else 0.0
    ma_slope = ma_now / ma_prev - 1.0 if ma_prev > 0 else 0.0
    gate("长期横盘",
         abs(ret250) <= GRID_MAX_RET_250 and abs(ma_dev) <= GRID_MAX_MA_DEV
         and abs(ma_slope) <= GRID_MAX_MA_SLOPE,
         f"250日涨跌 {ret250 * 100:+.1f}% · 收/MA{GRID_MA_N} {ma_dev * 100:+.1f}% · "
         f"{GRID_MA_SLOPE_N}日斜率 {ma_slope * 100:+.1f}%"
         f"（需 |涨跌|≤{GRID_MAX_RET_250 * 100:g}%、|偏离|≤{GRID_MAX_MA_DEV * 100:g}%、"
         f"|斜率|≤{GRID_MAX_MA_SLOPE * 100:g}%）")

    # 震荡强度：ADX14 ≤ 25，且近 60 日涨跌幅绝对值 ≤ 12%
    c60 = bars[i - 60]["close"] if i >= 60 else bars[0]["close"]
    ret60 = close / c60 - 1.0 if c60 > 0 else 0.0
    if adx14 is None:
        adx14 = _adx_series(bars[:i + 1], GRID_ADX_N)[-1]
    adx_txt = f"{adx14:.1f}" if adx14 is not None else "—"
    gate("震荡强度", adx14 is not None and adx14 <= GRID_MAX_ADX and abs(ret60) <= GRID_MAX_TREND_60,
         f"ADX{GRID_ADX_N} {adx_txt} · 60日 {ret60 * 100:+.1f}%"
         f"（需 ADX≤{GRID_MAX_ADX:g}，|涨跌|≤{GRID_MAX_TREND_60 * 100:g}%）")

    a = R.atr_at(bars, i)
    atr_pct = a / close * 100.0 if close > 0 else 0.0
    gate("波动适中", GRID_MIN_ATR_PCT <= atr_pct <= GRID_MAX_ATR_PCT,
         f"ATR20 {atr_pct:.1f}%（需 {GRID_MIN_ATR_PCT:g}–{GRID_MAX_ATR_PCT:g}%）")

    seg = bars[i - GRID_RANGE_N + 1:i + 1]
    low60 = min(x["low"] for x in seg)
    high60 = max(x["high"] for x in seg)
    width = high60 - low60
    w_atr = width / a if a > 0 else 0.0
    pos = (close - low60) / width if width > 0 else 0.5
    gate("区间结构", GRID_W_LO <= w_atr <= GRID_W_HI and GRID_POS_LO <= pos <= GRID_POS_HI,
         f"{w_atr:.1f}×ATR · 位置 {pos * 100:.0f}%（宽度 {GRID_W_LO:g}–{GRID_W_HI:g}×ATR，"
         f"位置 {GRID_POS_LO * 100:g}–{GRID_POS_HI * 100:g}%）")

    crosses = _ma20_crosses(bars, i, GRID_CROSS_N, GRID_CROSS_LOOK)
    gate("来回穿越", crosses >= GRID_MIN_MA20_CROSS,
         f"近60日穿越MA{GRID_CROSS_N} {crosses} 次（需 ≥{GRID_MIN_MA20_CROSS} 次）")

    amt60 = _amt60(bars, i, code)
    gate("流动性", amt60 >= GRID_MIN_AMT,
         f"近60日日均成交额 {amt60 / 1e8:.1f} 亿（需 ≥ {GRID_MIN_AMT / 1e8:g} 亿）")

    # 单格空间属于策略层，筛选阶段只计算进 vals，不参与通过与否
    sh = _shares(GRID_PER, close, code)
    lot_shares = R.STAR_LOT if code.startswith("688") else R.LOT
    cost_sh = sh if sh > 0 else lot_shares
    step = R.round2(GRID_STEP_K * a)
    step_pct = round(step / close * 100.0, 2) if close > 0 else 0.0
    cost_pct = _grid_cost_pct(close, cost_sh)
    net_step_pct = round(step_pct - cost_pct, 2)

    ok = all(g["ok"] for g in gates)
    why = "" if ok else next(g["text"] for g in gates if not g["ok"])
    vals = {
        "atr": a, "atr_pct": atr_pct, "low60": low60, "high60": high60,
        "width": width, "w_atr": w_atr, "pos": pos, "amt60": amt60, "shares": sh,
        "ret60": ret60, "ret250": ret250, "ma250": ma_now, "ma250_slope": ma_slope,
        "ma_dev": ma_dev, "crosses": crosses, "adx14": adx14,
        "step_pct": step_pct, "cost_pct": cost_pct, "net_step_pct": net_step_pct,
    }
    return {"ok": ok, "gates": gates, "why": why, "vals": vals}


def build_pack_grid(bars: list[dict], name: str = "", code: str = "") -> dict:
    """先跑前置筛选；只有 all(gates) 通过，才计算网格参数。"""
    n = len(bars)
    i = n - 1
    close = bars[i]["close"] if i >= 0 else 0.0
    pc = bars[i - 1]["close"] if i > 0 else close
    pk = {
        "mode": "G", "i": i, "date": bars[i]["date"] if i >= 0 else "",
        "close": close, "chg_pct": (close / pc - 1.0) * 100.0 if pc else 0.0,
        "name": name, "code": code, "board": R.board_of(code),
        "gates": [], "ok": False, "why": "",
    }
    scr = screen_grid_at(bars, i, name, code)
    pk["screen"] = scr
    pk["gates"] = scr["gates"]
    if not scr["ok"]:
        pk["why"] = scr["why"]
        return pk

    vals = scr["vals"]
    a = vals["atr"]
    lo = R.round2(vals["low60"])
    hi = R.round2(vals["high60"])
    step = R.round2(GRID_STEP_K * a)
    step_pct = round(step / close * 100.0, 2) if close > 0 else 0.0
    cost_pct = float(vals.get("cost_pct") or 0.0)
    net_step_pct = round(step_pct - cost_pct, 2)
    # 策略层：单格扣费后净空间不足，不进入参数与回测
    if net_step_pct < GRID_MIN_NET_STEP_PCT:
        pk["stage"] = "strategy"
        pk["why"] = (f"单格净空间 {net_step_pct:.2f}% 不足（需 ≥ {GRID_MIN_NET_STEP_PCT:g}%："
                     f"步长 {step_pct:.2f}% − 单格成本 {cost_pct:.2f}%）")
        pk.update({
            "atr": a, "atr_pct": vals["atr_pct"], "lo": lo, "hi": hi,
            "step": step, "step_pct": step_pct,
            "cost_pct": cost_pct, "net_step_pct": net_step_pct,
        })
        return pk
    # 用最终显示的两位小数百分比反推首档触发价，保证卡片与 App 输入一致
    down_px = R.round2(close * (1.0 - step_pct / 100.0))
    up_px = R.round2(close * (1.0 + step_pct / 100.0))
    sh = int(vals["shares"])
    max_shares = sh * GRID_SLOTS
    lot_shares = R.STAR_LOT if code.startswith("688") else R.LOT
    min_capital = lot_shares * close / GRID_POS_PCT if close > 0 else 0.0
    review_date, _ = R.add_trading_days(pk["date"], GRID_REVIEW_D)
    pk.update({
        "atr": a, "atr_pct": vals["atr_pct"], "lo": lo, "hi": hi,
        "w_atr": vals["w_atr"], "pos": vals["pos"], "amt60": vals["amt60"],
        "step": step, "step_pct": step_pct, "base": close,
        "cost_pct": cost_pct, "net_step_pct": net_step_pct,
        "down_px": down_px, "up_px": up_px,
        "shares": sh, "amount": R.round2(sh * close),
        "pos_pct": GRID_POS_PCT * 100.0, "max_pos_pct": GRID_POS_PCT * 100.0 * GRID_SLOTS,
        "lot_shares": lot_shares, "min_capital": round(min_capital, 2),
        "per_amount": GRID_PER, "init_slots": GRID_INIT_SLOTS,
        "init_pct": GRID_POS_PCT * 100.0 * GRID_INIT_SLOTS,
        "init_shares": sh * GRID_INIT_SLOTS, "init_amount": R.round2(sh * GRID_INIT_SLOTS * close),
        "max_lots": GRID_SLOTS, "max_shares": max_shares, "min_shares": 0,
        "review_days": GRID_REVIEW_D, "review_date": review_date,
        "budget": GRID_BUDGET,
    })
    pk["ok"] = True
    return pk


# ---------- 底座口径回测 ----------
def _clone_state(s: dict) -> dict:
    return {
        "cash": s["cash"],
        "base": s["base"],
        "term": False,
        "reason": "",
        "end_d": "",
        "lots": copy.deepcopy(s["lots"]),
        "sh": s["sh"], "lo": s["lo"], "hi": s["hi"], "pct": s["pct"],
        "max_shares": s["max_shares"], "min_pos": s["min_pos"],
        "start_d": s.get("start_d", ""),
    }


def _do_buy(s: dict, trig: float, j: int, date: str, fee: float,
            sh: int, max_shares: int, new_orders: list[dict]) -> None:
    if len(s["lots"]) * sh + sh > max_shares + 1e-9:
        s["term"] = True
        s["reason"] = "max_pos"
        s["end_d"] = date
        return
    fill = _slip(trig, "buy")
    amount = fill * sh
    f = _comm(amount, fee)
    if s["cash"] + 1e-6 < amount + f:
        s["term"] = True
        s["reason"] = "fail_cash"
        s["end_d"] = date
        return
    s["cash"] -= amount + f
    s["lots"].append({"sh": sh, "cost": amount + f, "bj": j, "buy_d": date, "buy_px": fill})
    s["base"] = trig
    new_orders.append({"d": date, "side": "B", "kind": "grid", "amt": amount, "fee": f})


def _do_sell(s: dict, trig: float, j: int, date: str, fee: float,
             sh: int, min_pos: int, new_orders: list[dict], new_trades: list[dict]) -> None:
    holdings = len(s["lots"]) * sh
    if holdings - sh < min_pos - 1e-9:
        s["term"] = True
        s["reason"] = "min_pos"
        s["end_d"] = date
        return
    idx = next((k for k, lot in enumerate(s["lots"]) if lot["bj"] < j), None)
    if idx is None:
        s["term"] = True
        s["reason"] = "fail_t1"
        s["end_d"] = date
        return
    fill = _slip(trig, "sell")
    amount = fill * sh
    f = _sell_fee(amount, fee)
    s["cash"] += amount - f
    lot = s["lots"].pop(idx)
    profit = amount - f - lot["cost"]
    new_orders.append({"d": date, "side": "S", "kind": "grid", "amt": amount, "fee": f})
    new_trades.append({
        "d": date, "buy_d": lot["buy_d"], "sell_d": date, "net": profit,
        "ret": (profit / lot["cost"]) if lot["cost"] else 0.0,
    })
    s["base"] = trig


def _move_down(s: dict, target: float, lo: float, pct: float, j: int, date: str,
               fee: float, sh: int, max_shares: int,
               new_orders: list[dict], new_trades: list[dict]) -> None:
    while not s["term"]:
        trig = R.round2(s["base"] * (1.0 - pct / 100.0))
        if trig <= 0 or trig <= lo + 1e-9:
            break
        if target <= trig + 1e-9:
            prev = s["base"]
            _do_buy(s, trig, j, date, fee, sh, max_shares, new_orders)
            if s["term"] or s["base"] >= prev - 1e-9:
                break
        else:
            break
    if target < lo - 1e-9 and not s["term"]:
        s["term"] = True
        s["reason"] = "range"
        s["end_d"] = date


def _move_up(s: dict, target: float, hi: float, pct: float, j: int, date: str,
             fee: float, sh: int, min_pos: int,
             new_orders: list[dict], new_trades: list[dict]) -> None:
    while not s["term"]:
        trig = R.round2(s["base"] * (1.0 + pct / 100.0))
        if trig > hi + 1e-9:
            break
        if target >= trig - 1e-9:
            prev = s["base"]
            _do_sell(s, trig, j, date, fee, sh, min_pos, new_orders, new_trades)
            if s["term"] or s["base"] <= prev + 1e-9:
                break
        else:
            break
    if target > hi + 1e-9 and not s["term"]:
        s["term"] = True
        s["reason"] = "range"
        s["end_d"] = date


def _sim_day(start_state: dict, points: list[float], lo: float, hi: float, pct: float,
             j: int, date: str, fee: float, sh: int, max_shares: int, min_pos: int) -> tuple[dict, list, list]:
    s = _clone_state(start_state)
    new_orders: list[dict] = []
    new_trades: list[dict] = []
    if points[0] < lo - 1e-9 or points[0] > hi + 1e-9:
        s["term"] = True
        s["reason"] = "range"
        s["end_d"] = date
        return s, new_orders, new_trades
    cur = points[0]
    for target in points[1:]:
        if s["term"]:
            break
        if target < cur - 1e-12:
            _move_down(s, target, lo, pct, j, date, fee, sh, max_shares, new_orders, new_trades)
        elif target > cur + 1e-12:
            _move_up(s, target, hi, pct, j, date, fee, sh, min_pos, new_orders, new_trades)
        cur = target
    return s, new_orders, new_trades


def review_grid(bars: list[dict], name: str = "", code: str = "",
                fee: float = R.BASE_FEE, budget: float = GRID_BUDGET) -> dict:
    """从 2023-01-03 起按筛选后的网格周期滚动回测（日线保守估算）。

    规则：只有 pre-screen 通过的 T 日收盘才建网格并先买 2 格底仓（20%），
    最多 3 格（30%）；净值以总资金为基准（每格 10%）。
    之后按 App 底座运行：盘中触及区间外/最大持仓/最小底仓/除权/触发失败即结束；
    结束不自动卖，回测按次日开盘人工清仓（含滑点与费用）；空仓后再等下一次筛选通过。
    20 交易日只作人工复盘，不做强制清仓。
    """
    n = len(bars)
    adx_ser = _adx_series(bars, GRID_ADX_N)
    start = R.REVIEW_MIN_IDX
    while start < n and bars[start]["date"] < R.REVIEW_START:
        start += 1
    empty_daily = {
        "dates": [], "strat": [], "bench": [], "px": [], "trades": [], "orders": [],
    }
    if start >= n - 2:
        return {
            "n_pairs": 0, "n_buys": 0, "n_sells": 0, "win_rate": None, "avg_ret": None,
            "total_ret": 0.0, "max_dd": 0.0, "fees_total": 0.0, "orders_count": 0,
            "cycles": 0, "term_reasons": {}, "daily": empty_daily,
        }

    idle_cash = float(budget)
    grid = None
    pending_exit = False
    orders: list[dict] = []
    trades: list[dict] = []
    term_reasons: dict[str, int] = {}
    cycles = 0
    dates: list[str] = []
    strat: list[float] = []

    def record_order(d: str, side: str, kind: str, amount: float, f: float) -> None:
        orders.append({"d": d, "side": side, "kind": kind, "amt": amount, "fee": f})

    for j in range(start, n):
        b = bars[j]
        ended_today = False

        # 上一周期已失效：次日开盘人工清仓（App 不代卖）
        if pending_exit and grid is not None:
            lots = grid["lots"]
            if lots:
                total_sh = sum(l["sh"] for l in lots)
                fill = _slip(b["open"], "sell")
                amount = fill * total_sh
                f = _sell_fee(amount, fee)
                grid["cash"] += amount - f
                record_order(b["date"], "S", "manual_exit", amount, f)
                grid["lots"] = []
            idle_cash = grid["cash"]
            grid = None
            pending_exit = False
            ended_today = True

        if grid is not None:
            if b.get("ex_div"):
                holdings = len(grid["lots"]) * grid["sh"]
                div = (b.get("div_cash") or 0.0) * holdings
                if div:
                    grid["cash"] += div
                grid["term"] = True
                grid["reason"] = "ex_div"
                grid["end_d"] = b["date"]
                term_reasons["ex_div"] = term_reasons.get("ex_div", 0) + 1
                cycles += 1
                ended_today = True
                if holdings > 0:
                    pending_exit = True
                else:
                    idle_cash = grid["cash"]
                    grid = None
            else:
                path_a = [b["open"], b["low"], b["high"], b["close"]]
                path_b = [b["open"], b["high"], b["low"], b["close"]]
                sa, oa, ta = _sim_day(grid, path_a, grid["lo"], grid["hi"], grid["pct"],
                                      j, b["date"], fee, grid["sh"], grid["max_shares"], grid["min_pos"])
                sb, ob, tb = _sim_day(grid, path_b, grid["lo"], grid["hi"], grid["pct"],
                                      j, b["date"], fee, grid["sh"], grid["max_shares"], grid["min_pos"])
                eqa = sa["cash"] + len(sa["lots"]) * grid["sh"] * b["close"]
                eqb = sb["cash"] + len(sb["lots"]) * grid["sh"] * b["close"]
                score_a = (round(eqa, 4), -1 if sa["term"] else 0)
                score_b = (round(eqb, 4), -1 if sb["term"] else 0)
                if score_a <= score_b:
                    grid, new_orders, new_trades = sa, oa, ta
                else:
                    grid, new_orders, new_trades = sb, ob, tb
                for o in new_orders:
                    record_order(o["d"], o["side"], o["kind"], o["amt"], o["fee"])
                trades.extend(new_trades)
                if grid["term"]:
                    why = grid["reason"]
                    term_reasons[why] = term_reasons.get(why, 0) + 1
                    cycles += 1
                    ended_today = True
                    if len(grid["lots"]) * grid["sh"] > 0:
                        pending_exit = True
                    else:
                        idle_cash = grid["cash"]
                        grid = None

        # 空仓：只有当天筛选全部通过才建新网格，且先买 2 格底仓（20%）
        if grid is None and not ended_today and j < n - 1:
            scr = screen_grid_at(bars, j, name, code, adx14=adx_ser[j])
            if scr["ok"]:
                vals = scr["vals"]
                sh = int(vals["shares"])
                close = b["close"]
                step_pct_j = round(R.round2(GRID_STEP_K * vals["atr"]) / close * 100.0, 2)
                net_step_j = step_pct_j - float(vals.get("cost_pct") or 0.0)
                if sh > 0 and net_step_j >= GRID_MIN_NET_STEP_PCT:
                    buy_px = _slip(close, "buy")
                    init_sh = sh * GRID_INIT_SLOTS
                    amount = buy_px * init_sh
                    f = _comm(amount, fee)
                    if idle_cash + 1e-6 >= amount + f:
                        idle_cash -= amount + f
                        record_order(b["date"], "B", "setup", amount, f)
                        per_lot_cost = (amount + f) / GRID_INIT_SLOTS
                        init_lots = [
                            {"sh": sh, "cost": per_lot_cost, "bj": j,
                             "buy_d": b["date"], "buy_px": buy_px}
                            for _ in range(GRID_INIT_SLOTS)
                        ]
                        grid = {
                            "cash": idle_cash,
                            "lots": init_lots,
                            "base": close,
                            "lo": R.round2(vals["low60"]),
                            "hi": R.round2(vals["high60"]),
                            "pct": round(R.round2(GRID_STEP_K * vals["atr"]) / close * 100.0, 2),
                            "sh": sh,
                            "max_shares": sh * GRID_SLOTS,
                            "min_pos": 0,
                            "start_d": b["date"],
                            "term": False,
                            "reason": "",
                            "end_d": "",
                        }
                        idle_cash = 0.0

        if grid is not None:
            eq = grid["cash"] + len(grid["lots"]) * grid["sh"] * b["close"]
        else:
            eq = idle_cash
        dates.append(b["date"])
        strat.append(round(eq / budget * 100.0, 2))

    strat_vals = strat
    total_ret = (strat_vals[-1] / strat_vals[0] - 1.0) if strat_vals and strat_vals[0] else 0.0
    wins = sum(1 for t in trades if t["net"] > 0)
    win_rate = (wins / len(trades)) if trades else None
    avg_ret = mean(t["ret"] for t in trades) if trades else None
    fees_total = sum(o["fee"] for o in orders)
    by_date_strat = {d: s for d, s in zip(dates, strat_vals)}
    # 与 bars[start:] 对齐（日期一一对应，无需补洞）
    bench = M._bench_daily(bars, start)
    px = [R.round2(b["close"]) for b in bars[start:]]
    daily = {
        "dates": dates,
        "strat": strat_vals,
        "bench": bench,
        "px": px,
        "trades": [{"d": t["d"], "ret": round(t["ret"], 4)} for t in trades],
        "orders": [{"d": o["d"], "side": o["side"], "amt": round(o["amt"], 2), "f": round(o["fee"], 2)} for o in orders],
    }
    return {
        "n_pairs": len(trades),
        "n_buys": sum(1 for o in orders if o["side"] == "B"),
        "n_sells": sum(1 for o in orders if o["side"] == "S"),
        "win_rate": win_rate,
        "avg_ret": avg_ret,
        "total_ret": total_ret,
        "max_dd": _max_dd(strat_vals),
        "fees_total": fees_total,
        "orders_count": len(orders),
        "cycles": cycles,
        "term_reasons": term_reasons,
        "daily": daily,
        "periods": [],
    }