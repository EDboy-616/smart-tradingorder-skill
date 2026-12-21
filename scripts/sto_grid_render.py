"""线路 1 网格交易 HTML 渲染：单张网格交易参数包（暖纸底/标注/动效；回测图含持有对照线）。"""
from __future__ import annotations

import calendar as _calendar
import datetime as _dt
import html as _html
import json
import math
from pathlib import Path

import sto_rule as R

TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "assets" / "grid-template.html"


def _esc(s: str) -> str:
    return _html.escape(str(s), quote=False)


def _money(x: float) -> str:
    return f"{x:,.0f}"


def _pct(x: float) -> str:
    sign = "+" if x > 0 else ("−" if x < 0 else "")
    return f"{sign}{abs(x) * 100:.2f}%"


def _gate_value(pk: dict, label: str, full: str) -> str:
    s = full.split("（")[0]
    if label == "历史数据":
        return s.replace(" 个交易日", " 交易日")
    if label == "风险标记":
        return "非 ST" if s.startswith("非 ST") else s
    if label == "波动适中":
        return s
    if label == "区间结构":
        return s
    if label == "长期横盘":
        parts = s.split(" · ")
        if len(parts) >= 4:
            parts[1] = parts[1].replace("均值±20%内 ", "±20%内 ")
            parts[2] = parts[2].replace("往返 ", "往返")
            parts[3] = parts[3].replace("ATR20", "ATR")
            return " · ".join(parts[:4])
        return s.replace("均值±20%内", "±20%内").replace("ATR20", "ATR")
    if label == "长期趋势":
        return (s.replace("250日涨跌", "250日").replace("收/MA250", "年线")
                 .replace("20日斜率", "斜率").replace("ATR20", "ATR"))
    if label == "震荡强度":
        return s.replace("ADX14 ", "ADX ")
    if label == "来回穿越":
        return s.replace("近60日穿越MA20 ", "MA20 ").replace(" 次", "次")
    if label == "流动性":
        return s.split("日均成交额 ")[-1]
    return s


def _nice_bounds(vals: list[float], ticks: int = 5) -> tuple[float, float, float]:
    mn, mx = min(vals), max(vals)
    if mx == mn:
        mx = mn + 1.0
    pad = (mx - mn) * 0.06
    mn -= pad
    mx += pad
    raw = (mx - mn) / max(ticks - 1, 1)
    mag = 10 ** math.floor(math.log10(max(raw, 1e-9)))
    step = mag * 10
    for m in (1, 2, 2.5, 5, 10):
        if m * mag >= raw:
            step = m * mag
            break
    y0 = math.floor(mn / step) * step
    y1 = math.ceil(mx / step) * step
    return float(y0), float(y1), float(step)


def _hero(pk: dict) -> str:
    base = float(pk["base"])
    lo, hi = float(pk["lo"]), float(pk["hi"])
    step_pct = float(pk["step_pct"])
    step = float(pk["step"])
    n = int(pk.get("n") or pk.get("max_lots") or 12)
    shares = int(pk.get("shares") or 0)
    amount = float(pk.get("amount") or 0.0)
    slot_pct = float(pk.get("slot_pct") or 0.0)
    init_slots = int(pk.get("init_slots") or 2)
    init_shares = int(pk.get("init_shares") or 0)
    init_pct = float(pk.get("init_pct") or 0.0)
    init_amount = float(pk.get("init_amount") or 0.0)
    max_shares = int(pk.get("max_shares") or 0)
    max_pos_pct = float(pk.get("max_pos_pct") or 0.0)
    net_step = float(pk.get("net_step_pct") or 0.0)
    w_atr_box = float(pk.get("w_atr_box") or 0.0)
    box_pos = float(pk.get("box_pos") or 0.0)
    date = pk.get("date", "")
    gates = pk.get("gates") or []
    mid = (lo + hi) / 2.0
    can_enter = box_pos <= 0.50 + 1e-9
    kicker = f'网格交易参数包 · {date}'
    sub = (f'{len(gates)} 条硬门槛（含 3 年横盘）全部通过 ｜ 120 日箱体 N={n} 格 ｜ 步长 = 1×ATR20 ｜ '
           f'数据截至 {date} 收盘')
    if can_enter:
        init_x = (f'现位于下半箱（{box_pos * 100:.0f}%）· 先买 <b>{init_shares:,} 股</b>（{init_pct:.2f}%）'
                  f'· 最多 {max_shares:,} 股（{max_pos_pct:.2f}%）')
        badge = f'先买 {init_slots} 格（{init_shares:,} 股）→ 再挂网格'
        callout = (
            '<div class="callout rv"><span class="pdot"></span><div><b>关键提醒</b>　'
            f'<mark>先买 {init_slots} 格底仓（{init_shares:,} 股，约 {init_amount / 10000:.2f} 万）</mark>再挂网格；'
            '只在下半箱开新网；<mark>失败即结束开关必须打开</mark>；区间 / 步长 / 每笔股数本轮固定，'
            '触发后<mark>基准价随当时最新价自动推进</mark>；上破 / 卖空 / 除权保留底仓，等回落到新箱体下半区续网；'
            '下破 / 满仓 / 委托失败次日开盘人工清仓。</div></div>'
        )
    else:
        init_x = (f'现位于上半箱（{box_pos * 100:.0f}%）· 暂不开新网，等回落至 <b>{mid:.2f}</b> 以下再重算')
        badge = '现处上半区 · 暂不开新网'
        callout = (
            '<div class="callout rv"><span class="pdot"></span><div><b>关键提醒</b>　'
            f'<mark>现价位于 120 日箱体上半区（{box_pos * 100:.0f}%），暂不开新网</mark>；'
            f'等回落到中位价 <b>{mid:.2f}</b> 以下，再按当日收盘重算参数、先买底仓'
            f'（当前参数为 {init_slots} 格 / {init_shares:,} 股，约 {init_amount / 10000:.2f} 万）；'
            '只在下半箱开新网；上破 / 卖空 / 除权保留底仓，等回落到新箱体下半区续网；'
            '下破 / 满仓 / 委托失败次日开盘人工清仓；<mark>失败即结束开关必须打开</mark>。</div></div>'
        )
    band = (
        '<div class="param-band rv stag">'
        f'<div class="pb hi"><div class="k">初始基准价</div><div class="v">{base:.2f}</div>'
        f'<div class="x">T 日收盘 · 区间位置 {box_pos * 100:.0f}%</div></div>'
        f'<div class="pb"><div class="k">价格区间</div><div class="v">{lo:.2f}–{hi:.2f}</div>'
        f'<div class="x">近 120 日 · {w_atr_box:.1f}×ATR · {n} 格 · 中位 {mid:.2f}</div></div>'
        f'<div class="pb red"><div class="k">每涨 / 每跌</div><div class="v">{step_pct:.2f}<small>%</small></div>'
        f'<div class="x">{step:.2f} 元 · 扣费净空间 {net_step:.2f}%</div></div>'
        f'<div class="pb green"><div class="k">每笔委托</div><div class="v">{shares:,}<small>股</small></div>'
        f'<div class="x">约 {amount / 10000:.2f} 万 · 占总资金 {slot_pct:.2f}%</div></div>'
        f'<div class="pb"><div class="k">初始底仓 / 最大持仓</div>'
        f'<div class="v">{init_slots} / {n}<small>格</small></div>'
        f'<div class="x">{init_x}</div></div>'
        f'<div class="pb review"><div class="k">复盘日</div><div class="v">{_esc(pk["review_date"])}</div>'
        f'<div class="x">20 个交易日后人工复盘 · 单票上限 {max_pos_pct:.2f}%</div></div>'
        '</div>'
    )
    return (
        '<div class="hero">'
        f'<div><div class="kicker">{_esc(kicker)}</div>'
        f'<h1>{_esc(pk.get("name", ""))}<small>{_esc(pk.get("code", ""))}</small></h1>'
        f'<div class="sub">{_esc(sub)}</div></div>'
        f'<div class="badge"><i></i>{badge}</div>'
        '</div>'
        + band + callout
    )


