"""线路 1 · 网格交易：4 条初筛硬门槛 → 自适应等比网格参数 → 底座口径回测。

核心口径（一创智富通 App · 网格交易）：
- 先过 4 条初筛硬门槛（历史数据 / 风险标记 / 流动性 / 长期趋势含波动），全部通过才进入参数计算；其余指标只作参考展示；
- 120 日箱体定区间与格数：lo/hi = 近 120 日最低/最高，N = clamp(round(箱宽/ATR20), 6, 10)；
- 步长 = round2(1.0×ATR20)，换算为两位小数百分比；每格资金 = 总资金×30%÷N；
- 每笔股数按整手向下取整；初始底仓按现价到上沿的格数，夹在 2 格到 floor(N/2) 格；最大持仓 N 格；最小底仓 0；
- 初始基准价 = T 日收盘；策略层校验单格净空间 ≥0.5%，区间宽度需 ≥5×ATR20；
- 底座内更新：每次触发后基准价更新为当时最新价，不做倍数委托；跳空按开盘最新价只触发一次并重置基准；
- 盘后续网：上破/卖空结束→次日按最新 120 日箱体滚动；下破/满仓结束→收盘站回旧 lo 或冷却满 15 个交易日后重开；
  除权次日重算；触发失败暂停自动续网；20 交易日只是人工复盘日，App 不会自动到期。
- 回测窗口：最新交易日前推 5 年（历史不足 5 年取满足 270 根预热后的最早交易日）；
  回测图同步画持有对照（回测起点收盘买入并一直持有到期末，含现金分红，起点=100）。
"""
from __future__ import annotations

import copy
import datetime as _dt
import math
from statistics import mean

import sto_modes as M
import sto_rule as R

# ---------- 线路 1 参数（v3.12 自适应网格口径） ----------
GRID_BOX_N = 120                # 箱体窗口：近 120 个交易日高低点
GRID_RANGE_N = 60               # 仅用于初筛参考指标的区间/位置与 60 日均额
GRID_N_MIN = 6                  # 动态格数下限
GRID_N_MAX = 10                 # 动态格数上限（十等分法上限）
GRID_TOTAL_POS = 0.30           # 单票网格总预算占总资金比例（最大暴露 30%）
GRID_ATR_K = 1.0                # 步长 = 1.0×ATR20
GRID_MIN_WIDTH_ATR = 5.0        # 箱体宽度下限（至少放得进 5 个 ATR 步长）
GRID_COOLDOWN_D = 15            # 下破/满仓后的最长冷却交易日数
GRID_MIN_HISTORY = 270           # 历史数据下限（需算 MA250 及其 20 日斜率、250 日涨跌）
GRID_MIN_ATR_PCT = 1.5
GRID_MAX_ATR_PCT = 5.0
GRID_MA_N = 250                  # 长期均线（年线）
GRID_MA_SLOPE_N = 20             # 均线斜率回看天数
GRID_MAX_MA_SLOPE = 0.015        # MA250 20 日斜率绝对值上限（1.5%）
GRID_MAX_MA_DEV = 0.12           # 收盘价偏离 MA250 绝对值上限（12%）
GRID_MAX_RET_250 = 0.25          # 近 250 日涨跌幅绝对值上限（25%）
GRID_ADX_N = 14                  # 仅参考指标：ADX14
GRID_CROSS_N = 20                # 仅参考指标：穿越统计用均线
GRID_CROSS_LOOK = 60             # 仅参考指标：穿越统计回看天数
GRID_MIN_NET_STEP_PCT = 0.50     # 单格净空间下限（策略层使用，不属于初筛）
GRID_BACKTEST_YEARS = 5         # 回测窗口：最新交易日往前 5 年；历史不足时取满足预热后的最长区间
GRID_BUDGET = 500000.0          # 回测/页面示例内部总资金（每格金额 = 总资金×30%÷N）
GRID_MIN_AMT = 1.0e8            # 近 60 日日均成交额下限（元）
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


