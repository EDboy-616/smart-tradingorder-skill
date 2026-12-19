"""把两套策略（A 条件单·5 天重设 / B 网格交易）的参数包 + 本票体检填进 v5 模板。
纯字符串处理，确定性：同一输入必得同一份 HTML。"""
from __future__ import annotations

import json
import math
from pathlib import Path

TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "assets" / "report-template.html"
STAMP = 0.0005
MIN_COMM = 5.0


def _money(x: float) -> str:
    return f"{int(round(x)):,}"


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


def build_zoom_svg(dates: list[str], strat: list[float], bench: list[float] | None) -> str:
    width, height = 700, 252
    xl, xr, yt, yb = 46.0, 692.0, 18.0, 200.0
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

    def x_at(i: int) -> float:
        return xl if n <= 1 else xl + (xr - xl) * i / (n - 1)

    def y_at(v: float) -> float:
        return (yt + yb) / 2 if y1 <= y0 else yt + (y1 - v) / (y1 - y0) * (yb - yt)

    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="本票体检净值曲线">',
        "<title>本票体检：策略净值与该票持有对比</title>",
        "<desc>该票 2023 年以来按本模式滚动回放，与买入持有（含分红）对比，起点归一为 100。</desc>",
    ]
    v = y0
    while v <= y1 + 1e-9:
        yy = y_at(v)
        parts.append(
            f'<line x1="{xl:.0f}" y1="{yy:.1f}" x2="{xr:.0f}" y2="{yy:.1f}" stroke="var(--line-soft)" stroke-width="1"/>'
            f'<text x="{xl - 6:.0f}" y="{yy + 3.5:.1f}" text-anchor="end" font-size="11" fill="var(--muted)">{_num(round(v, 2))}</text>'
        )
        v += step
    if bench:
        pts = " ".join(f"{x_at(i):.1f},{y_at(v):.1f}" for i, v in enumerate(bench) if v is not None)
        if pts:
            parts.append(f'<polyline points="{pts}" fill="none" stroke="var(--c2)" stroke-width="1.5"/>')
    pts = " ".join(f"{x_at(i):.1f},{y_at(v):.1f}" for i, v in enumerate(strat))
    parts.append(f'<polyline points="{pts}" fill="none" stroke="var(--c1)" stroke-width="2"/>')
    for i in range(5):
        k = round((n - 1) * i / 4)
        anchor = "start" if i == 0 else ("end" if i == 4 else "middle")
        parts.append(
            f'<text x="{x_at(k):.1f}" y="{height - 16}" text-anchor="{anchor}" font-size="11" fill="var(--muted)">{dates[k][:7].replace("-", ".")}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _prow(k: str, v: str) -> str:
    return f'<div class="prow"><span>{k}</span><b>{v}</b></div>'


def _fee_block(amount: float) -> tuple[str, str]:
    tiers = (("万1", 0.0001), ("万2", 0.0002), ("万3", 0.0003), ("万5", 0.0005))
    rows = []
    costs = []
    for nm, rate in tiers:
        c = max(amount * rate, MIN_COMM) * 2 + amount * STAMP
        costs.append((nm, c))
    cmax = max(c for _, c in costs) or 1.0
    for nm, c in costs:
        base = nm == "万2"
        w = max(6, int(round(c / cmax * 100)))
        rows.append(
            f'<div class="frow{" base" if base else ""}">'
            f'<span class="frate">{nm}{"<em>基准</em>" if base else ""}</span>'
            f'<span class="fnet">{_money(c)}<small>元</small></span>'
            f'<span class="fbarbox"><i style="width:{w}%"></i></span>'
            f'<span class="fcost"><b>{c / amount * 100:.3f}%</b></span></div>'
        )
    html = (
        '<div class="feehz"><div class="frow head"><span>全佣费率</span><span>往返费用</span>'
        '<span>柱长＝费用</span><span>占单笔</span></div>' + "".join(rows) + "</div>"
    )
    note = (
        f"按单笔 {_money(amount)} 元计（买+卖）：往返 = 买佣 + 卖佣 + 印花 0.05%；"
        "5 元最低佣金。金额越小，5 元地板占比越高。"
    )
    return html, note


def _review_block(kind: str, pk: dict, rv: dict) -> str:
    """05 本票体检：数字 + 走势图 + json。"""
    daily = rv.get("daily")
    if not daily or not daily["dates"]:
        return '<div class="bmeta"><span>样本期内无可用日线序列</span></div>'
    svg = build_zoom_svg(daily["dates"], daily["strat"], daily.get("bench"))
    js = json.dumps(daily, ensure_ascii=False, separators=(",", ":"))
    if kind == "A":
        wr = f'{rv["win_rate"] * 100:.0f}%' if rv.get("win_rate") is not None else "—"
        ar = _pct(rv["avg_ret"]) if rv.get("avg_ret") is not None else "—"
        stats = (
            f'<span>成交 <b>{rv["n_trades"]}</b> 笔（发单 {rv["n_orders"]} 张）</span>'
            f'<span>胜率 <b>{wr}</b></span>'
            f'<span>平均每笔 <b>{ar}</b></span>'
            f'<span>4 年总收益 <b>{_pct(rv["total_ret"])}</b></span>'
            f'<span>最大回撤 <b>{_dd(rv["max_dd"])}</b></span>'
        )
        meta = "15 万（复利）· 万2 佣金 · T+1 · 日线近似"
    else:
        wr = f'{rv["win_rate"] * 100:.0f}%' if rv.get("win_rate") is not None else "—"
        ar = _pct(rv["avg_ret"]) if rv.get("avg_ret") is not None else "—"
        stats = (
            f'<span>期数 <b>{rv["n_periods"]}</b></span>'
            f'<span>有成交 <b>{rv["n_traded"]}</b> 期</span>'
            f'<span>期胜率 <b>{wr}</b></span>'
            f'<span>期均 <b>{ar}</b></span>'
            f'<span>每期触发 <b>{rv["triggers"]:.1f}</b> 次</span>'
            f'<span>4 年总收益 <b>{_pct(rv["total_ret"])}</b></span>'
            f'<span>最大回撤 <b>{_dd(rv["max_dd"])}</b></span>'
        )
        meta = "15 万（复利）· 每 20 交易日一期 · 万2 佣金 · T+1 · 日线近似"
    return (
        f'<div class="rstats">{stats}</div>'
        f'<div class="zbar"><span class="zl">时间轴 · 滚轮缩放 / 拖动平移</span>'
        '<span class="zbtns">'
        '<button type="button" data-span="21">1 个月</button>'
        '<button type="button" data-span="60">3 个月</button>'
        '<button type="button" data-span="120">6 个月</button>'
        '<button type="button" data-span="245">1 年</button>'
        '<button type="button" data-span="730">3 年</button>'
        '<button type="button" data-span="all" class="on">全部</button></span>'
        f'<span class="zr"></span></div>'
        f'<div class="chartbox">{svg}<div class="ctip"></div></div>'
        '<div class="lg"><span><i style="background:var(--c1)"></i>策略净值</span>'
        '<span><i style="background:var(--c2)"></i>该票持有（含分红）</span></div>'
        f'<div class="bmeta"><span>样本 {daily["dates"][0]} → {daily["dates"][-1]} · '
        f'{len(daily["dates"])} 交易日 · {meta}</span></div>'
        f'<script class="cdata" type="application/json">{js}</script>'
    )


def _panel_a(pk: dict, rv: dict) -> str:
    ok = pk.get("ok", False)
    vcls = "" if ok else " nogo"
    verdict = "跌 15% 挂单" if ok else "不做"
    why = "" if ok else f'<div class="vwhy">{pk.get("why", "")}</div>'
    if ok:
        s1 = (f'<div><span>触发价</span><b>{pk["trigger"]:.2f}</b>'
              f'<small>委托价 {pk["order"]:.2f} · 单张 {_money(pk["shares"])} 股 / {_money(pk["amount"])} 元</small></div>')
        s2 = (f'<div><span>有效期</span><b>{pk["valid"]["D"]} 交易日<em>至 {pk["valid"]["to_date"]}</em></b>'
              f'<small>每 {pk.get("gap", 5)} 交易日加挂一张 · 同时最多 {pk["slots"]} 张</small></div>')
        s3 = (f'<div><span>单票预算</span><b>30%<em>可用资金</em></b>'
              f'<small>{pk["slots"]} 张 × {pk["per_order"] / 10000:g} 万（示例 50 万 → 15 万）</small></div>')
        rows = (
            _prow("触发价（收盘 −15%）", f'{pk["trigger"]:.2f}')
            + _prow("委托价", f'{pk["order"]:.2f}')
            + _prow("单张股数", f'{_money(pk["shares"])} 股')
            + _prow("单张金额", f'{_money(pk["amount"])} 元')
            + _prow("有效期", f'{pk["valid"]["D"]} 交易日 <em>至 {pk["valid"]["to_date"]}</em>')
            + _prow("下期重设日", pk["next_reset"])
        )
        setup = (
            '<div class="steps">'
            f'<div class="step"><span class="n">01</span><b>定价买入 ×1</b><p>交易 → 智能交易 → 定价买入；监控价 {pk["trigger"]:.2f}；委托价选「自定义」{pk["order"]:.2f}；数量 {_money(pk["shares"])} 股；截止日期 {pk["valid"]["to_date"]}。</p></div>'
            f'<div class="step"><span class="n">02</span><b>每 5 交易日加挂</b><p>下期 {pk["next_reset"]}：按当日收盘 ×0.85 重算触发价，再挂一张新单；旧单不撤，20 日后自动作废。</p></div>'
            '<div class="step"><span class="n">03</span><b>成交后第 5 交易日卖</b><p>成交后 T+1 起可卖：第 5 个交易日收盘前挂「定价卖出」该档股数。</p></div>'
            "</div>"
        )
        mon = "".join(
            f"<li><b>{k}</b>{v}</li>" for k, v in (
                ("触发", f"价格跌到 {pk['trigger']:.2f} → 触发委托；当日未成交的委托收盘后作废。"),
                ("成交", "「交易 → 当日委托」看成交；成交后第 5 个交易日收盘卖。"),
                ("到期", f"{pk['valid']['to_date']} 未成交自动作废；每 5 个交易日按新收盘价重算再挂。"),
                ("变动", "期间除权除息，该单自动失效；交易密码变更需重新验证。"),
            )
        )
    else:
        s1 = '<div><span>触发价</span><b>—</b><small>不建单</small></div>'
        s2 = '<div><span>有效期</span><b>—</b><small>—</small></div>'
        s3 = '<div><span>单票预算</span><b>—</b><small>—</small></div>'
        rows = _prow("当前状态", "不做（条件不满足）")
        setup = '<div class="steps"><div class="step"><span class="n">—</span><b>不建单</b><p>当前建议「不做」。</p></div></div>'
        mon = "<li><b>不做</b>无需监控；下一交易日重新评估。</li>"

    fee_html, fee_note = _fee_block(pk.get("amount", 0.0) or 0.0) if ok else ("", "不做，无费用测算。")
    sec05 = _review_block("A", pk, rv)
    return (
        f'<section class="mpanel" data-mode="a">'
        f'<section class="verdict{vcls}"><div class="vlabel">操作建议</div><h2>{verdict}</h2>{why}</section>'
        f'<div class="stripe">{s1}{s2}{s3}</div>'
        f'<div class="duo">'
        f'<section class="sec"><div class="shead"><span class="num">01</span><h3>关键参数</h3>'
        '<span class="hint">每 5 交易日重设的一张定价买入</span></div>' + rows + "</section>"
        f'<section class="sec"><div class="shead"><span class="num">02</span><h3>设置</h3>'
        '<span class="hint">一创智富通 App · 交易 → 智能交易 → 定价买入</span></div>' + setup + "</section>"
        '</div>'
        f'<section class="sec"><div class="shead"><span class="num">03</span><h3>监控</h3>'
        f'<span class="hint">照此盯就行</span></div><ul class="mon">{mon}</ul></section>'
        f'<section class="sec"><div class="shead"><span class="num">04</span><h3>费率影响</h3>'
        '<span class="hint">全佣 · 单张往返费用</span></div>' + fee_html +
        f'<div class="feenote">{fee_note}</div></section>'
        f'<section class="sec"><div class="shead"><span class="num">05</span><h3>本票体检</h3>'
        '<span class="hint">该票 2023 年起按本模式滚动回放 · 样本小</span></div>' + sec05 + "</section>"
        "</section>"
    )


def _panel_b(pk: dict, rv: dict) -> str:
    ok = pk.get("ok", False)
    vcls = "" if ok else " nogo"
    verdict = "网格交易" if ok else "不做"
    why = "" if ok else f'<div class="vwhy">{pk.get("why", "")}</div>'
    if ok:
        s1 = (f'<div><span>基准价</span><b>{pk["close"]:.2f}</b>'
              f'<small>价格区间 {pk["lo"]:.2f} – {pk["hi"]:.2f}（60 日低 / 高）</small></div>')
        s2 = (f'<div><span>步长</span><b>{pk["step"]:.2f}<em>元 · {pk["step_pct"]:.2f}%</em></b>'
              '<small>0.5 × ATR20，上下各 1 格</small></div>')
        s3 = (f'<div><span>有效期</span><b>{pk["valid"]["D"]} 交易日<em>至 {pk["valid"]["to_date"]}</em></b>'
              '<small>每 20 交易日复核重设</small></div>')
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
            f'<div class="step"><span class="n">01</span><b>网格交易</b><p>交易 → 智能交易 → 网格交易；选标的；初始基准价 {pk["close"]:.2f}。</p></div>'
            f'<div class="step"><span class="n">02</span><b>填参数</b><p>每下跌 {pk["step_pct"]:.2f}% 买 / 每上涨 {pk["step_pct"]:.2f}% 卖；价格区间 {pk["lo"]:.2f}–{pk["hi"]:.2f}；每笔 {_money(pk["shares"])} 股；最大持仓 {pk["max_lots"]} 笔；有效期至 {pk["valid"]["to_date"]}。</p></div>'
            '<div class="step"><span class="n">03</span><b>到期复核</b><p>20 个交易日到期，或价格越出区间自动结束 → 按当时行情重算下一期参数。</p></div>'
            "</div>"
        )
        mon = "".join(
            f"<li><b>{k}</b>{v}</li>" for k, v in (
                ("基准价", "每次触发买/卖后，基准价自动更新为当时最新价。"),
                ("成交", "触发≠成交；「交易 → 当日委托」查看，当日未成交收盘作废。"),
                ("越界", f"价格跌出 {pk['lo']:.2f} 或涨过 {pk['hi']:.2f} → 网格自动结束。"),
                ("变动", "期间除权除息，网格自动失效；交易密码变更需重新验证。"),
            )
        )
    else:
        s1 = '<div><span>基准价</span><b>—</b><small>不建单</small></div>'
        s2 = '<div><span>步长</span><b>—</b><small>—</small></div>'
        s3 = '<div><span>有效期</span><b>—</b><small>—</small></div>'
        rows = _prow("当前状态", "不做（条件不满足）")
        setup = '<div class="steps"><div class="step"><span class="n">—</span><b>不建单</b><p>当前建议「不做」。</p></div></div>'
        mon = "<li><b>不做</b>无需监控；下一交易日重新评估。</li>"

    fee_html, fee_note = _fee_block(pk.get("amount", 0.0) or 0.0) if ok else ("", "不做，无费用测算。")
    sec05 = _review_block("B", pk, rv)
    return (
        f'<section class="mpanel" data-mode="b" hidden>'
        f'<section class="verdict{vcls}"><div class="vlabel">操作建议</div><h2>{verdict}</h2>{why}</section>'
        f'<div class="stripe">{s1}{s2}{s3}</div>'
        f'<div class="duo">'
        f'<section class="sec"><div class="shead"><span class="num">01</span><h3>关键参数</h3>'
        '<span class="hint">一张网格交易参数单</span></div>' + rows + "</section>"
        f'<section class="sec"><div class="shead"><span class="num">02</span><h3>设置</h3>'
        '<span class="hint">一创智富通 App · 交易 → 智能交易 → 网格交易</span></div>' + setup + "</section>"
        '</div>'
        f'<section class="sec"><div class="shead"><span class="num">03</span><h3>监控</h3>'
        f'<span class="hint">照此盯就行</span></div><ul class="mon">{mon}</ul></section>'
        f'<section class="sec"><div class="shead"><span class="num">04</span><h3>费率影响</h3>'
        '<span class="hint">全佣 · 每笔往返费用</span></div>' + fee_html +
        f'<div class="feenote">{fee_note}</div></section>'
        f'<section class="sec"><div class="shead"><span class="num">05</span><h3>本票体检</h3>'
        '<span class="hint">该票 2023 年起按本模式滚动回放 · 样本小</span></div>' + sec05 + "</section>"
        "</section>"
    )


def render_html(pa: dict, ra: dict, pb: dict, rb: dict, meta: dict | None = None) -> str:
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
        "{{TITLE}}": f"{name} {code} · 智能交易推荐单 · {date}",
        "{{NO}}": f"NO. {date.replace('-', '')}-{code}",
        "{{TINY}}": f"策略日期 {date} · {name} / {code} · {pa.get('board', '')} · 规则 v1 · 双模式",
        "{{NAME}}": name,
        "{{PX}}": f"{pa['close']:.2f}",
        "{{CHG_CLASS}}": chg_class,
        "{{CHG_TEXT}}": chg_text,
        "{{ASOF}}": f"{date} 收盘",
        "{{PANEL_A}}": _panel_a(pa, ra),
        "{{PANEL_B}}": _panel_b(pb, rb),
        "{{FOOT_DISC}}": (
            f"数据日期 {date} · 来源 腾讯行情（不复权）· 规则 v1（条件单 / 网格交易 两模式）· "
            "参数不是收益承诺，触发≠成交 · 不构成投资建议"
        ),
    }
    html = template
    for k, v in tokens.items():
        html = html.replace(k, v)
    return html