def _gate_panel(pk: dict) -> str:
    gates = pk.get("gates") or []
    ok_n = sum(1 for g in gates if g.get("ok"))
    items = []
    for g in gates:
        ok = bool(g.get("ok"))
        label = str(g.get("label", ""))
        full = str(g.get("text") or "")
        val = _gate_value(pk, label, full)
        items.append(
            f'<span class="gitem{" no" if not ok else ""}" title="{_esc(full)}"><i>{"✓" if ok else "✗"}</i>'
            f'{_esc(label)} <b>{_esc(val)}</b></span>'
        )
    passed = bool(gates) and ok_n == len(gates)
    hint_cls = "ok" if passed else "no"
    hint = f'{"✓" if passed else "✗"} {ok_n}/{len(gates)} 通过'
    vals = ((pk.get("screen") or {}).get("vals") or {})
    refnote = ""
    if vals.get("w_atr") is not None:
        adx_txt = f'{vals["adx14"]:.1f}' if vals.get("adx14") is not None else "—"
        refnote = (
            f'<div class="refnote">参考（不参与门槛）　60日区间 {float(vals.get("w_atr") or 0):.1f}×ATR · '
            f'位置 {float(vals.get("pos") or 0) * 100:.0f}% · ADX {adx_txt} · '
            f'60日 {float(vals.get("ret60") or 0) * 100:+.1f}% · 穿越 MA20 {int(vals.get("crosses") or 0)} 次</div>'
        )
    extra = ""
    if not pk.get("ok"):
        why = str(pk.get("why") or "未满足筛选条件")
        lab = "策略未通过" if passed or pk.get("stage") == "strategy" else "未通过"
        extra = f'<div class="stopline"><span class="lab">{lab}</span><span>{_esc(why)}，不生成网格参数与回测。</span></div>'
    return (
        '<div class="panel rv">'
        f'<div class="sechead"><span class="num">01</span><h2>初筛硬门槛</h2>'
        f'<span class="hint {hint_cls}">{hint}</span></div>'
        f'<div class="gateline stag-in">{"".join(items)}</div>{refnote}{extra}</div>'
    )