# ---------- 初筛硬门槛（4 条；不通过就不计算网格参数） ----------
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

    amt60 = _amt60(bars, i, code)
    gate("流动性", amt60 >= GRID_MIN_AMT,
         f"近60日日均成交额 {amt60 / 1e8:.1f} 亿（需 ≥ {GRID_MIN_AMT / 1e8:g} 亿）")

    # 第 4 条硬门槛：长期趋势平稳 + 波动适中（阈值已放宽：25% / 12% / 1.5% / ATR 1.5–5.0%）
    ma_now = mean(x["close"] for x in bars[i - GRID_MA_N + 1:i + 1])
    prev_end = i - GRID_MA_SLOPE_N
    ma_prev = mean(x["close"] for x in bars[prev_end - GRID_MA_N + 1:prev_end + 1])
    c250 = bars[i - 250]["close"]
    ret250 = close / c250 - 1.0 if c250 > 0 else 0.0
    ma_dev = close / ma_now - 1.0 if ma_now > 0 else 0.0
    ma_slope = ma_now / ma_prev - 1.0 if ma_prev > 0 else 0.0
    a = R.atr_at(bars, i)
    atr_pct = a / close * 100.0 if close > 0 else 0.0
    gate("长期趋势",
         abs(ret250) <= GRID_MAX_RET_250 and abs(ma_dev) <= GRID_MAX_MA_DEV
         and abs(ma_slope) <= GRID_MAX_MA_SLOPE
         and GRID_MIN_ATR_PCT <= atr_pct <= GRID_MAX_ATR_PCT,
         f"250日涨跌 {ret250 * 100:+.1f}% · 收/MA{GRID_MA_N} {ma_dev * 100:+.1f}% · "
         f"{GRID_MA_SLOPE_N}日斜率 {ma_slope * 100:+.1f}% · ATR20 {atr_pct:.1f}%"
         f"（需 |涨跌|≤{GRID_MAX_RET_250 * 100:g}%、|偏离|≤{GRID_MAX_MA_DEV * 100:g}%、"
         f"|斜率|≤{GRID_MAX_MA_SLOPE * 100:g}%、ATR {GRID_MIN_ATR_PCT:g}–{GRID_MAX_ATR_PCT:g}%）")

    # —— 以下仅作参考指标展示，不参与初筛通过与否 ——
    c60 = bars[i - 60]["close"] if i >= 60 else bars[0]["close"]
    ret60 = close / c60 - 1.0 if c60 > 0 else 0.0
    if adx14 is None:
        adx14 = _adx_series(bars[:i + 1], GRID_ADX_N)[-1]
    seg = bars[i - GRID_RANGE_N + 1:i + 1]
    low60 = min(x["low"] for x in seg)
    high60 = max(x["high"] for x in seg)
    width = high60 - low60
    w_atr = width / a if a > 0 else 0.0
    pos = (close - low60) / width if width > 0 else 0.5
    crosses = _ma20_crosses(bars, i, GRID_CROSS_N, GRID_CROSS_LOOK)

    ok = all(g["ok"] for g in gates)
    why = "" if ok else next(g["text"] for g in gates if not g["ok"])

    vals = {
        "atr": a, "atr_pct": atr_pct, "low60": low60, "high60": high60,
        "width": width, "w_atr": w_atr, "pos": pos, "amt60": amt60,
        "ret60": ret60, "ret250": ret250, "ma250": ma_now, "ma250_slope": ma_slope,
        "ma_dev": ma_dev, "crosses": crosses, "adx14": adx14,
    }
    return {"ok": ok, "gates": gates, "why": why, "vals": vals}


def _clamp_int(x: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, x))


