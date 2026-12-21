"""把线 2 双卡（A 低吸买 / C 保护卖）的参数包与策略回测（本票）填进 v5 双卡合订模板。
纯字符串处理，确定性：同一输入必得同一份 HTML。"""
from __future__ import annotations

import json
import math
from pathlib import Path

TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "assets" / "report-template.html"
CLIENT_TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "assets" / "client-template.html"
STAMP = 0.0005
MIN_COMM = 5.0
A_PER_FALLBACK = 150000.0


def _money(x: float) -> str:
    return f"{int(round(x)):,}"


def _yuan(x: float) -> str:
    v = int(round(x))
    return ("−" if v < 0 else "+") + f"{abs(v):,}"


def _wan15(total_ret: float) -> str:
    return f"{150000.0 * (1.0 + total_ret) / 10000.0:.2f} 万"


def _pct(x: float, d: int = 2) -> str:
    v = x * 100.0
    sign = "−" if v < 0 else "+"
    return f"{sign}{abs(v):.{d}f}%"


def _dd(x: float) -> str:
    return "0.0%" if x >= -0.0005 else f"−{abs(x) * 100:.1f}%"


def _num(x: float) -> str:
    s = f"{x:.2f}".rstrip("0").rstrip(".")
    return s if s else "0"


def _nice_step(span: float) -> float:
    for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500):
        if span / s <= 5:
            return float(s)
    return 1000.0


def _nice_step_fine(span: float) -> float:
    for s in (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000):
        if span / s <= 5:
            return float(s)
    return 2000.0


def _fmt_px(v: float, step: float) -> str:
    d = 2 if step < 0.1 else (1 if step < 1 else 0)
    return f"{v:.{d}f}"