def _path_panel(pk: dict) -> str:
    lo, hi = float(pk["lo"]), float(pk["hi"])
    base = float(pk["base"])
    step_pct = float(pk["step_pct"])
    step = float(pk["step"])
    n = int(pk.get("n") or pk.get("max_lots") or 12)
    shares = int(pk.get("shares") or 0)
    amount = float(pk.get("amount") or 0.0)
    slot_pct = float(pk.get("slot_pct") or 0.0)
    per_amount = float(pk.get("per_amount") or pk.get("slot_amt") or 0.0)
    init_slots = int(pk.get("init_slots") or 2)
    init_shares = int(pk.get("init_shares") or 0)
    init_amount = float(pk.get("init_amount") or 0.0)
    init_pct = float(pk.get("init_pct") or 0.0)
    max_shares = int(pk.get("max_shares") or 0)
    max_pos_pct = float(pk.get("max_pos_pct") or 0.0)
    lot_shares = int(pk.get("lot_shares") or 100)
    min_cap = float(pk.get("min_capital") or 0.0)
    net_step = float(pk.get("net_step_pct") or 0.0)
    box_pos = float(pk.get("box_pos") or 0.0)
    mid = (lo + hi) / 2.0
    can_enter = box_pos <= 0.50 + 1e-9
    code = str(pk.get("code") or "")
    min_unit = f'{lot_shares} 股' if code.startswith("688") else '1 手'
    min_cap_txt = (f'满足每格至少 {min_unit}所需总资金约 {min_cap / 10000:.2f} 万'
                   if min_cap > 0 else '按账户总资金折算股数')
    if code.startswith("688"):
        share_formula = f'每格预算 ÷ 基准价，取整且 ≥ {lot_shares} 股 = {shares:,} 股'
    else:
        share_formula = f'floor(每格预算 ÷ 基准价 ÷ 100) × 100 = {shares:,} 股'
    if can_enter:
        step1_h = '先买底仓 <em>必做</em>'
        step1_p = (
            f'<b>先买 {init_slots} 格底仓 = {init_shares:,} 股（约 {init_amount / 10000:.2f} 万，'
            f'占总资金 {init_pct:.2f}%）</b>；每格预算 = 总资金 × 30% ÷ {n} 格 = {per_amount / 10000:.2f} 万（50 万示例），'
            f'{share_formula}（约 {amount / 10000:.2f} 万，实际 {slot_pct:.2f}%）；{min_cap_txt}。'
        )
        step2_em = ''
    else:
        step1_h = '等待回落 <em>暂不开网</em>'
        step1_p = (
            f'<b>现价 {base:.2f} 位于 120 日箱体上半区（位置 {box_pos * 100:.0f}%），暂不开新网</b>；'
            f'等收盘回落到中位价 <b>{mid:.2f}</b> 以下，再按当日收盘重算参数：仍过 4 条门槛的话，'
            f'先买 {init_slots} 格底仓 = {init_shares:,} 股（约 {init_amount / 10000:.2f} 万，'
            f'占总资金 {init_pct:.2f}%）；每格预算 = 总资金 × 30% ÷ {n} 格 = {per_amount / 10000:.2f} 万（50 万示例），'
            f'{share_formula}（约 {amount / 10000:.2f} 万，实际 {slot_pct:.2f}%）。'
        )
        step2_em = ' <em>回落后再设</em>'
    steps = (
        '<div class="steps stag-in">'
        f'<div class="step"><span class="n">1</span><h3>{step1_h}</h3>'
        f'<p>{step1_p}</p></div>'
        f'<div class="step"><span class="n">2</span><h3>设置网格{step2_em}</h3>'
        f'<p><b>交易 → 智能交易 → 网格交易</b><br>区间 {lo:.2f}–{hi:.2f} ｜ 基准 {base:.2f} ｜ '
        f'步长 {step_pct:.2f}%（{step:.2f} 元，扣费净空间 {net_step:.2f}%）<br>'
        f'每笔 {shares:,} 股（约 {amount / 10000:.2f} 万）· 最大 {n} 格（{max_shares:,} 股 / {max_pos_pct:.2f}%）'
        f' / 最小 0 股 · 限价 · 失败即结束开启</p></div>'
        '<div class="step"><span class="n">3</span><h3>复盘 <em>人工</em></h3>'
        f'<p><b>{_esc(pk["review_date"])}</b>（20 个交易日后）；先看 ATR20 是否相对建网时偏离 ±40%，'
        '再按续网规则检查；不设截止日期，App 不自动到期。</p></div>'
        '</div>'
    )
    stop = (
        '<div class="stopline"><span class="lab">结束与续网</span><span>'
        f'下破 <b>{lo:.2f}</b> / 满仓 <b>{n} 格（{max_shares:,} 股 / {max_pos_pct:.2f}%）</b> / 委托失败 → 次日开盘人工清仓；'
        f'上破 <b>{hi:.2f}</b> / 卖空 / 除权 → 保留底仓，等回落到新箱体下半区续网'
        '（等待中跌破旧下沿，次日开盘清底仓）</span></div>'
    )
    return (
        '<div class="panel rv"><div class="sechead"><span class="num">02</span><h2>照着这 3 步设</h2></div>'
        + steps + stop + '</div>'
    )


def _ladder_rows(prices: list[float], base: float, side: str) -> str:
    if not prices:
        return ('<div class="lad-empty">'
                + ('现价贴近上沿，上方暂无可挂卖出档' if side == "sell" else '现价贴近下沿，下方暂无可挂买入档')
                + '</div>')
    rows = []
    for k, px in enumerate(prices, 1):
        pct = (px / base - 1.0) * 100.0
        sign = "+" if pct > 0 else ("−" if pct < 0 else "")
        idx = f'{k} 档' if side == "sell" else f'−{k} 档'
        rows.append(
            f'<div class="lad-row"><span class="k">{idx}</span><b>{px:.2f}</b>'
            f'<span class="p">{sign}{abs(pct):.2f}%</span></div>'
        )
    return ''.join(rows)


