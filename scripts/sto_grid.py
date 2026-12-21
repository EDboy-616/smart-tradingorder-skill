"""线路 1 · 网格交易：4 条初筛硬门槛 → 自适应等比网格参数 → 底座口径回测。

核心口径（一创智富通 App · 网格交易）：
- 先过 4 条初筛硬门槛（历史数据 / 风险标记 / 流动性 / 长期横盘含波动），全部通过才进入参数计算；其余指标只作参考展示；
- 120 日箱体定区间与格数：lo/hi = 近 120 日最低/最高，N = clamp(round(箱宽/ATR20), 6, 12)；
- 步长 = round2(1.0×ATR20)，换算为两位小数百分比；每格资金 = 总资金×30%÷N；
- 每笔股数按整手向下取整；初始底仓按现价到上沿的格数，夹在 2 格到 floor(N/2) 格；最大持仓 N 格；最小底仓 0；
- 初始基准价 = T 日收盘；策略层校验单格净空间 ≥0.5%，区间宽度需 ≥5×ATR20；
- 只在下半箱开新网（收盘位于 120 日箱体 ≤50% 分位）；上破 / 卖空 / 除权保留底仓，
  次日等回落到新箱体下半区再续网（连续 10 个交易日站稳旧上沿且仍过门槛才允许按新箱体上移）；
- 下破 / 满仓结束→次日开盘清仓并冷却（收盘站回旧 lo 或满 15 个交易日后可重新评估）；触发失败暂停自动续网；
- 回测窗口：最新交易日前推 5 年（历史不足 5 年取满足 750 根预热后的最早交易日）；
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
GRID_N_MAX = 12                 # 动态格数上限
GRID_TOTAL_POS = 0.30           # 单票网格总预算占总资金比例（最大暴露 30%）
GRID_ATR_K = 1.0                # 步长 = 1.0×ATR20
GRID_MIN_WIDTH_ATR = 5.0        # 箱体宽度下限（至少放得进 5 个 ATR 步长）
GRID_COOLDOWN_D = 15            # 下破/满仓后的最长冷却交易日数
GRID_MIN_HISTORY = 750           # 历史数据下限：覆盖约 3 年（横盘筛选）
GRID_LT_LOOK = 750               # 长期横盘筛选回看窗口（约 3 年）
GRID_LT_MAX_RET = 0.25           # 3 年净涨跌绝对值上限
GRID_LT_MEAN_BAND = 0.20         # 收盘价围绕 3 年均值的 ±20% 区间
GRID_LT_MIN_WITHIN = 0.70        # 区间内交易日占比下限
GRID_LT_SD_K = 0.75              # 明显往返：3 年均值 ±0.75 倍标准差
GRID_LT_MIN_TRIPS = 2            # 至少 2 次完整上下往返
GRID_MIN_ATR_PCT = 1.5
GRID_MAX_ATR_PCT = 5.0
GRID_ENTRY_POS_MAX = 0.50        # 只在下半箱（收盘位置 ≤50%）开新网
GRID_REANCHOR_DAYS = 10          # 连续 N 日收盘站稳旧上沿才允许箱体整体上移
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
        txt = f"历史不足（{i + 1} 个交易日，需 ≥ {GRID_MIN_HISTORY}，覆盖约 3 年）"
        gate("历史数据", False, txt)
        return {"ok": False, "gates": gates, "why": txt, "vals": None}

    gate("历史数据", True, f"{i + 1} 个交易日（≥ {GRID_MIN_HISTORY}）")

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

    # 第 4 条硬门槛：长期横盘（约 3 年）+ 波动适中；不再只看最近 250 日
    seg3 = bars[i - GRID_LT_LOOK + 1:i + 1]
    closes3 = [float(x["close"]) for x in seg3]
    c_start3 = closes3[0]
    ret3y = close / c_start3 - 1.0 if c_start3 > 0 else 0.0
    mean3y = mean(closes3)
    within20 = (sum(1 for x in closes3 if abs(x / mean3y - 1.0) <= GRID_LT_MEAN_BAND) / len(closes3)
                if mean3y > 0 else 0.0)
    sd3y = math.sqrt(sum((x - mean3y) ** 2 for x in closes3) / len(closes3)) if closes3 else 0.0
    lo_band = mean3y - GRID_LT_SD_K * sd3y
    hi_band = mean3y + GRID_LT_SD_K * sd3y
    transitions3 = 0
    prev_zone: str | None = None
    for x in closes3:
        zone = "L" if x <= lo_band + 1e-12 else ("H" if x >= hi_band - 1e-12 else None)
        if zone is not None:
            if prev_zone is not None and zone != prev_zone:
                transitions3 += 1
            prev_zone = zone
    trips3y = transitions3 // 2
    a = R.atr_at(bars, i)
    atr_pct = a / close * 100.0 if close > 0 else 0.0
    gate("长期横盘",
         abs(ret3y) <= GRID_LT_MAX_RET
         and within20 >= GRID_LT_MIN_WITHIN
         and trips3y >= GRID_LT_MIN_TRIPS
         and GRID_MIN_ATR_PCT <= atr_pct <= GRID_MAX_ATR_PCT,
         f"3年涨跌 {ret3y * 100:+.1f}% · 均值±20%内 {within20 * 100:.0f}% · 往返 {trips3y} 次 · "
         f"ATR20 {atr_pct:.1f}%（需 |涨跌|≤{GRID_LT_MAX_RET * 100:g}%、"
         f"占比≥{GRID_LT_MIN_WITHIN * 100:g}%、往返≥{GRID_LT_MIN_TRIPS}次、"
         f"ATR {GRID_MIN_ATR_PCT:g}–{GRID_MAX_ATR_PCT:g}%）")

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
        "ret60": ret60, "ret3y": ret3y, "within20_3y": within20, "trips3y": trips3y,
        "mean3y": mean3y, "sd3y": sd3y, "crosses": crosses, "adx14": adx14,
    }
    return {"ok": ok, "gates": gates, "why": why, "vals": vals}


def _clamp_int(x: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, x))


def compute_grid_plan(bars: list[dict], i: int, code: str = "", budget: float = GRID_BUDGET,
                      vals: dict | None = None, name: str = "",
                      adx14: float | None = None) -> dict:
    """按 v3.14 长期横盘版自适应等比网格公式计算单期参数（可被页面、回测、批量筛选复用）。

    信号日 T = i 收盘；区间取近 120 日高低点；格数 N = clamp(round(箱宽/ATR20), 6, 12)；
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
    """先跑 4 条初筛硬门槛；只有 all(gates) 通过，才计算 v3.14 长期横盘版自适应网格参数。"""
    n = len(bars)
    i = n - 1
    close = bars[i]["close"] if i >= 0 else 0.0
    pc = bars[i - 1]["close"] if i > 0 else close
    pk = {
        "mode": "G", "i": i, "date": bars[i]["date"] if i >= 0 else "",
        "close": close, "chg_pct": (close / pc - 1.0) * 100.0 if pc else 0.0,
        "name": name, "code": code, "board": R.board_of(code),
        "gates": [], "ok": False, "why": "",
        "range_fit": range_fit_reference(bars, i),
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
    """按每笔股数卖出；持仓批次与股数不一致时 FIFO 部分扣减并结转成本。"""
    holdings = _holdings(s)
    if holdings - sh < min_pos - 1e-9:
        s["term"] = True
        s["reason"] = "min_pos"
        s["term_side"] = "up"
        s["end_d"] = date
        return
    sellable = [k for k, lot in enumerate(s["lots"]) if lot["bj"] < j and lot["sh"] > 0]
    if not sellable:
        s["term"] = True
        s["reason"] = "fail_t1"
        s["term_side"] = "fail"
        s["end_d"] = date
        return
    fill = _slip(px, "sell")
    amount = fill * sh
    f = _sell_fee(amount, fee)
    s["cash"] += amount - f
    rem = int(sh)
    cost_sold = 0.0
    first_buy_d = date
    while rem > 0:
        k = next((kk for kk, lot in enumerate(s["lots"])
                  if lot["bj"] < j and lot["sh"] > 0), None)
        if k is None:
            break
        lot = s["lots"][k]
        if rem == int(sh):
            first_buy_d = lot.get("buy_d", date)
        take = min(rem, int(lot["sh"]))
        cost_part = float(lot["cost"]) * take / int(lot["sh"])
        cost_sold += cost_part
        lot["sh"] = int(lot["sh"]) - take
        lot["cost"] = float(lot["cost"]) - cost_part
        rem -= take
        if lot["sh"] <= 0:
            s["lots"].pop(k)
    new_orders.append({"d": date, "side": "S", "kind": "grid", "amt": amount, "fee": f})
    profit = amount - f - cost_sold
    new_trades.append({
        "d": date, "buy_d": first_buy_d, "sell_d": date, "net": profit,
        "ret": (profit / cost_sold) if cost_sold else 0.0,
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
    """回测起点：最新交易日前推 5 年；历史不足 5 年则取满足 750 根预热后的最早交易日。"""
    if not bars:
        return 0
    target = _years_before(bars[-1]["date"], GRID_BACKTEST_YEARS)
    idx = len(bars) - 1
    for k, b in enumerate(bars):
        if b["date"] >= target:
            idx = k
            break
    return max(idx, GRID_MIN_HISTORY - 1)


def range_fit_reference(bars: list[dict], i: int | None = None,
                        look: int | None = None) -> dict:
    """近 3 年横盘适配度参考分（用于抽样排序参考与页面展示，不参与门槛判断）。"""
    if not bars:
        return {"score": 0.0, "net_ret": 0.0, "efficiency": 1.0, "within20": 0.0, "bars": 0}
    if i is None:
        i = len(bars) - 1
    if look is None:
        look = GRID_LT_LOOK
    seg = bars[max(0, i - look + 1):i + 1]
    closes = [float(b["close"]) for b in seg]
    if len(closes) < 2:
        return {"score": 0.0, "net_ret": 0.0, "efficiency": 1.0, "within20": 0.0, "bars": len(closes)}
    net = closes[-1] / closes[0] - 1.0 if closes[0] else 0.0
    total_move = sum(abs(closes[k] / closes[k - 1] - 1.0)
                     for k in range(1, len(closes)) if closes[k - 1])
    eff = abs(net) / total_move if total_move > 0 else 1.0
    avg = mean(closes)
    within = sum(1 for x in closes if avg and abs(x / avg - 1.0) <= 0.20) / len(closes)
    score = 100.0 * (
        0.45 * within
        + 0.35 * max(0.0, 1.0 - abs(net) / 0.60)
        + 0.20 * max(0.0, 1.0 - eff / 0.15)
    )
    return {
        "score": round(score, 1), "net_ret": net, "efficiency": eff,
        "within20": within, "bars": len(closes),
    }


def review_grid(bars: list[dict], name: str = "", code: str = "",
                fee: float = R.BASE_FEE, budget: float = GRID_BUDGET) -> dict:
    """按长期横盘版自适应参数 + 续网状态机滚动回测（日线保守估算）。

    回测窗口：最新交易日前推 5 年；若历史不足 5 年，从满足 750 根指标预热后的最早交易日开始。

    规则：
    - 空仓且 4 门槛通过、策略层通过、且收盘位于 120 日箱体下半区（≤50% 分位）时建新网；
      下半区之外不追高，等回落到中位价以下再评估。
    - 初始底仓按现价到上沿格数，夹 2–floor(N/2) 格；只在下半箱开新网；最大持仓 N 格；
      每轮内区间/步长/每笔股数固定；触发后基准价 = 当时最新价，跳空按开盘价只触发一次。
    - 上破 / 卖空 / 除权保留剩余底仓，等回落至新箱体下半区或连续 10 日收盘站稳旧上沿且仍过门槛，
      按新箱体续网（初始底仓只补差、不追买）；等待期间跌破旧下沿则次日开盘清底仓并冷却。
    - 下破 / 满仓 / 委托失败：次日开盘清仓；下破/满仓后收盘站回旧 lo 或冷却满 15 个交易日再评估；
      委托失败后人工核查 T+2 才重新评估。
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
            "entry_wait_blocks": 0, "wait_exits": 0,
            "cycle_log": [], "daily": empty_daily, "periods": [],
        }

    idle_cash = float(budget)
    grid = None
    retained_lots: list[dict] = []
    pending_exit = False
    retained_exit_pending = False
    wait: dict | None = None       # 上破/卖空/除权保留底仓等待状态 {"lo","hi","above"}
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
    entry_wait_blocks = 0
    wait_exits = 0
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

    def clear_retained(px: float, j: int, date: str, kind: str = "retain_clear") -> None:
        nonlocal idle_cash, retained_lots
        if not retained_lots:
            return
        total_sh = sum(int(x["sh"]) for x in retained_lots)
        fill = _slip(px, "sell")
        amount = fill * total_sh
        f = _sell_fee(amount, fee)
        idle_cash += amount - f
        record_order(date, "S", kind, amount, f)
        retained_lots = []

    def open_grid(pl: dict, close: float, b: dict, j: int, held: int) -> bool:
        nonlocal idle_cash, retained_lots, grid, opens, renewals, wait, last_term_key, cooldown
        target_init = int(pl["shares"]) * int(pl["init_slots"])
        if held < target_init:
            need = target_init - held
            buy_px = _slip(close, "buy")
            amount = buy_px * need
            f = _comm(amount, fee)
            if idle_cash + 1e-6 < amount + f:
                clear_retained(close, j, b["date"], "retain_exit")
                wait = None
                return False
            idle_cash -= amount + f
            record_order(b["date"], "B", "setup", amount, f)
            retained_lots.append({
                "sh": need, "cost": amount + f, "bj": j,
                "buy_d": b["date"], "buy_px": buy_px,
            })
            held += need
        max_shares = max(int(pl["max_shares"]), held)
        grid = {
            "cash": idle_cash,
            "lots": retained_lots,
            "base": close,
            "lo": pl["lo"],
            "hi": pl["hi"],
            "pct": pl["step_pct"],
            "sh": pl["shares"],
            "max_shares": max_shares,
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
        retained_lots = []
        idle_cash = 0.0
        wait = None
        if opens > 0:
            renewals += 1
            if last_term_key:
                renew_after[last_term_key] = renew_after.get(last_term_key, 0) + 1
        opens += 1
        last_term_key = ""
        cooldown = None
        return True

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

        # 等待续网期间触发风控：次日开盘清保留底仓
        if retained_exit_pending:
            if retained_lots:
                clear_retained(b["open"], j, b["date"], "retain_exit")
            retained_exit_pending = False
            wait = None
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
                    retained_lots = grid["lots"]
                    idle_cash = grid["cash"]
                    wait = {"lo": grid["lo"], "hi": grid["hi"], "above": 0}
                else:
                    idle_cash = grid["cash"]
                    retained_lots = []
                    wait = None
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
                    if key in ("range_up", "min_pos", "ex_div"):
                        if holdings > 0:
                            retained_lots = grid["lots"]
                            idle_cash = grid["cash"]
                            wait = {"lo": grid["lo"], "hi": grid["hi"], "above": 0}
                        else:
                            idle_cash = grid["cash"]
                            retained_lots = []
                            wait = None
                        grid = None
                    else:
                        if holdings > 0:
                            pending_exit = True
                        else:
                            idle_cash = grid["cash"]
                            grid = None
                        wait = None

        # 空仓或仅有待接网底仓：按长期横盘版入场/续网条件评估
        if (grid is None and not ended_today and j < n - 1
                and j >= manual_pause_until and not retained_exit_pending):
            held = sum(int(x["sh"]) for x in retained_lots)
            if held > 0 and wait is not None:
                if b["close"] > float(wait["hi"]) + 1e-9:
                    wait["above"] = int(wait.get("above", 0)) + 1
                elif b["close"] < float(wait["hi"]) - 1e-9:
                    wait["above"] = 0
                # 等待期间跌破旧箱体下沿：按风控次日开盘清底仓并冷却
                if b["close"] < float(wait["lo"]) - 1e-9:
                    retained_exit_pending = True
                    wait_exits += 1
                    cooldown = {"lo": wait["lo"], "start_j": j, "start_d": b["date"]}
                    ended_today = True

            if not ended_today:
                scr = screen_grid_at(bars, j, name, code, adx14=adx_ser[j])
                pl = compute_grid_plan(bars, j, code=code, budget=budget,
                                       vals=scr["vals"], name=name) if scr["ok"] else None
                pl_ok = bool(pl is not None and pl.get("ok") and pl.get("box_pos") is not None)
                lower_ok = bool(pl_ok and float(pl["box_pos"]) <= GRID_ENTRY_POS_MAX + 1e-9)

                if held == 0:
                    if lower_ok:
                        if cooldown is not None:
                            cooldown_blocks += 1
                        else:
                            open_grid(pl, b["close"], b, j, 0)
                    elif pl_ok and cooldown is None:
                        entry_wait_blocks += 1
                else:
                    reanchor_ok = bool(wait is not None and int(wait.get("above", 0)) >= GRID_REANCHOR_DAYS)
                    if lower_ok or (reanchor_ok and pl_ok):
                        if cooldown is not None:
                            cooldown_blocks += 1
                        else:
                            open_grid(pl, b["close"], b, j, held)
                    else:
                        # 4 门槛若因 ST/流动性等非横盘原因失败，底仓也不再硬扛
                        hard_bad = bool(scr and not scr["ok"] and any(
                            (not g["ok"]) and g["label"] != "长期横盘" for g in scr.get("gates", [])))
                        if hard_bad:
                            retained_exit_pending = True
                            wait_exits += 1
                            ended_today = True
                        else:
                            entry_wait_blocks += 1

        if grid is not None:
            eq = grid["cash"] + _holdings(grid) * b["close"]
        else:
            eq = idle_cash + sum(int(x["sh"]) for x in retained_lots) * b["close"]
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
        "entry_wait_blocks": entry_wait_blocks,
        "wait_exits": wait_exits,
        "cycle_log": cycle_log,
        "daily": daily,
        "periods": [],
    }