def build_zoom_svg(dates: list[str], strat: list[float], bench: list[float] | None,
                   px: list[float] | None = None) -> str:
    """左轴：策略净值（红实线）、对照（赭金虚线），两者按窗口起点=100 归一；
    右轴：股价（蓝线，元）。"""
    width, height = 700, 252
    xl, xr, yt, yb = 46.0, 648.0, 18.0, 200.0
    n = len(dates)
    if not n:
        return ""
    vals = list(strat) + ([v for v in bench if v is not None] if bench else [])
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.08 or 1.0
    lo, hi = lo - pad, hi + pad
    step = _nice_step(hi - lo)
    y0 = math.floor(lo / step) * step
    y1 = math.ceil(hi / step) * step
    pxlo, pxhi, pstep = 0.0, 0.0, 1.0
    if px:
        pxlo, pxhi = min(px), max(px)
        ppad = (pxhi - pxlo) * 0.06 or 1.0
        pxlo, pxhi = pxlo - ppad, pxhi + ppad
        pstep = _nice_step_fine(pxhi - pxlo)
        pxlo = math.floor(pxlo / pstep) * pstep
        pxhi = math.ceil(pxhi / pstep) * pstep

    def x_at(i: int) -> float:
        return xl if n <= 1 else xl + (xr - xl) * i / (n - 1)

    def y_at(v: float) -> float:
        return (yt + yb) / 2 if y1 <= y0 else yt + (y1 - v) / (y1 - y0) * (yb - yt)

    def yp_at(v: float) -> float:
        return (yt + yb) / 2 if pxhi <= pxlo else yt + (pxhi - v) / (pxhi - pxlo) * (yb - yt)

    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="策略回测（本票）净值曲线">',
        "<title>策略回测（本票）：策略净值、对照与股价（右轴，元）</title>",
        "<desc>该票 2023 年以来按本模式滚动回放；策略与对照按窗口起点归一为 100（左轴）；股价为元（右轴，蓝线）。</desc>",
    ]
    v = y0
    while v <= y1 + 1e-9:
        yy = y_at(v)
        parts.append(
            f'<line x1="{xl:.0f}" y1="{yy:.1f}" x2="{xr:.0f}" y2="{yy:.1f}" stroke="var(--line-soft)" stroke-width="1"/>'
            f'<text x="{xl - 6:.0f}" y="{yy + 3.5:.1f}" text-anchor="end" font-size="11" fill="var(--muted)">{_num(round(v, 2))}</text>'
        )
        v += step
    if px:
        pv = pxlo
        while pv <= pxhi + 1e-9:
            parts.append(
                f'<text x="{xr + 6:.0f}" y="{yp_at(pv) + 3.5:.1f}" text-anchor="start" font-size="10.5" fill="var(--c3)">{_fmt_px(pv, pstep)}</text>'
            )
            pv = round(pv + pstep, 4)
        pts = " ".join(f"{x_at(i):.1f},{yp_at(v):.1f}" for i, v in enumerate(px))
        parts.append(f'<polyline points="{pts}" fill="none" stroke="var(--c3)" stroke-width="1.7"/>')
    if bench:
        pts = " ".join(f"{x_at(i):.1f},{y_at(v):.1f}" for i, v in enumerate(bench) if v is not None)
        if pts:
            parts.append(f'<polyline points="{pts}" fill="none" stroke="var(--c2)" stroke-width="1.9" stroke-dasharray="7 4"/>')
    pts = " ".join(f"{x_at(i):.1f},{y_at(v):.1f}" for i, v in enumerate(strat))
    parts.append(f'<polyline points="{pts}" fill="none" stroke="var(--c1)" stroke-width="2.2"/>')
    for i in range(5):
        k = round((n - 1) * i / 4)
        anchor = "start" if i == 0 else ("end" if i == 4 else "middle")
        parts.append(
            f'<text x="{x_at(k):.1f}" y="{height - 16}" text-anchor="{anchor}" font-size="11" fill="var(--muted)">{dates[k][:7].replace("-", ".")}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _prow(k: str, v: str, tag: str = "") -> str:
    tg = f'<i class="keytag">{tag}</i>' if tag else ""
    return f'<div class="prow"><span>{k}{tg}</span><b>{v}</b></div>'


def _fee_block(amount: float, sell_only: bool = False, n: int | None = None) -> tuple[str, str]:
    tiers = (("万1", 0.0001), ("万2", 0.0002), ("万3", 0.0003), ("万5", 0.0005))
    rows = []
    costs = []
    for nm, rate in tiers:
        if sell_only:
            c = max(amount * rate, MIN_COMM) + amount * STAMP
        else:
            c = max(amount * rate, MIN_COMM) * 2 + amount * STAMP
        costs.append((nm, c))
    cmax = max(c for _, c in costs) or 1.0
    for nm, c in costs:
        base = nm == "万1"
        w = max(6, int(round(c / cmax * 100)))
        total = c if n is None else c * n
        rows.append(
            f'<div class="frow{" base" if base else ""}">'
            f'<span class="frate">{nm}{"<em>基准</em>" if base else ""}</span>'
            f'<span class="fnet">{_money(total)}<small>元</small></span>'
            f'<span class="fbarbox"><i style="width:{w}%"></i></span>'
            f'<span class="fcost"><b>{c / amount * 100:.3f}%</b></span></div>'
        )
    side = "sell" if sell_only else "rt"
    head2 = "卖出费用" if sell_only else "成交费用"
    cnt = "" if n is None else f' · <span class="feecnt">{n}</span> 笔'
    ref = (costs[-1][1] * n) if n else 0.0
    html = (
        f'<div class="feehz" data-amount="{amount:g}" data-side="{side}" data-ref="{ref:.2f}">'
        f'<div class="frow head"><span>全佣费率</span><span>{head2}{cnt}</span>'
        '<span>柱长＝费用</span><span>占单笔</span></div>' + "".join(rows) + "</div>"
    )
    if sell_only:
        base_note = (
            f"以示例 {_money(amount)} 元持仓卖出为例 · 单边：佣金 + 印花 0.05% · 基准万1 · 5 元最低佣金"
        )
    else:
        base_note = (
            f"以单票预算 30% 本金（示例 {_money(amount)} 元）往返为例 · 双边佣金 + 卖出印花 0.05% · 基准万1 · 5 元最低佣金"
        )
    if n is not None:
        note = f"窗口内 {'平仓' if sell_only else '成交'} {n} 笔 · " + base_note
    else:
        note = base_note
    return html, note


def _review_stats(kind: str, rv: dict, daily: dict) -> str:
    """回测摘要 6 格：首格黑底突出策略净值，其余格列关键指标；与前端 calcStats() 输出一致。"""
    strat = daily["strat"]
    ret = strat[-1] / strat[0] - 1.0 if strat and strat[0] else 0.0
    nav = f"{100.0 * (1.0 + ret):.1f}"
    wr = f'{rv["win_rate"] * 100:.0f}%' if rv.get("win_rate") is not None else "—"
    ar = _pct(rv["avg_ret"]) if rv.get("avg_ret") is not None else "—"
    bret = None
    if daily.get("bench") and daily["bench"][0]:
        bret = daily["bench"][-1] / daily["bench"][0] - 1.0
    def cell(label: str, val: str) -> str:
        return f'<div class="stat"><span>{label}</span><b>{val}</b></div>'
    head = f'<div class="stat nav"><span>策略净值</span><b>{nav}</b><i>4 年总收益 {_pct(ret)}</i></div>'
    if kind == "A":
        return (head + cell("成交笔数", rv["n_trades"]) + cell("胜率", wr) + cell("平均每笔", ar)
                + (cell("持有对照", _pct(bret)) if bret is not None else "")
                + cell("最大回撤", _dd(rv["max_dd"])))
    if kind == "C":
        return (head + cell("平仓笔数", rv["n_trades"]) + cell("胜率", wr) + cell("平均每笔", ar)
                + (cell("不挂止损对照", _pct(bret)) if bret is not None else "")
                + cell("最大回撤", _dd(rv["max_dd"])))
    return (head + cell("期数", rv["n_periods"]) + cell("有成交", f'{rv["n_traded"]} 期')
            + cell("期胜率", wr) + cell("期均", ar) + cell("最大回撤", _dd(rv["max_dd"])))


def _review_block(kind: str, pk: dict, rv: dict) -> str:
    """策略回测（本票）：6 格摘要 + 走势图（策略 / 对照 / 股价）+ json。kind = A / B / C。"""
    daily = rv.get("daily")
    if not daily or not daily["dates"]:
        return '<div class="bmeta"><span>样本期内无可用日线序列</span></div>'
    svg = build_zoom_svg(daily["dates"], daily["strat"], daily.get("bench"), daily.get("px"))
    js = json.dumps(daily, ensure_ascii=False, separators=(",", ":"))
    per = daily.get("per_amt") or A_PER_FALLBACK
    stats = _review_stats(kind, rv, daily)
    if kind == "A":
        per_order = pk.get("per_order") or A_PER_FALLBACK
        meta = (f"示例单票 30% 本金（{_num(per_order / 10000.0)} 万）· 复利 · 万1 佣金（5 元地板）")
        lg1, lg2 = "策略净值", "该票持有（含分红）"
    elif kind == "C":
        per_pct = per / A_PER_FALLBACK * 100.0
        meta = (f"示例 15 万（复利）· 每 5 交易日入场（每笔 {per_pct:g}%，持 40 日）· 万1 佣金（5 元地板）")
        lg1, lg2 = f'挂止损 {pk.get("stop_pct", 9):g}%', "不挂止损（持 40 日）"
    else:
        meta = "示例 15 万（复利）· 每 20 交易日一期 · 万1 佣金（5 元地板）"
        lg1, lg2 = "策略净值", "该票持有（含分红）"
    return (
        f'<div class="rstats">{stats}</div>'
        f'<div class="zbar"><span class="zl">点图后滚轮缩放 · 拖动平移</span>'
        '<span class="zbtns">'
        '<button type="button" data-span="21">1 个月</button>'
        '<button type="button" data-span="60">3 个月</button>'
        '<button type="button" data-span="120">6 个月</button>'
        '<button type="button" data-span="245">1 年</button>'
        '<button type="button" data-span="730">3 年</button>'
        '<button type="button" data-span="all" class="on">全部</button></span>'
        f'<span class="zr"></span></div>'
        f'<div class="chartbox">{svg}<div class="ctip"></div></div>'
        f'<div class="lg"><span><i class="s1"></i>{lg1}</span>'
        f'<span><i class="s2"></i>{lg2}</span>'
        f'<span><i class="s3"></i>股价（右轴）</span></div>'
        f'<div class="bmeta"><span>样本 {daily["dates"][0]} → {daily["dates"][-1]} · '
        f'{len(daily["dates"])} 交易日 · {meta}</span></div>'
        f'<script class="cdata" type="application/json">{js}</script>'
    )


def _panel_a(pk: dict, rv: dict) -> str:
    ok = pk.get("ok", False)
    vcls = "" if ok else " nogo"
    verdict = f'跌 {pk.get("atr_k", 5):g}×ATR 后反弹接回' if ok else "不做"
    why = "" if ok else f'<div class="vwhy">{pk.get("why", "")}</div>'
    per_order = pk.get("per_order") or A_PER_FALLBACK
    if ok:
        bp = pk.get("bounce_pct", 0.5)
        s1 = (f'<div><span>监控价</span><b>{pk["trigger"]:.2f}</b>'
              f'<small>反弹 {bp:.2f}% 成交</small></div>')
        s2 = (f'<div><span>有效期</span><b>{pk["valid"]["D"]} 交易日<em>至 {pk["valid"]["to_date"]}</em></b>'
              f'<small>第 {pk["period_no"]} 期 · 单卡单次</small></div>')
        s3 = (f'<div><span>单票预算</span><b>30%<em>本金</em></b>'
              f'<small>示例 50 万 → {per_order / 10000:g} 万 · {_money(pk["shares"])} 股</small></div>')
        rows = (
            _prow("监控价", f'{pk["trigger"]:.2f}')
            + _prow("反弹幅度", f'{bp:.2f}%')
            + _prow("股数", f'{_money(pk["shares"])} 股')
            + _prow("截止日期", f'{pk["valid"]["to_date"]}')
        )
        setup = (
            '<div class="steps">'
            '<div class="step"><span class="n">01</span>交易 → 智能交易 → 反弹买入</div>'
            '<div class="step"><span class="n">02</span>照卡填：监控价 / 反弹幅度 / 数量 / 截止日</div>'
            '<div class="step"><span class="n">03</span>成交后第 5 交易日收盘前卖同股数；没成交到期自动作废</div>'
            "</div>"
        )
        mon = (
            f'<li><b>成交</b>跌破 {pk["trigger"]:.2f} 后，从低点反弹 {bp:.2f}% 才买入</li>'
            f'<li><b>到期</b>{pk["valid"]["to_date"]} 没触发即作废，单卡单次</li>'
        )
    else:
        s1 = '<div><span>监控价</span><b>—</b><small>不建单</small></div>'
        s2 = '<div><span>有效期</span><b>—</b><small>—</small></div>'
        s3 = '<div><span>单票预算</span><b>—</b><small>不建单</small></div>'
        rows = _prow("当前状态", "不做（条件不满足）")
        setup = '<div class="steps"><div class="step"><span class="n">—</span>不建单</div></div>'
        mon = '<li><b>不做</b>无需监控 · 下一交易日重评</li>'

    fee_html, fee_note = (_fee_block(per_order, sell_only=False, n=rv.get("n_trades"))
                          if ok else ("", "不做，无费用测算。"))
    sec04 = _review_block("A", pk, rv)
    return (
        f'<section class="mpanel active" data-mode="a">'
        f'<section class="verdict{vcls}"><div class="vlabel">操作建议</div><h2>{verdict}</h2>{why}</section>'
        f'<div class="stripe">{s1}{s2}{s3}</div>'
        f'<div class="duo">'
        f'<section class="sec"><div class="shead"><span class="num">01</span><h3>关键参数</h3>'
        '<span class="hint">4 个数</span></div>' + rows + "</section>"
        f'<div class="side">'
        f'<section class="sec"><div class="shead"><span class="num">02</span><h3>设置</h3></div>' + setup + "</section>"
        f'<section class="sec"><div class="shead"><span class="num">03</span><h3>监控</h3></div>'
        f'<ul class="mon">{mon}</ul></section>'
        '</div></div>'
        f'<section class="sec"><div class="shead"><span class="num">04</span><h3>策略回测（本票）</h3></div>' + sec04 + "</section>"
        f'<section class="sec"><div class="shead"><span class="num">05</span><h3>费率影响</h3>'
        '<span class="hint">低吸买 · 单票 30% 本金往返</span></div>' + fee_html +
        f'<div class="feenote">{fee_note}</div></section>'
        "</section>"
    )


def _panel_b(pk: dict, rv: dict) -> str:
    ok = pk.get("ok", False)
    vcls = "" if ok else " nogo"
    verdict = "网格交易" if ok else "不做"
    why = "" if ok else f'<div class="vwhy">{pk.get("why", "")}</div>'
    if ok:
        s1 = (f'<div><span>基准价</span><b>{pk["close"]:.2f}</b>'
              f'<small>区间 {pk["lo"]:.2f} – {pk["hi"]:.2f}</small></div>')
        s2 = (f'<div><span>步长</span><b>{pk["step"]:.2f}<em>元 · {pk["step_pct"]:.2f}%</em></b>'
              '<small>0.5 × ATR20</small></div>')
        s3 = (f'<div><span>有效期</span><b>{pk["valid"]["D"]} 交易日<em>至 {pk["valid"]["to_date"]}</em></b>'
              '<small>20 交易日一期</small></div>')
        rows = (
            _prow("初始基准价", f'{pk["close"]:.2f}')
            + _prow("每下跌 / 每上涨 幅度", f'{pk["step_pct"]:.2f}%<em>（{pk["step"]:.2f} 元）</em>')
            + _prow("价格区间", f'{pk["lo"]:.2f} – {pk["hi"]:.2f}')
            + _prow("每笔委托数量", f'{_money(pk["shares"])} 股<em>≈ {_money(pk["amount"])} 元</em>')
            + _prow("最大持仓 / 最小底仓", f'{pk["max_lots"]} 笔 / 0')
            + _prow("有效期", f'{pk["valid"]["D"]} 交易日 <em>至 {pk["valid"]["to_date"]}</em>')
        )
        setup = (
            '<div class="steps">'
            '<div class="step"><span class="n">01</span>交易 → 智能交易 → 网格交易</div>'
            '<div class="step"><span class="n">02</span>照 01 填：步长 / 区间 / 每笔股数 / 最大持仓</div>'
            '<div class="step"><span class="n">03</span>到期或越界 → 按新价重设</div>'
            "</div>"
        )
        mon = (
            '<li><b>基准</b>触发后基准价＝最新价</li>'
            '<li><b>成交</b>触发≠成交 · 当日未成作废</li>'
            f'<li><b>越界</b>跌破 {pk["lo"]:.2f} 或涨过 {pk["hi"]:.2f} 结束</li>'
            '<li><b>变动</b>除权除息失效</li>'
        )
    else:
        s1 = '<div><span>基准价</span><b>—</b><small>不建单</small></div>'
        s2 = '<div><span>步长</span><b>—</b><small>—</small></div>'
        s3 = '<div><span>有效期</span><b>—</b><small>—</small></div>'
        rows = _prow("当前状态", "不做（条件不满足）")
        setup = '<div class="steps"><div class="step"><span class="n">—</span>不建单</div></div>'
        mon = '<li><b>不做</b>无需监控 · 下一交易日重评</li>'

    fee_html, fee_note = _fee_block(pk.get("amount", 0.0) or 0.0, n=rv.get("n_trades")) if ok else ("", "不做，无费用测算。")
    sec05 = _review_block("B", pk, rv)
    return (
        f'<section class="mpanel" data-mode="b">'
        f'<section class="verdict{vcls}"><div class="vlabel">操作建议</div><h2>{verdict}</h2>{why}</section>'
        f'<div class="stripe">{s1}{s2}{s3}</div>'
        f'<div class="duo">'
        f'<section class="sec"><div class="shead"><span class="num">01</span><h3>关键参数</h3></div>' + rows + "</section>"
        f'<div class="side">'
        f'<section class="sec"><div class="shead"><span class="num">02</span><h3>设置</h3></div>' + setup + "</section>"
        f'<section class="sec"><div class="shead"><span class="num">03</span><h3>监控</h3></div>'
        f'<ul class="mon">{mon}</ul></section>'
        f'</div></div>'
        f'<section class="sec"><div class="shead"><span class="num">04</span><h3>费率影响</h3></div>' + fee_html +
        f'<div class="feenote">{fee_note}</div></section>'
        f'<section class="sec"><div class="shead"><span class="num">05</span><h3>策略回测（本票）</h3></div>' + sec05 + "</section>"
        "</section>"
    )


def _panel_c(pk: dict, rv: dict) -> str:
    ok = pk.get("ok", False)
    vcls = "" if ok else " nogo"
    verdict = f'挂止损 {pk.get("stop_pct", 9):g}%' if ok else "不做"
    why = "" if ok else f'<div class="vwhy">{pk.get("why", "")}</div>'
    if ok:
        s1 = (f'<div><span>基准价</span><b>{pk["base"]:.2f}</b>'
              f'<small>前一交易日收盘 · App 里手动改</small></div>')
        s2 = (f'<div><span>止损价</span><b>{pk["stop_price"]:.2f}</b>'
              f'<small>幅度 {pk["stop_pct"]:.2f}% · 基准价 × {1 - pk["stop_pct"] / 100:.2f}</small></div>')
        s3 = (f'<div><span>有效期</span><b>{pk["valid"]["D"]} 交易日<em>至 {pk["valid"]["to_date"]}</em></b>'
              f'<small>到期按新价重设</small></div>')
        rows = (
            _prow("基准价", f'{pk["base"]:.2f}<em>前一交易日收盘</em>', "必改①")
            + _prow(f'止损幅度（固定 {pk.get("stop_pct", 9):g}%）',
                    f'{pk["stop_pct"]:.2f}%<em>基准价 × {1 - pk["stop_pct"] / 100:.2f}</em>', "照抄②")
            + _prow("止损价", f'{pk["stop_price"]:.2f}')
            + _prow("委托价", "即时买一价")
            + _prow("委托数量", "全部持仓", "照抄③")
            + _prow("止盈", "不设")
            + _prow("有效期", f'{pk["valid"]["D"]} 交易日 <em>至 {pk["valid"]["to_date"]}</em>')
        )
        setup = (
            '<div class="steps">'
            '<div class="step"><span class="n">01</span>交易 → 智能交易 → 止盈止损</div>'
            + f'<div class="step"><span class="n">02</span>照 01 填：基准价改前收 / 止损 {pk.get("stop_pct", 9):g}% / 全部持仓 / 即时买一价 / 止盈不填</div>'
            + '<div class="step"><span class="n">03</span>到期或成交后 → 按新价重设</div>'
            "</div>"
        )
        mon = (
            f'<li><b>触发</b>跌破 {pk["stop_price"]:.2f} 即委托</li>'
            '<li><b>成交</b>触发≠成交 · 当日未成作废</li>'
            f'<li><b>到期</b>{pk["valid"]["to_date"]} 失效 · 到期复核</li>'
            '<li><b>变动</b>除权除息失效</li>'
        )
    else:
        s1 = '<div><span>基准价</span><b>—</b><small>不建单</small></div>'
        s2 = '<div><span>止损价</span><b>—</b><small>—</small></div>'
        s3 = '<div><span>有效期</span><b>—</b><small>—</small></div>'
        rows = _prow("当前状态", "不做（条件不满足）")
        setup = '<div class="steps"><div class="step"><span class="n">—</span>不建单</div></div>'
        mon = '<li><b>不做</b>无需监控 · 下一交易日重评</li>'

    fee_amount = 150000.0
    fee_html, fee_note = (_fee_block(fee_amount, sell_only=True, n=rv.get("n_trades"))
                          if ok else ("", "不做，无费用测算。"))
    sec04 = _review_block("C", pk, rv)
    return (
        f'<section class="mpanel" data-mode="c">'
        f'<section class="verdict{vcls}"><div class="vlabel">操作建议</div><h2>{verdict}</h2>{why}</section>'
        f'<div class="stripe">{s1}{s2}{s3}</div>'
        f'<div class="duo">'
        f'<section class="sec"><div class="shead"><span class="num">01</span><h3>关键参数</h3>'
        '<span class="hint">三数卡：基准价 / 止损幅度 / 全部持仓</span></div>' + rows + "</section>"
        f'<div class="side">'
        f'<section class="sec"><div class="shead"><span class="num">02</span><h3>设置</h3></div>' + setup + "</section>"
        f'<section class="sec"><div class="shead"><span class="num">03</span><h3>监控</h3></div>'
        f'<ul class="mon">{mon}</ul></section>'
        '</div></div>'
        f'<section class="sec"><div class="shead"><span class="num">04</span><h3>策略回测（本票）</h3></div>' + sec04 + "</section>"
        f'<section class="sec"><div class="shead"><span class="num">05</span><h3>费率影响</h3>'
        f'<span class="hint">保护卖 · 全部持仓（示例 {fee_amount / 10000:g} 万）</span></div>' + fee_html +
        f'<div class="feenote">{fee_note}</div></section>'
        "</section>"
    )


def _pick_a(pa: dict) -> str:
    if pa.get("ok"):
        val = f'<b>{pa["trigger"]:.2f}</b> 监控价 · 单票预算 30% 本金'
    else:
        val = f'<b>—</b> 本期不发' + (f' · {pa.get("why")}' if pa.get("why") else "")
    return (
        '<button type="button" class="pick active" data-pick="a" role="tab" aria-selected="true">'
        '<span class="ptop"><span class="pno">①</span><span class="pname">低吸买卡</span><span class="pwho">空仓用</span></span>'
        f'<span class="pval">{val}</span></button>'
    )


def _pick_c(pc: dict) -> str:
    if pc.get("ok"):
        base = pc["base"]
        factor = 1 - pc.get("stop_pct", 9) / 100.0
        val = f'<b>{pc["stop_price"]:.2f}</b> 止损价 · 基准 {base:.2f} × {factor:.2f} · 全部持仓'
    else:
        val = f'<b>—</b> 本期不发' + (f' · {pc.get("why")}' if pc.get("why") else "")
    return (
        '<button type="button" class="pick" data-pick="c" role="tab" aria-selected="false">'
        '<span class="ptop"><span class="pno">②</span><span class="pname">保护卖卡</span><span class="pwho">持仓用</span></span>'
        f'<span class="pval">{val}</span></button>'
    )


def render_page(pa: dict, ra: dict, pc: dict, rc: dict) -> str:
    """线 2 双卡合订：同一张 HTML 顶部切换 ① 低吸买卡 / ② 保护卖卡。"""
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    date = pa["date"]
    name = pa["name"]
    code = pa["code"]
    chg = pa.get("chg_pct", 0.0)
    if abs(chg) < 0.005:
        chg_class, chg_text = "flat", "0.00%"
    elif chg > 0:
        chg_class, chg_text = "up", _pct(chg / 100.0, 2)
    else:
        chg_class, chg_text = "dn", _pct(chg / 100.0, 2)
    tokens = {
        "{{TITLE}}": f"{name} {code} · 智能交易推荐单 · 双卡合订 · {date}",
        "{{DATE}}": date,
        "{{NAME}}": name,
        "{{CODE}}": code,
        "{{PX}}": f"{pa['close']:.2f}",
        "{{CHG_CLASS}}": chg_class,
        "{{CHG_TEXT}}": chg_text,
        "{{PICK_A}}": _pick_a(pa),
        "{{PICK_C}}": _pick_c(pc),
        "{{PANEL_A}}": _panel_a(pa, ra),
        "{{PANEL_C}}": _panel_c(pc, rc),
        "{{FOOT_DISC}}": (
            f"数据日期 {date} · 来源 腾讯行情（不复权）· 规则 v2（低吸买卡 / 保护卖卡）· "
            "参数不是收益承诺，触发≠成交 · 不构成投资建议"
        ),
    }
    html = template
    for k, v in tokens.items():
        html = html.replace(k, v)
    if "{{" in html and "}}" in html:
        raise RuntimeError("模板仍有未替换占位符")
    return html


# ================= 客户版参数卡（一张纸合并两张卡：先分流空仓/持仓，再给数字 + App 步骤） =================
def _client_block_a(pk: dict) -> str:
    bh = ('<div class="bhead"><span class="no">①</span><b>低吸买卡</b>'
          '<span class="who-tag">空仓用 · 跌了反弹才接，不接飞刀</span></div>')
    if not pk.get("ok"):
        return (f'<section class="blk a">{bh}'
                f'<div class="nogo">这只票本期不发低吸买卡<small>{pk.get("why", "条件不满足")}</small></div></section>')
    return (
        f'<section class="blk a">{bh}'
        '<div class="who">手里<b>没有</b>这只票，想等它跌下来再买一批'
        '<small>已经拿着这只票 → 看下面 ② 保护卖卡</small></div>'
        '<div class="lead">照这 4 个数填<em>原样抄，不用自己算</em></div>'
        '<div class="nums">'
        f'<div class="num hero"><div class="k"><b>①</b>跌到多少开始等（监控价）</div>'
        f'<div class="v">{pk["trigger"]:.2f}</div><div class="s">跌到这个价后开始盯反弹</div></div>'
        f'<div class="num"><div class="k"><b>②</b>反弹多少才买（反弹幅度）</div>'
        f'<div class="v">{pk.get("bounce_pct", 0.5):.2f}<small>%</small></div><div class="s">从低点涨回来这么多才买，不接飞刀</div></div>'
        f'<div class="num"><div class="k"><b>③</b>买多少（数量）</div>'
        f'<div class="v">{_money(pk["shares"])}<small>股</small></div><div class="s">约 {_money(pk["amount"])} 元</div></div>'
        f'<div class="num"><div class="k"><b>④</b>挂到哪天（截止日期）</div>'
        f'<div class="v" style="font-size:28px">{pk["valid"]["to_date"]}</div>'
        f'<div class="s">{pk["valid"]["D"]} 个交易日有效</div></div>'
        '</div>'
        '<div class="lead">手机上怎么设<em>一创智富通 App · 3 步</em></div>'
        '<ol class="ol">'
        '<li><b>交易 → 智能交易 → 反弹买入</b></li>'
        f'<li>股票选 <b>{pk["code"]}</b>；监控价填 <b>{pk["trigger"]:.2f}</b>；反弹幅度选「自定义」填 <b>{pk.get("bounce_pct", 0.5):.2f}%</b>；'
        f'数量填 <b>{_money(pk["shares"])} 股</b>；截止日期选 <b>{pk["valid"]["to_date"]}</b></li>'
        '<li>核对一遍，提交 <i>（挂好后不用盯着）</i></li>'
        '</ol>'
        '<div class="lead">买成之后要做什么<em>只有两件事</em></div>'
        '<div class="todo">'
        f'<div><b>第 5 个交易日收盘前，把这 {_money(pk["shares"])} 股全部卖掉</b>'
        '<span>客户经理第 4 天会提醒你；不看涨跌，到点就卖</span></div>'
        f'<div><b>没买到？</b><span>到期自动作废，这期就结束了；每 5 个交易日出一张新卡（下次重设 {pk["next_reset"]}）</span></div>'
        '</div></section>'
    )


def _client_block_c(pk: dict) -> str:
    bh = ('<div class="bhead"><span class="no">②</span><b>保护卖卡</b>'
          '<span class="who-tag">已持仓用 · 跌破就卖</span></div>')
    if not pk.get("ok"):
        return (f'<section class="blk c">{bh}'
                f'<div class="nogo">这只票本期不发保护卖卡<small>{pk.get("why", "条件不满足")}</small></div></section>')
    return (
        f'<section class="blk c">{bh}'
        '<div class="who"><b>已经拿着</b>这只票，想设一条「跌破就卖」的底线'
        '<small>现在是空仓 → 看上面 ① 低吸买卡</small></div>'
        '<div class="lead">照这 3 个数填<em>原样抄，不用自己算</em></div>'
        '<div class="nums three">'
        f'<div class="num hero"><div class="k"><b>①</b>基准价<i>要手动改</i></div>'
        f'<div class="v">{pk["base"]:.2f}</div><div class="s">= 前一交易日收盘；别用 App 默认的成本价</div></div>'
        f'<div class="num"><div class="k"><b>②</b>止损幅度</div>'
        f'<div class="v">{pk["stop_pct"]:.2f}<small>%</small></div>'
        f'<div class="s">跌破 <b>{pk["stop_price"]:.2f}</b> 元就自动卖</div></div>'
        '<div class="num"><div class="k"><b>③</b>卖出数量</div>'
        '<div class="v" style="font-size:28px">全部持仓</div><div class="s">手里有多少股就填多少（可卖零股）</div></div>'
        '</div>'
        '<div class="lead">手机上怎么设<em>一创智富通 App · 3 步</em></div>'
        '<ol class="ol">'
        '<li><b>交易 → 智能交易 → 止盈止损</b></li>'
        f'<li>股票选 <b>{pk["code"]}</b>；基准价手动改成 <b>{pk["base"]:.2f}</b>；止损条件填 <b>{pk["stop_pct"]:.2f}%</b>；'
        f'<b>止盈条件不填</b>；委托价选「即时买一价」；数量选「全部持仓」；截止日期选 <b>{pk["valid"]["to_date"]}</b></li>'
        '<li>核对一遍，提交</li>'
        '</ol>'
        '<div class="lead">设好之后会怎样<em>三种情况</em></div>'
        '<div class="todo">'
        f'<div><b>跌到 {pk["stop_price"]:.2f} 元（或更低）</b><span>系统自动报单卖出全部持仓；以「当日委托」成交回执为准</span></div>'
        f'<div><b>一直没跌破</b><span>{pk["valid"]["D"]} 个交易日后自动到期；到期后按最新价格重新给数</span></div>'
        '<div><b>遇到除权除息</b><span>这张单会自动失效，需要重新设</span></div>'
        '</div></section>'
    )


def render_client_page(pa: dict, pc: dict) -> str:
    """客户版：一只票一张纸、上下两张卡（① 低吸买 · 空仓用；② 保护卖 · 已持仓用）。"""
    template = CLIENT_TEMPLATE_PATH.read_text(encoding="utf-8")
    date, name, code = pa["date"], pa["name"], pa["code"]
    chg = pa.get("chg_pct", 0.0)
    if abs(chg) < 0.005:
        chg_class, chg_text = "flat", "0.00%"
    elif chg > 0:
        chg_class, chg_text = "up", _pct(chg / 100.0, 2)
    else:
        chg_class, chg_text = "dn", _pct(chg / 100.0, 2)
    tokens = {
        "{{TITLE}}": f"{name} {code} · 客户参数卡 · {date}",
        "{{NO}}": f"NO. {date.replace('-', '')}-{code}",
        "{{NAME}}": name,
        "{{CODE}}": code,
        "{{ASOF}}": date,
        "{{PX}}": f"{pa['close']:.2f}",
        "{{CHG_CLASS}}": chg_class,
        "{{CHG_TEXT}}": chg_text,
        "{{BLOCK_A}}": _client_block_a(pa),
        "{{BLOCK_C}}": _client_block_c(pc),
        "{{FOOT}}": (
            f"数据日期 {date} · 行情来源 腾讯（不复权）· 本卡供内部演示，不构成投资建议，不承诺收益；"
            "触发 ≠ 成交，跌停或急跌可能买不到、卖不掉；请照卡片数字填写，不要自己改价。<br>"
            "金额示例按 15 万单卡预算计算；按自己的资金等比例调整数量即可。"
        ),
    }
    html = template
    for k, v in tokens.items():
        html = html.replace(k, v)
    return html


def render_pool_page(rows):
    from sto_pool import render_pool_page as _r
    return _r(rows)