def _ladder_and_rules(pk: dict) -> str:
    """03 价位阶梯（按初始基准与步长等比推算，受区间约束）+ 参数来源与续网规则。"""
    base = float(pk["base"])
    lo, hi = float(pk["lo"]), float(pk["hi"])
    box_pos = float(pk.get("box_pos") or 0.0)
    mid = (lo + hi) / 2.0
    step_pct = float(pk["step_pct"])
    step = float(pk["step"])
    atr = float(pk.get("atr") or 0.0)
    atr_pct = float(pk.get("atr_pct") or 0.0)
    width = float(pk.get("width") or (hi - lo))
    w_atr_box = float(pk.get("w_atr_box") or 0.0)
    n = int(pk.get("n") or pk.get("max_lots") or 12)
    n_raw = float(pk.get("n_raw") or 0.0)
    up_steps = int(pk.get("up_steps") or 0)
    shares = int(pk.get("shares") or 0)
    amount = float(pk.get("amount") or 0.0)
    slot_amt = float(pk.get("slot_amt") or pk.get("per_amount") or 0.0)
    slot_pct = float(pk.get("slot_pct") or 0.0)
    cost_pct = float(pk.get("cost_pct") or 0.0)
    net_step = float(pk.get("net_step_pct") or 0.0)
    init_slots = int(pk.get("init_slots") or 2)
    init_shares = int(pk.get("init_shares") or 0)
    init_amount = float(pk.get("init_amount") or 0.0)
    init_pct = float(pk.get("init_pct") or 0.0)
    max_shares = int(pk.get("max_shares") or 0)
    max_amount = float(pk.get("max_amount") or 0.0)
    max_pos_pct = float(pk.get("max_pos_pct") or 0.0)
    min_cap = float(pk.get("min_capital") or 0.0)
    review_date = pk.get("review_date", "")

    up: list[float] = []
    px = base
    for _ in range(max(n, 1)):
        px = R.round2(px * (1.0 + step_pct / 100.0))
        if px > hi + 1e-9:
            break
        up.append(px)
    down: list[float] = []
    px = base
    for _ in range(max(n, 1)):
        px = R.round2(px * (1.0 - step_pct / 100.0))
        if px < lo - 1e-9:
            break
        down.append(px)
    while len(up) + len(down) > max(n, 1):
        if len(down) >= len(up):
            down.pop()
        else:
            up.pop()

    lad = (
        '<div class="ladder stag-in">'
        f'<div class="lad-base"><span>初始基准价</span><b>{base:.2f}</b>'
        f'<em>T 日收盘 · 区间 {lo:.2f}–{hi:.2f}（{w_atr_box:.1f}×ATR20）</em></div>'
        '<div class="lad-cols">'
        f'<div class="lad-col buy"><div class="lad-head">向下买入档 <span>每档 {shares:,} 股 ≈ {amount / 10000:.2f} 万</span></div>'
        f'{_ladder_rows(down, base, "buy")}</div>'
        f'<div class="lad-col sell"><div class="lad-head">向上卖出档 <span>每档 {shares:,} 股 ≈ {amount / 10000:.2f} 万</span></div>'
        f'{_ladder_rows(up, base, "sell")}</div>'
        '</div>'
        f'<div class="lad-note">首轮参考档位：按初始基准 {base:.2f} 与步长 {step_pct:.2f}% 等比推算，受区间 '
        f'{lo:.2f}–{hi:.2f} 约束，共展示 {len(up) + len(down)} 个非基准档（上限 N={n}）。'
        '触发后 App 会以<strong>当时最新价</strong>重置基准，下一档按同一步长% 重新推算；区间外不再挂单，'
        '开盘跳空越过触发价只按开盘最新价触发一次。</div>'
        '</div>'
    )
    left_items = [
        f'<li><b>120 日箱体</b>：最低 {lo:.2f} / 最高 {hi:.2f}，宽 {width:.2f} 元（{w_atr_box:.1f}×ATR20，需 ≥ 5×ATR）</li>',
        f'<li><b>步长</b>：ATR20 {atr:.3f} 元（{atr_pct:.2f}%）→ 取两位小数 {step:.2f} 元 = {step_pct:.2f}%；'
        f'扣双边成本 {cost_pct:.2f}% 后净空间 {net_step:.2f}%（需 ≥ 0.50%）</li>',
        f'<li><b>格数</b>：N = clamp(round(箱宽/ATR20 = {n_raw:.2f}), 6, 12) = {n} 格；'
        f'每格预算 = 总资金×30%÷{n} = {slot_amt / 10000:.2f} 万（50 万示例，名义 {R.round2(30.0 / n):.2f}%）</li>',
        f'<li><b>每笔股数</b>：按基准价 {base:.2f} 向下取整 = {shares:,} 股（约 {amount / 10000:.2f} 万，'
        f'占 50 万 {slot_pct:.2f}%）；买满 1 格最小股数所需总资金约 {min_cap / 10000:.2f} 万</li>',
        f'<li><b>初始底仓 / 上限</b>：现价距上沿约 {up_steps} 个步长，夹在 2–floor(N/2) → {init_slots} 格 = '
        f'{init_shares:,} 股（{init_amount / 10000:.2f} 万，{init_pct:.2f}%）；最大 {n} 格 = {max_shares:,} 股'
        f'（{max_amount / 10000:.2f} 万，{max_pos_pct:.2f}%）；最小 0 股</li>',
        f'<li><b>开网位置</b>：只在下半箱（收盘位置 ≤ 50%）开新网；当前 {box_pos * 100:.0f}%'
        f'（中位价 {mid:.2f}），上半区只等回落、不追高</li>',
        '<li><b>执行时序</b>：已有底仓 → T+1 盘前按 T 收盘参数建网；空仓 → T+1 收盘前买底仓，T+1 收盘后重算，'
        'T+2 盘前建网；参数仅信号日下一交易日有效</li>',
    ]
    right_items = [
        '<li><b>上破 / 卖空 / 除权</b>：保留剩余底仓，不追高；回落到新箱体下半区再续网，初始底仓只补差；'
        '连续 10 个交易日收盘站稳旧上沿且仍过门槛，才按新箱体整体上移</li>',
        '<li><b>等待期风控</b>：跌破旧箱体下沿，次日开盘清底仓并冷却</li>',
        '<li><b>下破 / 满仓结束</b>：次日开盘清仓；收盘站回旧下沿或冷却满 15 个交易日后重开</li>',
        '<li><b>委托失败</b>（T+1 不可卖 / 资金不足）：本轮结束，暂停自动续网，人工核查后再重跑</li>',
        f'<li><b>人工复盘</b>：{_esc(review_date)}（20 个交易日后）；ATR20 相对建网时 ±40% 仅提示、不撤网，'
        '一轮运行中区间 / 步长 / 格数固定</li>',
        '<li><b>失效处理</b>：App 不代卖，需人工清仓的周期次日开盘处理；盘中只把基准价更新为触发时最新价</li>',
    ]
    rules = (
        '<div class="rules stag-in">'
        '<div class="rule-card"><h3>参数生成（T 日收盘）</h3><ul>'
        + ''.join(left_items) + '</ul></div>'
        '<div class="rule-card"><h3>续网与复盘（盘后更新）</h3><ul>'
        + ''.join(right_items) + '</ul></div>'
        '</div>'
    )
    return (
        '<div class="panel rv"><div class="sechead"><span class="num">03</span>'
        '<h2>价位阶梯 &amp; 参数来源 / 续网规则</h2>'
        '<span class="hint">图解 · 非逐笔委托指令</span></div>'
        + lad + rules + '</div>'
    )


def _fee_block(pk: dict, view: dict, max_fee: float) -> str:
    tiers = (("万 1", True), ("万 2", False), ("万 3", False), ("万 5", False))
    fees = view.get("fees") or [0.0, 0.0, 0.0, 0.0]
    n = int(pk.get("n") or pk.get("max_lots") or 12)
    per_amount = float(pk.get("per_amount") or pk.get("slot_amt") or 0.0)
    shares = int(pk.get("shares") or 0)
    amount = float(pk.get("amount") or 0.0)
    rows = []
    for i, (nm, hl) in enumerate(tiers):
        c = float(fees[i] or 0.0)
        w = (c / max_fee * 100.0) if max_fee else 0.0
        lab = f'{nm}<em>基准</em>' if hl else nm
        rows.append(
            f'<div class="fee{" hl" if hl else ""}">'
            f'<span class="lab">{lab}</span>'
            f'<span class="track"><span class="bar" style="--w:{w:.1f}%;--fd:{i * 0.08:.2f}s"></span></span>'
            f'<span class="amt"><span class="num">{c:,.2f}</span><em>元</em></span></div>'
        )
    return (
        '<div class="fee-block">'
        f'<div class="fee-head"><span>累计佣金（元）</span><span id="feesub">{_esc(view["fee_sub"])}</span></div>'
        f'<div class="fee-grid stag-in">{"".join(rows)}</div>'
        f'<div class="fee-note">按 50 万本金示例（回测起点 50 万全现金）；单格预算 = 总资金 30%÷{n} 格 = '
        f'{per_amount / 10000:.2f} 万，每笔约 {shares:,} 股 ≈ {amount / 10000:.2f} 万 ｜ '
        '含双边佣金、卖出印花税 0.05%、单笔最低 5 元 ｜ 万 5 比 万 1 多花 '
        f'<b id="feediff" style="color:var(--red)">{float(view["fees_diff"]):,.2f}</b> 元</div>'
        '</div>'
    )