def compute_grid_plan(bars: list[dict], i: int, code: str = "", budget: float = GRID_BUDGET,
                      vals: dict | None = None, name: str = "",
                      adx14: float | None = None) -> dict:
    """按 v3.12 自适应等比网格公式计算单期参数（可被页面、回测、批量筛选复用）。

    信号日 T = i 收盘；区间取近 120 日高低点；格数 N = clamp(round(箱宽/ATR20), 6, 10)；
    步长 = round2(1.0×ATR20)，步长% = round(步长/收盘×100, 2)；每格资金 = 总资金×30%÷N；
    每笔股数按整手向下取整；初始底仓 = clamp(ceil(ln(hi/close)/ln(1+步长%)), 2, floor(N/2))。
    失败返回 ok=False（stage='screen' 初筛未过 / stage='strategy' 策略层未过）与原因。
    """
    if vals is None:
        scr = screen_grid_at(bars, i, name, code, adx14=adx14)
        if not scr["ok"]:
            return {"ok": False, "stage": "screen", "why": scr["why"], "screen": scr}
        vals = scr["vals"]
    if i < 0 or i >= len(bars):
        return {"ok": False, "stage": "strategy", "why": "无行情数据"}
    if i + 1 < GRID_BOX_N:
        return {"ok": False, "stage": "strategy",
                "why": f"历史不足 {GRID_BOX_N} 个交易日，无法取 {GRID_BOX_N} 日箱体"}

    close = float(bars[i]["close"])
    date = bars[i]["date"]
    a = float(vals.get("atr") or R.atr_at(bars, i))
    base_info = {
        "ok": False, "stage": "strategy", "base": close, "close": close, "date": date,
        "atr": a, "atr_pct": (a / close * 100.0) if close > 0 else 0.0,
        "box_n": GRID_BOX_N, "budget": budget, "why": "",
    }
    if close <= 0 or a <= 0:
        base_info["why"] = "收盘价或 ATR20 无效"
        return base_info

    seg = bars[i - GRID_BOX_N + 1:i + 1]
    lo = R.round2(min(x["low"] for x in seg))
    hi = R.round2(max(x["high"] for x in seg))
    width = hi - lo
    w_atr = width / a if a > 0 else 0.0
    box_pos = (close - lo) / width if width > 0 else 0.5
    base_info.update({"lo": lo, "hi": hi, "width": width, "w_atr_box": w_atr, "box_pos": box_pos})

    if lo <= 0 or width <= 0:
        base_info["why"] = f"{GRID_BOX_N} 日箱体无效（{lo:.2f}–{hi:.2f}）"
        return base_info
    if w_atr + 1e-9 < GRID_MIN_WIDTH_ATR:
        base_info["why"] = (f"{GRID_BOX_N} 日箱体 {lo:.2f}–{hi:.2f} 仅 {w_atr:.1f}×ATR20"
                            f"（需 ≥ {GRID_MIN_WIDTH_ATR:g}×ATR，区间太窄放不进一张网）")
        return base_info

    step = R.round2(GRID_ATR_K * a)
    if step <= 0:
        base_info["why"] = "ATR20 步长不足 0.01 元"
        return base_info
    step_pct = R.round2(step / close * 100.0)
    if step_pct <= 0:
        base_info["why"] = "步长百分比不足 0.01%"
        return base_info

    n_raw = width / a
    n = _clamp_int(int(math.floor(n_raw + 0.5 + 1e-12)), GRID_N_MIN, GRID_N_MAX)
    slot_amt = budget * GRID_TOTAL_POS / n
    shares = _shares(slot_amt, close, code)
    lot_shares = R.STAR_LOT if code.startswith("688") else R.LOT
    base_info.update({
        "n": n, "grid_n": n, "n_raw": round(n_raw, 3), "max_lots": n,
        "step": step, "step_pct": step_pct, "slot_amt": round(slot_amt, 2),
        "shares": shares, "lot_shares": lot_shares,
        "pos_pct": R.round2(GRID_TOTAL_POS * 100.0 / n),
    })
    if shares <= 0:
        base_info["why"] = (f"每格预算 {slot_amt:,.0f} 元不足 1 手"
                            f"（{lot_shares} 股×{close:.2f} 元）")
        return base_info

    cost_pct = _grid_cost_pct(close, shares)
    net_step_pct = round(step_pct - cost_pct, 2)
    base_info.update({"cost_pct": cost_pct, "net_step_pct": net_step_pct})
    if net_step_pct < GRID_MIN_NET_STEP_PCT:
        base_info["why"] = (f"单格净空间 {net_step_pct:.2f}% 不足（需 ≥ {GRID_MIN_NET_STEP_PCT:g}%："
                            f"步长 {step_pct:.2f}% − 每笔 {shares:,} 股成本 {cost_pct:.2f}%）")
        return base_info

    if hi > close and step_pct > 0:
        up_steps = int(math.ceil(math.log(hi / close) / math.log(1.0 + step_pct / 100.0) - 1e-9))
    else:
        up_steps = 0
    max_init = max(2, n // 2)
    init_slots = _clamp_int(up_steps, 2, max_init)

    init_shares = shares * init_slots
    max_shares = shares * n
    amount = R.round2(shares * close)
    init_amount = R.round2(init_shares * close)
    max_amount = R.round2(max_shares * close)
    slot_pct = R.round2(amount / budget * 100.0) if budget > 0 else 0.0
    init_pct = R.round2(init_amount / budget * 100.0) if budget > 0 else 0.0
    max_pos_pct = R.round2(max_amount / budget * 100.0) if budget > 0 else 0.0
    min_capital = R.round2(lot_shares * close * n / GRID_TOTAL_POS) if close > 0 else 0.0
    down_px = R.round2(close * (1.0 - step_pct / 100.0))
    up_px = R.round2(close * (1.0 + step_pct / 100.0))
    review_date, _ = R.add_trading_days(date, GRID_REVIEW_D)

    base_info.update({
        "ok": True, "stage": "ok", "why": "",
        "shares": shares, "amount": amount, "slot_pct": slot_pct,
        "cost_pct": cost_pct, "net_step_pct": net_step_pct,
        "up_steps": up_steps, "init_slots": init_slots,
        "init_shares": init_shares, "init_amount": init_amount, "init_pct": init_pct,
        "max_shares": max_shares, "max_amount": max_amount, "max_pos_pct": max_pos_pct,
        "min_shares": 0, "min_capital": min_capital,
        "down_px": down_px, "up_px": up_px,
        "review_days": GRID_REVIEW_D, "review_date": review_date,
        "per_amount": round(slot_amt, 2),
    })
    return base_info


def build_pack_grid(bars: list[dict], name: str = "", code: str = "") -> dict:
    """先跑 4 条初筛硬门槛；只有 all(gates) 通过，才计算 v3.12 自适应网格参数。"""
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
        pk["stage"] = "screen"
        pk["why"] = scr["why"]
        return pk

    plan = compute_grid_plan(bars, i, code=code, budget=GRID_BUDGET,
                             vals=scr["vals"], name=name)
    if not plan.get("ok"):
        pk["stage"] = "strategy"
        pk["why"] = plan.get("why", "")
        # 保留策略层计算出的中间量（如 lo/hi/N/步长），供页面说明原因与复核公式
        for k in ("lo", "hi", "width", "w_atr_box", "box_pos", "n", "grid_n", "step",
                  "step_pct", "cost_pct", "net_step_pct", "shares", "slot_amt", "atr",
                  "atr_pct", "pos_pct"):
            if k in plan:
                pk[k] = plan[k]
        return pk

    vals = scr["vals"]
    pk.update(plan)
    pk.update({
        "lo": plan["lo"], "hi": plan["hi"],
        "w_atr": vals["w_atr"], "pos": vals["pos"], "amt60": vals["amt60"],
        "max_lots": plan["n"], "budget": GRID_BUDGET,
    })
    pk["ok"] = True
    return pk


# ---------- 底座口径回测 ----------
def _holdings(s: dict) -> int:
    return sum(int(l["sh"]) for l in s["lots"])


def _clone_state(s: dict) -> dict:
    return {
        "cash": s["cash"],
        "base": s["base"],
        "term": False,
        "reason": "",
        "end_d": "",
        "term_side": "",
        "lots": copy.deepcopy(s["lots"]),
        "sh": s["sh"], "lo": s["lo"], "hi": s["hi"], "pct": s["pct"],
        "max_shares": s["max_shares"], "min_pos": s["min_pos"],
        "start_d": s.get("start_d", ""),
        "n": s.get("n"), "init_slots": s.get("init_slots"),
        "step_pct": s.get("step_pct"), "atr0": s.get("atr0"),
    }


def _do_buy(s: dict, px: float, j: int, date: str, fee: float,
            sh: int, max_shares: int, new_orders: list[dict]) -> None:
    """触发一次买入：px = 触发时最新价（正常盘中=触发价；跳空开盘=开盘价）。"""
    if _holdings(s) + sh > max_shares + 1e-9:
        s["term"] = True
        s["reason"] = "max_pos"
        s["term_side"] = "down"
        s["end_d"] = date
        return
    fill = _slip(px, "buy")
    amount = fill * sh
    f = _comm(amount, fee)
    if s["cash"] + 1e-6 < amount + f:
        s["term"] = True
        s["reason"] = "fail_cash"
        s["term_side"] = "fail"
        s["end_d"] = date
        return
    s["cash"] -= amount + f
    s["lots"].append({"sh": sh, "cost": amount + f, "bj": j, "buy_d": date, "buy_px": fill})
    s["base"] = px  # App 口径：触发后基准价 = 当时最新价（不是触发价）
    new_orders.append({"d": date, "side": "B", "kind": "grid", "amt": amount, "fee": f})


def _do_sell(s: dict, px: float, j: int, date: str, fee: float,
             sh: int, min_pos: int, new_orders: list[dict], new_trades: list[dict]) -> None:
    holdings = _holdings(s)
    if holdings - sh < min_pos - 1e-9:
        s["term"] = True
        s["reason"] = "min_pos"
        s["term_side"] = "up"
        s["end_d"] = date
        return
    idx = next((k for k, lot in enumerate(s["lots"]) if lot["bj"] < j), None)
    if idx is None:
        s["term"] = True
        s["reason"] = "fail_t1"
        s["term_side"] = "fail"
        s["end_d"] = date
        return
    fill = _slip(px, "sell")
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
    s["base"] = px


def _move_down(s: dict, target: float, lo: float, pct: float, j: int, date: str,
               fee: float, sh: int, max_shares: int,
               new_orders: list[dict], new_trades: list[dict]) -> None:
    """向下移动：每触发一次基准价重置为当时最新价，再走满一个步长才会再触发。"""
    while not s["term"]:
        trig = R.round2(s["base"] * (1.0 - pct / 100.0))
        if trig <= 0 or trig <= lo + 1e-9:
            break
        if target <= trig + 1e-9:
            _do_buy(s, trig, j, date, fee, sh, max_shares, new_orders)
            if s["term"]:
                break
        else:
            break
    if target < lo - 1e-9 and not s["term"]:
        s["term"] = True
        s["reason"] = "range"
        s["term_side"] = "down"
        s["end_d"] = date


def _move_up(s: dict, target: float, hi: float, pct: float, j: int, date: str,
             fee: float, sh: int, min_pos: int,
             new_orders: list[dict], new_trades: list[dict]) -> None:
    while not s["term"]:
        trig = R.round2(s["base"] * (1.0 + pct / 100.0))
        if trig > hi + 1e-9:
            break
        if target >= trig - 1e-9:
            _do_sell(s, trig, j, date, fee, sh, min_pos, new_orders, new_trades)
            if s["term"]:
                break
        else:
            break
    if target > hi + 1e-9 and not s["term"]:
        s["term"] = True
        s["reason"] = "range"
        s["term_side"] = "up"
        s["end_d"] = date


def _sim_day(start_state: dict, points: list[float], lo: float, hi: float, pct: float,
             j: int, date: str, fee: float, sh: int, max_shares: int, min_pos: int) -> tuple[dict, list, list]:
    """单日两条日内路径模拟（开盘 -> 低/高 -> 高/低 -> 收盘）。

    一创智富通口径：
    - 开盘已在区间外：网格立即结束（不成交）；
    - 开盘跳空越过触发价（但仍在区间内）：只按开盘最新价触发一次并重置基准，不做倍数委托；
    - 盘中继续走出下一个完整步长才再触发；每次触发后基准价 = 当时最新价；
    - 盘中越界 / 满仓再买 / 空仓再卖 / T+1 不可卖 / 资金不足均立即结束。
    """
    s = _clone_state(start_state)
    new_orders: list[dict] = []
    new_trades: list[dict] = []
    if points[0] < lo - 1e-9:
        s["term"] = True
        s["reason"] = "range"
        s["term_side"] = "down"
        s["end_d"] = date
        return s, new_orders, new_trades
    if points[0] > hi + 1e-9:
        s["term"] = True
        s["reason"] = "range"
        s["term_side"] = "up"
        s["end_d"] = date
        return s, new_orders, new_trades

    open_px = points[0]
    down_trig = R.round2(s["base"] * (1.0 - pct / 100.0))
    up_trig = R.round2(s["base"] * (1.0 + pct / 100.0))
    if down_trig > lo + 1e-9 and open_px <= down_trig + 1e-9:
        _do_buy(s, open_px, j, date, fee, sh, max_shares, new_orders)
    elif up_trig <= hi + 1e-9 and open_px >= up_trig - 1e-9:
        _do_sell(s, open_px, j, date, fee, sh, min_pos, new_orders, new_trades)
    if s["term"]:
        return s, new_orders, new_trades

    cur = open_px
    for target in points[1:]:
        if s["term"]:
            break
        if target < cur - 1e-12:
            _move_down(s, target, lo, pct, j, date, fee, sh, max_shares, new_orders, new_trades)
        elif target > cur + 1e-12:
            _move_up(s, target, hi, pct, j, date, fee, sh, min_pos, new_orders, new_trades)
        cur = target
    return s, new_orders, new_trades


def _years_before(date_str: str, years: int) -> str:
    """日期倒推自然年；2 月 29 日无对应日时取 2 月 28 日。"""
    d = _dt.date.fromisoformat(date_str)
    try:
        return d.replace(year=d.year - years).isoformat()
    except ValueError:
        return d.replace(year=d.year - years, day=28).isoformat()


def _grid_backtest_start(bars: list[dict]) -> int:
    """回测起点：最新交易日前推 5 年；历史不足 5 年则取满足 270 根预热后的最早交易日。"""
    if not bars:
        return 0
    target = _years_before(bars[-1]["date"], GRID_BACKTEST_YEARS)
    idx = len(bars) - 1
    for k, b in enumerate(bars):
        if b["date"] >= target:
            idx = k
            break
    return max(idx, GRID_MIN_HISTORY - 1)


def review_grid(bars: list[dict], name: str = "", code: str = "",
                fee: float = R.BASE_FEE, budget: float = GRID_BUDGET) -> dict:
    """按 v3.12 自适应参数 + 续网状态机滚动回测（日线保守估算）。

    回测窗口：最新交易日前推 5 年；若历史不足 5 年，从满足 270 根指标预热后的最早交易日开始。

    规则：
    - 空仓且当日 4 门槛通过、策略层通过（箱宽≥5ATR、净空间≥0.5%、每笔≥1手）时，
      按最新 120 日箱体生成新一轮参数，收盘买入初始底仓（init_slots 格，夹 2–floor(N/2)），
      次日起网格生效；每轮内区间/步长/每笔股数固定。
    - 触发后基准价 = 当时最新价；开盘跳空穿过多格只按开盘最新价成交一次并重置基准，不做倍数委托；
      盘中继续走出一个完整步长才会再触发。越界/满仓再买/空仓再卖/除权/T+1/资金不足即结束。
    - 结束不自动卖，回测按次日开盘人工清仓（含滑点与费用）。
    - 续网状态机：上破/卖空结束→次日（清仓后）若门槛仍过按最新箱体滚动；
      下破/满仓结束→收盘站回旧 lo 或冷却满 15 个交易日后重开；
      除权→除权日不重开，次日重算；fail_t1/fail_cash→本轮结束、次日人工清仓，
      回测按「人工核查一日后（T+2）」重新评估，生产环境需人工确认后再重跑。
    - 20 交易日只作人工复盘，不做强制清仓。
    """
    n = len(bars)
    adx_ser = _adx_series(bars, GRID_ADX_N)
    start = _grid_backtest_start(bars)
    empty_daily = {
        "dates": [], "strat": [], "bench": [], "px": [], "trades": [], "orders": [],
    }
    if start >= n - 2:
        return {
            "n_pairs": 0, "n_buys": 0, "n_sells": 0, "win_rate": None, "avg_ret": None,
            "total_ret": 0.0, "max_dd": 0.0, "fees_total": 0.0, "orders_count": 0,
            "cycles": 0, "term_reasons": {}, "opens": 0, "renewals": 0,
            "renew_after": {}, "cooldown_blocks": 0, "manual_pauses": 0,
            "cycle_log": [], "daily": empty_daily, "periods": [],
        }

    idle_cash = float(budget)
    grid = None
    pending_exit = False
    orders: list[dict] = []
    trades: list[dict] = []
    term_reasons: dict[str, int] = {}
    cycles = 0
    opens = 0
    renewals = 0
    renew_after: dict[str, int] = {}
    cooldown_blocks = 0
    cooldown: dict | None = None       # {"lo": 旧 lo, "start_j": 结束日索引, "start_d": 日期}
    manual_pauses = 0
    manual_pause_until = -1            # 触发失败后暂停到该索引（T+2 才重新评估）
    last_term_key = ""
    cycle_log: list[dict] = []
    dates: list[str] = []
    strat: list[float] = []

    def record_order(d: str, side: str, kind: str, amount: float, f: float) -> None:
        orders.append({"d": d, "side": side, "kind": kind, "amt": amount, "fee": f})

    def finish_cycle(g: dict, end_date: str, key: str, side: str) -> None:
        nonlocal cycles
        cycles += 1
        term_reasons[key] = term_reasons.get(key, 0) + 1
        cycle_log.append({
            "start_d": g.get("start_d", ""), "end_d": end_date, "reason": key, "side": side,
            "lo": g.get("lo"), "hi": g.get("hi"), "n": g.get("n"),
            "step_pct": g.get("step_pct", g.get("pct")), "init_slots": g.get("init_slots"),
        })

    for j in range(start, n):
        b = bars[j]
        ended_today = False

        # 下破/满仓冷却：收盘站回旧 lo 或满 15 个交易日即解除（当日收盘可重新评估）
        if cooldown is not None:
            elapsed = j - int(cooldown["start_j"])
            if b["close"] >= float(cooldown["lo"]) - 1e-9 or elapsed >= GRID_COOLDOWN_D:
                cooldown = None

        # 上一周期已失效：次日开盘人工清仓（App 不代卖）
        if pending_exit and grid is not None:
            lots = grid["lots"]
            if lots:
                total_sh = _holdings(grid)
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
                holdings = _holdings(grid)
                div = (b.get("div_cash") or 0.0) * holdings
                if div:
                    grid["cash"] += div
                grid["term"] = True
                grid["reason"] = "ex_div"
                grid["end_d"] = b["date"]
                grid["term_side"] = "ex_div"
                finish_cycle(grid, b["date"], "ex_div", "ex_div")
                ended_today = True
                last_term_key = "ex_div"
                cooldown = None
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
                eqa = sa["cash"] + _holdings(sa) * b["close"]
                eqb = sb["cash"] + _holdings(sb) * b["close"]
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
                    side = grid.get("term_side") or ""
                    if why == "range":
                        key = "range_up" if side == "up" else "range_down"
                        if not side:
                            side = "up" if b["close"] > grid["hi"] else "down"
                            key = "range_up" if side == "up" else "range_down"
                    else:
                        key = why
                    finish_cycle(grid, b["date"], key, side)
                    ended_today = True
                    last_term_key = key
                    if key in ("range_down", "max_pos"):
                        cooldown = {"lo": grid["lo"], "start_j": j, "start_d": b["date"]}
                    elif key in ("range_up", "min_pos", "ex_div"):
                        cooldown = None
                    if key in ("fail_t1", "fail_cash"):
                        manual_pauses += 1
                        manual_pause_until = j + 2
                        cooldown = None
                    holdings = _holdings(grid)
                    if holdings > 0:
                        pending_exit = True
                    else:
                        idle_cash = grid["cash"]
                        grid = None

        # 空仓：满足门槛、不在冷却/暂停中，才按最新 120 日箱体建新网
        if grid is None and not ended_today and j >= manual_pause_until and j < n - 1:
            scr = screen_grid_at(bars, j, name, code, adx14=adx_ser[j])
            pl = compute_grid_plan(bars, j, code=code, budget=budget,
                                   vals=scr["vals"], name=name) if scr["ok"] else None
            if pl is not None and pl.get("ok"):
                if cooldown is not None:
                    cooldown_blocks += 1
                else:
                    close = b["close"]
                    buy_px = _slip(close, "buy")
                    init_sh = pl["shares"] * pl["init_slots"]
                    amount = buy_px * init_sh
                    f = _comm(amount, fee)
                    if idle_cash + 1e-6 >= amount + f:
                        idle_cash -= amount + f
                        record_order(b["date"], "B", "setup", amount, f)
                        per_lot_cost = (amount + f) / pl["init_slots"]
                        init_lots = [
                            {"sh": pl["shares"], "cost": per_lot_cost, "bj": j,
                             "buy_d": b["date"], "buy_px": buy_px}
                            for _ in range(pl["init_slots"])
                        ]
                        grid = {
                            "cash": idle_cash,
                            "lots": init_lots,
                            "base": close,
                            "lo": pl["lo"],
                            "hi": pl["hi"],
                            "pct": pl["step_pct"],
                            "sh": pl["shares"],
                            "max_shares": pl["max_shares"],
                            "min_pos": 0,
                            "n": pl["n"],
                            "init_slots": pl["init_slots"],
                            "step_pct": pl["step_pct"],
                            "start_d": b["date"],
                            "term": False,
                            "reason": "",
                            "end_d": "",
                            "term_side": "",
                            "atr0": pl["atr"],
                        }
                        idle_cash = 0.0
                        if opens > 0:
                            renewals += 1
                            if last_term_key:
                                renew_after[last_term_key] = renew_after.get(last_term_key, 0) + 1
                        opens += 1
                        last_term_key = ""
                        cooldown = None

        if grid is not None:
            eq = grid["cash"] + _holdings(grid) * b["close"]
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
        "opens": opens,
        "renewals": renewals,
        "renew_after": renew_after,
        "cooldown_blocks": cooldown_blocks,
        "manual_pauses": manual_pauses,
        "cycle_log": cycle_log,
        "daily": daily,
        "periods": [],
    }