"""把参数包 + 本票体检结果填进 v5 模板，生成单文件 HTML。纯字符串处理，确定性。"""
from __future__ import annotations

import math
from pathlib import Path

TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "assets" / "report-template.html"


def _money(x: float) -> str:
    return f"{int(round(x)):,}"


def _signed_money(x: float) -> str:
    sign = "−" if x < 0 else "+"
    return f"{sign}{_money(abs(x))}"


def _pct(x: float, decimals: int = 2) -> str:
    v = x * 100.0
    if abs(v) < 0.005:
        return "0.00%"
    sign = "−" if v < 0 else "+"
    return f"{sign}{abs(v):.{decimals}f}%"


def _dd(x: float) -> str:
    if x >= -0.0005:
        return "0.0%"
    return f"−{abs(x) * 100:.1f}%"


def _num(x: float) -> str:
    s = f"{x:.2f}".rstrip("0").rstrip(".")
    return s if s else "0"


def _nice_step(span: float) -> float:
    for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500):
        if span / s <= 5:
            return float(s)
    return 1000.0


def build_chart_svg(dates: list[str], curves: list[dict]) -> str:
    width, height = 700, 252
    xl, xr, yt, yb = 46.0, 692.0, 20.0, 200.0
    vals = [v for c in curves for v in c["values"] if v is not None]
    if not vals or not dates:
        return ""
    lo, hi = min(vals), max(vals)
    pad = (hi - lo) * 0.08 or max(1.0, hi * 0.02)
    lo, hi = lo - pad, hi + pad
    step = _nice_step(hi - lo)
    y0 = math.floor(lo / step) * step
    y1 = math.ceil(hi / step) * step
    n = len(dates)

    def x_at(i: int) -> float:
        return xl if n <= 1 else xl + (xr - xl) * i / (n - 1)

    def y_at(v: float) -> float:
        if y1 <= y0:
            return (yt + yb) / 2
        return yt + (y1 - v) / (y1 - y0) * (yb - yt)

    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="本票体检净值曲线">',
        "<title>本票体检：策略净值与该票持有对比</title>",
        "<desc>该票 2023 年以来按规则 r0 的信号逐期回放，与买入持有对比，起点归一为 100。</desc>",
    ]
    ticks = []
    v = y0
    while v <= y1 + 1e-9:
        ticks.append(v)
        v += step
    for tv in ticks:
        yy = y_at(tv)
        parts.append(
            f'<line x1="{xl:.0f}" y1="{yy:.1f}" x2="{xr:.0f}" y2="{yy:.1f}" stroke="var(--line-soft)" stroke-width="1"/>'
            f'<text x="{xl - 8:.0f}" y="{yy + 4:.1f}" text-anchor="end" font-size="11" fill="var(--muted)">{_num(round(tv, 2))}</text>'
        )
    for c in curves:
        if not c["values"]:
            continue
        pts = " ".join(f"{x_at(i):.1f},{y_at(v):.1f}" for i, v in enumerate(c["values"]))
        dash = ' stroke-dasharray="5 3"' if c.get("dash") else ""
        parts.append(
            f'<polyline points="{pts}" fill="none" stroke="{c["stroke"]}" stroke-width="{c.get("width", 1.6)}"{dash}/>'
        )
    label_idx = sorted({0, (n - 1) // 4, (n - 1) // 2, 3 * (n - 1) // 4, n - 1}) if n > 1 else [0]
    for i in label_idx:
        label = dates[i][:7].replace("-", ".")
        anchor = "middle"
        if i == 0:
            anchor = "start"
        if i == n - 1:
            anchor = "end"
        parts.append(
            f'<text x="{x_at(i):.1f}" y="{height - 16}" text-anchor="{anchor}" font-size="11" fill="var(--muted)">{label}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def render_html(pack: dict, review: dict, meta: dict) -> str:
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    date = pack["date"]
    code = pack["code"]
    name = pack["name"]

    chg = pack.get("chg_pct", 0.0)
    if abs(chg) < 0.005:
        chg_class, chg_text = "flat", "0.00%"
    elif chg > 0:
        chg_class, chg_text = "up", _pct(chg / 100.0, 2)
    else:
        chg_class, chg_text = "dn", _pct(chg / 100.0, 2)

    ok = pack.get("ok", False)
    verdict = "回踩分批" if ok else "不做"
    why_block = "" if ok else f'<div class="vwhy">{pack.get("why", "")}</div>'

    has_levels = "b" in pack
    if has_levels:
        invalid_line = f"{pack['invalid']:.2f}"
        param_rows = []
        for k in range(3):
            param_rows.append(
                '<div class="pr">'
                f'<span class="btag">B{k + 1}</span>'
                f'<span class="buy"><b>{pack["b"][k]:.2f}</b><i>→ {pack["order"][k]:.2f}</i></span>'
                f'<span class="qty">{_money(pack["shares"][k])}<i>股</i></span>'
                f'<span class="amt">{_money(pack["amounts"][k])}<i>元</i></span>'
                f'<span class="sell"><em>→</em><b>{pack["s"][k]:.2f}</b></span></div>'
            )
        total_line = (
            f'<span>合计 <b>{_money(pack["total_shares"])} 股</b></span>'
            f'<span>买入 <b>{_money(pack["total_amount"])} 元</b></span>'
            f'<span>均价 <b>{pack["avg_price"]:.3f}</b></span>'
            f'<span>预算 <b>30% 可用资金</b>（示例 50 万 → 15 万 · 三档各 10%）</span>'
        )
        fee_rows = []
        for row in pack["fees"]:
            base = row["name"] == "万2"
            name_html = f'{row["name"]}<em>基准</em>' if base else row["name"]
            fee_rows.append(
                f'<div class="frow{" base" if base else ""}">'
                f'<span class="frate">{name_html}</span>'
                f'<span class="fnet">{_money(row["net"])}<small>元</small></span>'
                f'<span class="fbarbox"><i style="width:{row["width_pct"]}%"></i></span>'
                f'<span class="fcost"><b>{_money(row["cost"])}</b> 元</span></div>'
            )
        if pack["total_shares"] == 0:
            fee_rows = []
            fee_note = "档位股数为 0（单档 5 万不足 1 手），未计算费率。"
        else:
            fee5 = pack["fees"][-1]["net"]
            tail = "万 5 仍为正" if fee5 > 0 else "万 5 已转负"
            fee_note = (
                f"毛利 {_money(pack['gross'])} 元 · 最低佣金 5 元 · 印花 0.05% · 过户含在全佣 · "
                f"每档分笔计费。{tail}；单笔越小，5 元地板占比越高。"
            )
    else:
        invalid_line = "—"
        param_rows = ['<div class="pr"><span class="btag">—</span><span class="buy"><b>—</b></span><span class="qty">—</span><span class="amt">—</span><span class="sell"><b>—</b></span></div>']
        total_line = "<span>数据不足，未生成档位</span>"
        fee_rows = []
        fee_note = "数据不足，未计算费用。"

    valid = pack.get("valid")
    if valid:
        valid_days = f"{valid['D']} 个交易日"
        valid_to = valid["to_date"]
        if valid["mode"] == "median":
            note = f"近 120 日中位 {_num(valid['m'])} 日 × 1.5 → {valid['raw_ceil']}"
            if valid["clipped"]:
                note += f"，{'封顶' if valid['raw_ceil'] > valid['D'] else '保底'} {valid['D']}"
            else:
                note += "（5–20 日内）"
        else:
            note = (
                f"样本仅 {valid['n_hit']} 个；日波动 {valid['sigma'] * 100:.2f}% → "
                f"随机游走估算 {valid['raw_ceil']} → {valid['D']}"
            )
        if not valid["to_date_exact"]:
            note += "；该年份休市表未收录，按工作日顺延"
        valid_note = note
    else:
        valid_days, valid_to, valid_note = "—", "—", "数据不足，无法计算有效期"

    if has_levels and pack["total_shares"] > 0:
        bs_ = " / ".join(f"{x:.2f}" for x in pack["b"])
        os_ = " / ".join(f"{x:.2f}" for x in pack["order"])
        qs_ = " / ".join(_money(x) for x in pack["shares"])
        ss_ = " / ".join(f"{x:.2f}" for x in pack["s"])
        set_steps = (
            '<div class="steps">'
            f'<div class="step"><span class="n">01</span><b>定价买入 ×3</b><p>交易 → 智能交易 → 定价买入。监控价 {bs_}；委托价选「自定义」，填 {os_}；数量 {qs_} 股；截止日期 {valid_to}。三档各建一张。</p></div>'
            f'<div class="step"><span class="n">02</span><b>定价卖出 ×3</b><p>某档买入成交后 T+1 起：交易 → 智能交易 → 定价卖出。监控价＝委托价＝对应卖出（{ss_}），数量＝该档成交股数，截止日期同上。</p></div>'
            f'<div class="step"><span class="n">03</span><b>到期复核</b><p>{valid_to} 到期：未成交档作废；已持仓按当日收盘（或次日开盘）了结，再定续挂 / 改档 / 撤单。</p></div>'
            "</div>"
        )
        mon_items = "".join(
            f"<li><b>{k}</b>{v}</li>"
            for k, v in (
                ("破线", f"收盘跌破 {invalid_line} → 次日开盘前在「我的智能交易 → 监控中」终止未成交买单，持仓次日开盘卖出。"),
                ("成交", "触发后在「交易 → 当日委托」看是否成交；当日未成交的委托收盘后作废。"),
                ("记录", "「交易 → 智能交易 → 我的智能交易」：监控中 / 触发记录 / 已结束。"),
                ("变动", "期间除权除息，策略单自动失效；交易密码变更需在智能交易主页重新验证。"),
            )
        )
    else:
        set_steps = (
            '<div class="steps"><div class="step"><span class="n">—</span><b>不建单</b>'
            "<p>当前建议「不做」，不设策略单；参数口径见 01，下一交易日可再评估。</p></div></div>"
        )
        mon_items = "<li><b>不做</b>无需监控；等下一交易日重新评估。</li>"

    review_hint = "该票 2023 年以来信号回放 · 日线近似 · 万2 佣金 · 样本小"
    legend = '<span><i style="background:var(--c1)"></i>策略 · 本票信号（每期 15 万滚动）</span>'
    if review.get("bench"):
        legend += '<span><i style="background:var(--c2)"></i>该票持有（含分红）</span>'

    dates = review.get("points_date") or []
    curves = []
    if review["n_periods"] > 0 and dates and review.get("equity"):
        curves.append({"values": [v * 100.0 for v in review["equity"]], "stroke": "var(--c1)", "width": 2})
        if review.get("bench"):
            curves.append({"values": [v * 100.0 for v in review["bench"]], "stroke": "var(--c2)", "width": 1.6})
    chart_svg = build_chart_svg(dates, curves) if curves else "<div style=\"font-size:12px;color:var(--muted);padding:18px 0\">样本期内未出现合格信号。</div>"
    if not curves:
        legend = ""

    if review["n_periods"] > 0:
        win_txt = f"{review['win_rate'] * 100:.0f}%" if review.get("win_rate") is not None else "—"
        bmeta = (
            f'<span>期数 <b>{review["n_periods"]}</b> 期</span>'
            f'<span>成交 <b>{review["n_traded"]}</b> 期</span>'
            f'<span>胜率 <b>{win_txt}</b></span>'
            f'<span>平均每期 <b>{_pct(review["avg_ret"])}</b></span>'
            f'<span>累计 <b>{_pct(review["total_ret"])}</b></span>'
            f'<span>最大回撤 <b>{_dd(review["max_dd"])}</b></span>'
            f'<span>样本 <b>{(review.get("start_date") or "")[:7].replace("-", ".")}–{(review.get("end_date") or "")[:7].replace("-", ".")}</b></span>'
        )
    else:
        bmeta = '<span>样本期内无合格信号</span>'

    if has_levels and pack["total_shares"] > 0:
        disc = (
            f"数据日期 {date} · 来源 腾讯行情（不复权）· 规则 r0 · "
            f"毛利 {_money(pack['gross'])} 元为全部成交并到达对应卖出的理论值 · "
            "参数不是收益承诺，触发≠成交 · 不构成投资建议"
        )
    else:
        disc = (
            f"数据日期 {date} · 来源 腾讯行情（不复权）· 规则 r0 · "
            "参数不是收益承诺，触发≠成交 · 不构成投资建议"
        )

    if fee_rows:
        fee_table = (
            '<div class="feehz"><div class="frow head"><span>全佣费率</span><span>净收益（示例 15 万）</span>'
            '<span>往返费用（柱长＝费用）</span><span>费用</span></div>\n        '
            + "\n        ".join(fee_rows)
            + "\n      </div>"
        )
    else:
        fee_table = ""

    tokens = {
        "{{TITLE}}": f"{name} {code} · 智能交易推荐单 · {date}",
        "{{NO}}": f"NO. {date.replace('-', '')}-{code}",
        "{{TINY}}": f"策略日期 {date} · {name} / {code} · {pack.get('board', '')} · 规则 r0",
        "{{NAME}}": name,
        "{{PX}}": f"{pack['close']:.2f}",
        "{{CHG_CLASS}}": chg_class,
        "{{CHG_TEXT}}": chg_text,
        "{{ASOF}}": f"{date} 收盘",
        "{{VERDICT_CLASS}}": "" if ok else " nogo",
        "{{VERDICT}}": verdict,
        "{{WHY_BLOCK}}": why_block,
        "{{INVALID_LINE}}": invalid_line,
        "{{VALID_DAYS}}": valid_days,
        "{{VALID_TO}}": valid_to,
        "{{VALID_NOTE}}": valid_note,
        "{{BUDGET_PCT}}": "30",
        "{{BUDGET_NOTE}}": "三档各 10% · 示例 50 万 = 15 万（每档 5 万）",
        "{{SET_STEPS}}": set_steps,
        "{{MON_ITEMS}}": mon_items,
        "{{PARAM_ROWS}}": "\n      ".join(param_rows),
        "{{TOTAL_LINE}}": total_line,
        "{{FEE_TABLE}}": fee_table,
        "{{FEE_NOTE}}": fee_note,
        "{{REVIEW_HINT}}": review_hint,
        "{{LEGEND}}": legend,
        "{{CHART_SVG}}": chart_svg,
        "{{BMETA}}": bmeta,
        "{{FOOT_DISC}}": disc,
    }
    html = template
    for k, v in tokens.items():
        html = html.replace(k, v)
    return html