def _kpi_html(k: dict) -> str:
    return (
        '<div class="kpi-strip stag-in">'
        f'<div class="kpi"><div class="k">总资金净值</div><div class="v" id="kpi-net">{k["net_v"]}'
        f'<small class="{k["net_cls"]}">{k["net_d"]}</small></div></div>'
        f'<div class="kpi"><div class="k">网格胜率</div><div class="v" id="kpi-wr">{k["wr_v"]}'
        f'<small>{k["wr_s"]}</small></div></div>'
        f'<div class="kpi"><div class="k">最大回撤</div><div class="v" id="kpi-dd">{k["dd_v"]}</div></div>'
        f'<div class="kpi"><div class="k">持有对照</div><div class="v" id="kpi-hold">{k["hold_v"]}'
        f'<small class="{k["hold_cls"]}">{k["hold_d"]}</small></div></div>'
        '</div>'
    )


def _split_step_path(net: list[float], xOf, yN, threshold: float = 100.0) -> tuple[str, str]:
    """把阶梯净值线按 100 基准拆成两段：>=100 做红段，<=100 做绿段。"""
    yT = yN(threshold)
    eps = 1e-7
    subs = {"up": [], "dn": []}
    cur = {"cls": None, "pts": []}

    def flush():
        if cur["cls"] and len(cur["pts"]) >= 2:
            pts = [cur["pts"][0]]
            for p in cur["pts"][1:]:
                if abs(p[0] - pts[-1][0]) > 1e-4 or abs(p[1] - pts[-1][1]) > 1e-4:
                    pts.append(p)
            if len(pts) >= 2:
                subs[cur["cls"]].append(pts)
        cur["cls"] = None
        cur["pts"] = []

    def add(cls, p1, p2):
        if abs(p1[0] - p2[0]) < 1e-6 and abs(p1[1] - p2[1]) < 1e-6:
            return
        if (cur["cls"] == cls and cur["pts"]
                and abs(cur["pts"][-1][0] - p1[0]) < 1e-4
                and abs(cur["pts"][-1][1] - p1[1]) < 1e-4):
            cur["pts"].append(p2)
        else:
            flush()
            cur["cls"] = cls
            cur["pts"] = [p1, p2]

    def piece(x1, y1, x2, y2):
        d1, d2 = y1 - yT, y2 - yT
        if abs(d1) <= eps and abs(d2) <= eps:
            add("up", (x1, y1), (x2, y2)); return
        if d1 < -eps and d2 < -eps:
            add("up", (x1, y1), (x2, y2)); return
        if d1 > eps and d2 > eps:
            add("dn", (x1, y1), (x2, y2)); return
        if abs(d1) <= eps:
            add("up" if d2 < 0 else "dn", (x1, y1), (x2, y2)); return
        if abs(d2) <= eps:
            add("up" if d1 < 0 else "dn", (x1, y1), (x2, y2)); return
        if d1 * d2 < 0:
            t = (yT - y1) / (y2 - y1)
            xm = x1 + (x2 - x1) * t
            c1 = "up" if d1 < 0 else "dn"
            c2 = "up" if d2 < 0 else "dn"
            add(c1, (x1, y1), (xm, yT))
            add(c2, (xm, yT), (x2, y2))
            return
        add("up" if (d1 + d2) < 0 else "dn", (x1, y1), (x2, y2))

    if len(net) >= 2:
        prev_y = yN(net[0])
        for i in range(1, len(net)):
            x_prev, x_cur = xOf(i - 1), xOf(i)
            piece(x_prev, prev_y, x_cur, prev_y)
            new_y = yN(net[i])
            piece(x_cur, prev_y, x_cur, new_y)
            prev_y = new_y
    flush()

    def fmt(cls):
        out = []
        for pts in subs[cls]:
            out.append("M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in pts))
        return " ".join(out)

    return fmt("up"), fmt("dn")


def _chart_svg(daily: dict, grad_id: str = "btAreaGrad") -> tuple[str, dict]:
    dates = daily["dates"]
    strat0 = daily["strat"][0] or 1.0
    net = [v / strat0 * 100.0 for v in daily["strat"]]
    price = [float(v) for v in daily["px"]]
    bench_raw = [float(v) for v in (daily.get("bench") or [])]
    if len(bench_raw) == len(dates) and bench_raw and bench_raw[0] > 0:
        b0 = bench_raw[0]
        hold = [v / b0 * 100.0 for v in bench_raw]
    else:
        hold = []
    n = len(dates)
    W, X0, X1, YT, YB = 820, 54, 770, 26, 282
    y0, y1, ystep = _nice_bounds(net + hold if hold else net, ticks=5)
    p0, p1, pstep = _nice_bounds(price, ticks=5)

    def yN(v: float) -> float:
        return YB - (v - y0) / (y1 - y0) * (YB - YT)

    def yP(v: float) -> float:
        return YB - (v - p0) / (p1 - p0) * (YB - YT)

    def xOf(i: int) -> float:
        return X0 + (X1 - X0) * i / max(n - 1, 1)

    s = []
    s.append(f'<svg viewBox="0 0 {W} 326" role="img" aria-label="策略净值、持有对照与股价对照">')
    s.append(f'<line x1="{X0}" y1="{YT}" x2="{X0}" y2="{YB}" stroke="#cfc7b6" stroke-width="1"/>')
    s.append(f'<line x1="{X1}" y1="{YT}" x2="{X1}" y2="{YB}" stroke="#cfc7b6" stroke-width="1"/>')
    # 横向网格与左轴（策略净值）
    tk = y0
    while tk <= y1 + 1e-6:
        yy = yN(tk)
        dash = ' stroke-dasharray="2 5"' if abs(tk - 100) > 1e-6 else ' stroke-dasharray="4 4" opacity=".45"'
        s.append(f'<line x1="{X0}" y1="{yy:.1f}" x2="{X1}" y2="{yy:.1f}" stroke="#e9e3d6" stroke-width="1"{dash}/>')
        s.append(f'<line x1="{X0}" y1="{yy:.1f}" x2="{X0-6}" y2="{yy:.1f}" stroke="#cfc7b6" stroke-width="1"/>')
        s.append(f'<text x="{X0-8}" y="{yy+4:.1f}" text-anchor="end" font-size="13.5" fill="#666b75" font-weight="600">{tk:g}</text>')
        tk += ystep
    # 右轴（股价）
    tp = p0
    while tp <= p1 + 1e-6:
        yy = yP(tp)
        s.append(f'<line x1="{X1}" y1="{yy:.1f}" x2="{X1+6}" y2="{yy:.1f}" stroke="#cfc7b6" stroke-width="1"/>')
        s.append(f'<text x="{X1+9}" y="{yy+4:.1f}" font-size="13.5" fill="#666b75">{tp:g}</text>')
        tp += pstep
    # 年份分隔
    year_idx = {}
    for i, d in enumerate(dates):
        y = d[:4]
        if y not in year_idx:
            year_idx[y] = i
    for y, idx in year_idx.items():
        if idx == 0:
            continue
        xx = xOf(idx)
        s.append(f'<line x1="{xx:.1f}" y1="{YT}" x2="{xx:.1f}" y2="{YB}" stroke="#f0ebe0" stroke-width="1"/>')
        s.append(f'<text x="{xx+3:.1f}" y="300" font-size="13" fill="#666b75">{y}</text>')
    s.append(f'<line x1="{X0}" y1="{YB}" x2="{X1}" y2="{YB}" stroke="#d9d2c3" stroke-width="1"/>')
    s.append(f'<text x="{X0}" y="315" font-size="13" fill="#666b75">{dates[0]}</text>')
    s.append(f'<text x="{X1}" y="315" text-anchor="end" font-size="13" fill="#666b75">{dates[-1]}</text>')
    # 区域填充：竖向渐变阴影（同文档内唯一 id，仅引用本地 #fragment，属离线单文件）
    step_pts = [f'{xOf(0):.1f},{yN(net[0]):.1f}']
    for i in range(1, n):
        step_pts.append(f'{xOf(i):.1f},{yN(net[i]):.1f}')
    area = f'M {xOf(0):.1f} {YB} L {step_pts[0]} ' + ' '.join('L ' + p for p in step_pts[1:]) + f' L {xOf(n-1):.1f} {YB} Z'
    area_color = "#c0392b" if net[-1] >= 100.0 else "#1e7d54"
    s.append(f'<defs><linearGradient id="{grad_id}" x1="0" y1="0" x2="0" y2="1">'
             f'<stop offset="0" stop-color="{area_color}" stop-opacity=".16"/>'
             f'<stop offset=".55" stop-color="{area_color}" stop-opacity=".055"/>'
             f'<stop offset="1" stop-color="{area_color}" stop-opacity="0"/>'
             '</linearGradient></defs>')
    s.append('<g class="bt-reveal">')
    s.append(f'<path class="bt-area" d="{area}" fill="url(#{grad_id})"/>')
    # 股价灰线
    px_d = 'M ' + ' L '.join(f'{xOf(i):.1f} {yP(price[i]):.1f}' for i in range(n))
    s.append(f'<path class="bt-px" d="{px_d}" fill="none" stroke="#9aa1ab" stroke-width="1.6" stroke-linejoin="round"/>')
    # 持有对照（回测起点收盘买入并一直持有，含现金分红，起点=100）
    if hold:
        hold_d = 'M ' + ' L '.join(f'{xOf(i):.1f} {yN(hold[i]):.1f}' for i in range(n))
        s.append(f'<path class="bt-hold" d="{hold_d}" fill="none" stroke="#a8834a" stroke-width="1.7" '
                 'stroke-dasharray="6 4" stroke-linecap="round" stroke-linejoin="round"/>')
    # 策略净值：100 以上红、100 以下绿（按 100 基准拆分阶梯线）
    d_up, d_dn = _split_step_path(net, xOf, yN, 100.0)
    if d_dn:
        s.append(f'<path class="bt-net bt-dn" d="{d_dn}" fill="none" stroke="currentColor" '
                 'style="color:#1e7d54" stroke-width="1.8" stroke-linejoin="round"/>')
    if d_up:
        s.append(f'<path class="bt-net bt-up" d="{d_up}" fill="none" stroke="currentColor" '
                 'style="color:#c0392b" stroke-width="1.8" stroke-linejoin="round"/>')
    s.append('</g>')
    # 端点与标注
    ex, ey = xOf(n - 1), yN(net[-1])
    pxp, pyp = xOf(n - 1), yP(price[-1])
    end_color = "#c0392b" if net[-1] >= 100.0 else "#1e7d54"
    s.append('<g class="bt-end">')
    if hold:
        hy0 = yN(hold[0])
        s.append(f'<circle cx="{X0}" cy="{hy0:.1f}" r="3.2" fill="#a8834a" stroke="#fffefb" stroke-width="1.6"/>')
        start_ty = hy0 - 9 if hy0 > YT + 20 else hy0 + 17
        s.append(
            f'<text x="{X0 + 7:.1f}" y="{start_ty:.1f}" font-size="11.5" font-weight="700" fill="#8b6a35" '
            f'paint-order="stroke" stroke="#fffefb" stroke-width="3" stroke-linejoin="round">持有起点 {dates[0]}</text>'
        )
    s.append(f'<circle class="bt-dotN" cx="{ex:.1f}" cy="{ey:.1f}" r="3.6" fill="{end_color}"/>')
    s.append(
        f'<text x="{ex-8:.1f}" y="{ey-9:.1f}" text-anchor="end" font-size="15" font-weight="700" fill="{end_color}" '
        f'paint-order="stroke" stroke="#fffefb" stroke-width="3" stroke-linejoin="round">{net[-1]:.1f}</text>'
    )
    s.append(f'<circle cx="{pxp:.1f}" cy="{pyp:.1f}" r="3" fill="#9aa1ab"/>')
    s.append(
        f'<text x="{pxp-8:.1f}" y="{pyp+18:.1f}" text-anchor="end" font-size="13.5" fill="#666b75" '
        f'paint-order="stroke" stroke="#fffefb" stroke-width="3" stroke-linejoin="round">{price[-1]:.2f}</text>'
    )
    if hold:
        hy = yN(hold[-1])
        s.append(f'<circle cx="{ex:.1f}" cy="{hy:.1f}" r="3" fill="#a8834a" stroke="#fffefb" stroke-width="1.2"/>')
        used = [ey - 9, pyp + 18]
        cands = [hy - 9, hy + 17, hy - 25, hy + 31]
        hy_ty = next(
            (c for c in cands
             if YT + 7 <= c <= YB - 5 and all(abs(c - u) >= 14 for u in used)),
            cands[0],
        )
        s.append(
            f'<text x="{ex-8:.1f}" y="{hy_ty:.1f}" text-anchor="end" font-size="13" font-weight="700" fill="#8b6a35" '
            f'paint-order="stroke" stroke="#fffefb" stroke-width="3" stroke-linejoin="round">持有 {hold[-1]:.1f}</text>'
        )
    s.append('</g>')
    # 十字线（默认隐藏）
    s.append(
        f'<line class="xh-line" x1="{X0}" y1="{YT}" x2="{X0}" y2="{YB}" stroke="#c9bda0" stroke-width="1" '
        'stroke-dasharray="3 3" style="display:none" pointer-events="none"/>'
    )
    s.append('<circle class="xh-n" r="4" fill="#c0392b" stroke="#fffefb" stroke-width="1.5" style="display:none" pointer-events="none"/>')
    if hold:
        s.append('<circle class="xh-b" r="3.6" fill="#a8834a" stroke="#fffefb" stroke-width="1.5" style="display:none" pointer-events="none"/>')
    s.append('<circle class="xh-p" r="3.5" fill="#6f7681" stroke="#fffefb" stroke-width="1.5" style="display:none" pointer-events="none"/>')
    s.append(f'<rect x="{X0}" y="{YT}" width="{X1-X0}" height="{YB-YT}" fill="transparent" style="cursor:crosshair"/>')
    s.append('</svg>')
    data = {
        "dates": dates,
        "net": [round(v, 2) for v in net],
        "hold": [round(v, 2) for v in hold],
        "price": [round(v, 2) for v in price],
        "y0": y0, "y1": y1, "p0": p0, "p1": p1,
    }
    return ''.join(s), data


def _shift_months(date_str: str, months: int) -> str:
    """日期往前推自然月；目标月天数不足时取月末（如 3/31 → 2/28）。"""
    d = _dt.date.fromisoformat(str(date_str))
    m = d.month - months
    y = d.year + (m - 1) // 12
    m = (m - 1) % 12 + 1
    day = min(d.day, _calendar.monthrange(y, m)[1])
    return _dt.date(y, m, day).isoformat()


def _period_views(pk: dict, rv: dict) -> dict:
    daily = rv["daily"]
    dates = daily["dates"]
    if not dates:
        return {}
    last_date = str(dates[-1])
    keys = [
        ("all", "全部"),
        ("3y", "3年"),
        ("1y", "1年"),
        ("6m", "6个月"),
        ("3m", "3个月"),
        ("1m", "1个月"),
    ]
    cutoffs = {
        "all": "",
        "3y": _shift_months(last_date, 36),
        "1y": _shift_months(last_date, 12),
        "6m": _shift_months(last_date, 6),
        "3m": _shift_months(last_date, 3),
        "1m": _shift_months(last_date, 1),
    }
    rates = (0.0001, 0.0002, 0.0003, 0.0005)
    out: dict = {}
    for key, label in keys:
        cutoff = cutoffs[key]
        if key == "all":
            idx = list(range(len(dates)))
        else:
            idx = [i for i, d in enumerate(dates) if str(d) >= cutoff]
        if len(idx) < 2:
            continue
        sub = {fld: [daily[fld][i] for i in idx]
               for fld in ("dates", "strat", "bench", "px") if fld in daily}
        svg, cdata = _chart_svg(sub, f"btArea-{key}")
        strat = sub["strat"]
        strat0 = strat[0] or 1.0
        net_end = strat[-1] / strat0 * 100.0
        ret = net_end / 100.0 - 1.0
        bench = sub.get("bench") or sub["strat"]
        bench0 = bench[0] or 1.0
        hold_end = bench[-1] / bench0 * 100.0
        hret = hold_end / 100.0 - 1.0
        peak = None
        mdd = 0.0
        for v in strat:
            if peak is None or v > peak:
                peak = v
            if peak:
                mdd = min(mdd, v / peak - 1.0)
        dd = abs(mdd) * 100.0
        win_start = str(sub["dates"][0])
        trades_in = [t for t in (daily.get("trades") or [])
                     if key == "all" or str(t.get("d", "")) >= win_start]
        orders_in = [o for o in (daily.get("orders") or [])
                     if key == "all" or str(o.get("d", "")) >= win_start]
        pairs = len(trades_in)
        wins = sum(1 for t in trades_in if float(t.get("ret") or 0.0) > 0)
        wr = (wins / pairs) if pairs else None
        # 累计佣金直接输出元金额（按 50 万本金示例）：四档佣金率 + 卖出印花税 0.05%、最低 5 元
        fees = []
        for rate in rates:
            total = 0.0
            for o in orders_in:
                amt = float(o.get("amt") or 0.0)
                comm = max(amt * rate, R.MIN_COMMISSION)
                stamp = amt * R.STAMP_TAX if o.get("side") == "S" else 0.0
                total += comm + stamp
            fees.append(round(total, 2))
        fee_sub = f'{label} · {sub["dates"][0]} → {sub["dates"][-1]} · {pairs} 对 / {len(orders_in)} 笔'
        hold_note = (
            f'持有对照：{sub["dates"][0]} 收盘（{float(sub["px"][0]):.2f} 元）买入并一直持有到 '
            f'{sub["dates"][-1]}（含现金分红，起点=100）'
        )
        k = {
            "net_v": f"{net_end:.1f}",
            "net_d": _pct(ret),
            "net_cls": "neg" if ret < 0 else ("pos" if ret > 0 else "zero"),
            "wr_v": f"{wr * 100:.1f}%" if wr is not None else "—",
            "wr_s": f"{wins}/{pairs} 对" if pairs else "0/0 对",
            "dd_v": f"{dd:.1f}%",
            "hold_v": f"{hold_end:.1f}",
            "hold_d": _pct(hret),
            "hold_cls": "neg" if hret < 0 else ("pos" if hret > 0 else "zero"),
        }
        view = {
            "label": label,
            "fee_sub": fee_sub,
            "hold_note": hold_note,
            "fees": fees,
            "fees_diff": round(fees[-1] - fees[0], 2),
            "kpis": k,
        }
        view.update(cdata)
        out[key] = {"label": label, "view": view, "svg": svg}
    return out


def _backtest_panel(pk: dict, rv: dict) -> tuple[str, dict | None]:
    daily = rv.get("daily") if rv else None
    if not daily or not daily.get("dates"):
        return '<div class="panel rv"><div class="sechead"><span class="num">04</span><h2>回测与费用</h2></div><div class="fee-note">样本期内暂无可用日线序列</div></div>', None
    views = _period_views(pk, rv)
    if not views:
        return '<div class="panel rv"><div class="sechead"><span class="num">04</span><h2>回测与费用</h2></div><div class="fee-note">样本期内暂无可用日线序列</div></div>', None
    default_key = "all" if "all" in views else next(iter(views))
    max_fee = max((float(info["view"]["fees"][-1]) for info in views.values()), default=1.0) or 1.0
    tabs = ''.join(
        f'<button type="button" data-k="{_esc(k)}" class="{"on" if k == default_key else ""}" '
        f'aria-pressed="{"true" if k == default_key else "false"}">{_esc(info["label"])}</button>'
        for k, info in views.items()
    )
    tabs += '<button type="button" data-k="custom" class="custom-tab" hidden aria-pressed="false">自定义</button>'
    view_html = ''.join(
        f'<div class="chart-view" data-k="{_esc(k)}"{" hidden" if k != default_key else ""}>{info["svg"]}</div>'
        for k, info in views.items()
    )
    view_html += '<div class="chart-view" data-k="custom" hidden></div>'
    default_v = views[default_key]["view"]
    # 原始全量序列：供前端点击图表后滚轮缩放 / 拖动平移时，按可视窗口即时重算图线与指标
    raw_dates = [str(d) for d in daily["dates"]]
    strat_raw = [float(v) for v in daily["strat"]]
    strat_base = strat_raw[0] or 1.0
    raw_net = [round(v / strat_base * 100.0, 6) for v in strat_raw]
    bench_raw = [float(v) for v in (daily.get("bench") or [])]
    if len(bench_raw) == len(raw_dates) and bench_raw and bench_raw[0] > 0:
        b_base = bench_raw[0]
        raw_hold = [round(v / b_base * 100.0, 6) for v in bench_raw]
    else:
        raw_hold = []
    raw = {
        "dates": raw_dates,
        "net": raw_net,
        "hold": raw_hold,
        "px": [round(float(v), 4) for v in daily["px"]],
        "trades": [{"d": str(t.get("d", "")), "ret": round(float(t.get("ret") or 0.0), 4)}
                   for t in (daily.get("trades") or [])],
        "orders": [{"d": str(o.get("d", "")), "side": str(o.get("side", "")),
                    "amt": round(float(o.get("amt") or 0.0), 2)}
                   for o in (daily.get("orders") or [])],
    }
    cdata = {
        "default": default_key,
        "maxFee": round(max_fee, 2),
        "views": {k: info["view"] for k, info in views.items()},
        "raw": raw,
    }
    html = (
        '<div class="panel rv anim-only">'
        f'<div class="sechead"><span class="num">04</span><h2>回测与累计佣金</h2>'
        f'<div class="ptabs" role="group" aria-label="选择回测与累计佣金周期">{tabs}</div></div>'
        f'{_fee_block(pk, default_v, max_fee)}'
        '<div class="chart-legend">'
        '<span><i style="background:linear-gradient(90deg,#c0392b 50%,#1e7d54 50%)"></i>总资金净值</span>'
        '<span><i class="lg-hold"></i>持有对照（起点买入一直持有）</span>'
        f'<span><i style="background:#9aa1ab"></i>{_esc(pk.get("name", ""))}收盘价（右轴）</span>'
        '<span style="font-size:12px;color:var(--ink3)">净值 100 以上红 · 以下绿</span>'
        '<span class="zoom-hint" id="zoomHint">点图后滚轮缩放 · 拖动平移</span>'
        '</div>'
        f'<div class="hold-note" id="holdNote">{_esc(default_v.get("hold_note", ""))}</div>'
        f'<div class="chart-wrap">{view_html}<div class="cross-v"></div></div>'
        f'{_kpi_html(default_v["kpis"])}'
        f'<script class="cdata" type="application/json">{json.dumps(cdata, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")}</script>'
        '</div>'
    )
    return html, cdata


def dates_span(daily: dict) -> str:
    ds = daily["dates"]
    return f'{ds[0]} → {ds[-1]}'


def _body(pk: dict, rv: dict) -> tuple[str, dict | None]:
    if not pk.get("ok"):
        body = '<div class="body">' + _gate_panel(pk) + '</div>'
        return body, None
    backtest_html, data = _backtest_panel(pk, rv)
    body = (
        '<div class="body">'
        + _gate_panel(pk)
        + _path_panel(pk)
        + _ladder_and_rules(pk)
        + backtest_html
        + '</div>'
    )
    return body, data


def render_grid_page(pk: dict, rv: dict | None = None) -> str:
    rv = rv or {}
    tpl = TEMPLATE_PATH.read_text(encoding="utf-8")
    title = f'网格交易参数包 · {pk.get("name", "")} {pk.get("code", "")}'
    if not pk.get("ok"):
        passed = bool(pk.get("gates")) and all(g.get("ok") for g in pk.get("gates") or [])
        if passed or pk.get("stage") == "strategy":
            sub = "初筛硬门槛通过 · 策略层未通过，不生成网格参数"
            badge = "策略层未通过"
        else:
            sub = "未通过初筛硬门槛，不进入网格参数计算"
            badge = "初筛未通过"
        hero = (
            '<div class="hero">'
            f'<div><div class="kicker">网格交易参数包 · {_esc(pk.get("date", ""))}</div>'
            f'<h1>{_esc(pk.get("name", ""))}<small>{_esc(pk.get("code", ""))}</small></h1>'
            f'<div class="sub">{sub}</div></div>'
            f'<div class="badge"><i></i>{badge}</div></div>'
        )
    else:
        hero = _hero(pk)
    body, _ = _body(pk, rv)
    return tpl.replace("{{TITLE}}", _esc(title)).replace("{{BODY}}", hero + "\n" + body)
