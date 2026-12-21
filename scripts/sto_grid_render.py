"""线路 1 网格交易 HTML 渲染：投顾版参数包（暖纸底/标注/动效）+ 客户参数卡（总资金百分比口径）。"""
from __future__ import annotations

import html as _html
import json
import math
from pathlib import Path

import sto_rule as R

TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "assets" / "grid-template.html"
CLIENT_TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "assets" / "grid-client-template.html"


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
    if label in ("长期横盘", "长期趋势"):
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
    pos_pct = float(pk.get("pos_pct") or 10.0)
    max_pos_pct = float(pk.get("max_pos_pct") or 30.0)
    init_pct = float(pk.get("init_pct") or 20.0)
    init_slots = int(pk.get("init_slots") or 2)
    max_lots = int(pk.get("max_lots") or 3)
    date = pk.get("date", "")
    gates = pk.get("gates") or []
    kicker = f'网格交易参数包 · {date}'
    sub = f'{len(gates)} 条硬门槛全部通过 ｜ 数据截至 {date} 收盘'
    band = (
        '<div class="param-band rv stag">'
        f'<div class="pb hi"><div class="k">初始基准价</div><div class="v">{base:.2f}</div><div class="x">T 日收盘</div></div>'
        f'<div class="pb"><div class="k">价格区间</div><div class="v">{lo:.2f}–{hi:.2f}</div><div class="x">近 60 日高低</div></div>'
        f'<div class="pb red"><div class="k">每涨 / 每跌</div><div class="v">{step_pct:.2f}<small>%</small></div><div class="x">{step:.2f} 元</div></div>'
        f'<div class="pb green"><div class="k">每笔委托</div><div class="v">{pos_pct:g}<small>%</small></div><div class="x">总资金 · 1 格</div></div>'
        f'<div class="pb"><div class="k">初始底仓 / 最大持仓</div><div class="v">{init_pct:g}% / {max_pos_pct:g}%</div>'
        f'<div class="x"><b>先买 {init_slots} 格</b> · {max_lots} 格封顶</div></div>'
        f'<div class="pb review"><div class="k">复盘日</div><div class="v">{_esc(pk["review_date"])}</div>'
        f'<div class="x">人工复核 · 单票上限 {max_pos_pct:g}%</div></div>'
        '</div>'
    )
    callout = (
        '<div class="callout rv"><span class="pdot"></span><div><b>关键提醒</b>　'
        f'<mark>先买 {init_slots} 格底仓</mark>再挂网格；<mark>失败即结束开关必须打开</mark>；'
        '失效后 App 不代卖，需<mark>次日开盘人工清仓</mark>。</div></div>'
    )
    return (
        '<div class="hero">'
        f'<div><div class="kicker">{_esc(kicker)}</div>'
        f'<h1>{_esc(pk.get("name", ""))}<small>{_esc(pk.get("code", ""))}</small></h1>'
        f'<div class="sub">{_esc(sub)}</div></div>'
        f'<div class="badge"><i></i>先买 {init_slots} 格底仓 → 再挂网格</div>'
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
            f'<div class="refnote">参考（不参与门槛）　区间 {float(vals.get("w_atr") or 0):.1f}×ATR · '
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
    pos_pct = float(pk.get("pos_pct") or 10.0)
    max_pos_pct = float(pk.get("max_pos_pct") or 30.0)
    init_pct = float(pk.get("init_pct") or 20.0)
    init_slots = int(pk.get("init_slots") or 2)
    max_lots = int(pk.get("max_lots") or 3)
    lot_shares = int(pk.get("lot_shares") or 100)
    min_cap = float(pk.get("min_capital") or 0.0)
    net_step = float(pk.get("net_step_pct") or 0.0)
    min_cap_txt = f'买满 1 手所需总资金约 {min_cap / 10000:.1f} 万' if min_cap > 0 else '按账户总资金折算股数'
    steps = (
        '<div class="steps stag-in">'
        '<div class="step"><span class="n">1</span><h3>先买底仓 <em>必做</em></h3>'
        f'<p><b>先买 {init_slots} 格底仓（总资金 {init_pct:g}%）</b>；每格 {pos_pct:g}%，股数 = 总资金 × {pos_pct:g}% ÷ 基准价，向下取整到 1 手（{lot_shares} 股）；{min_cap_txt}。</p></div>'
        '<div class="step"><span class="n">2</span><h3>设置网格</h3>'
        f'<p><b>交易 → 智能交易 → 网格交易</b><br>区间 {lo:.2f}–{hi:.2f} ｜ 基准 {base:.2f} ｜ 步长 {step_pct:.2f}%（扣费后净空间 {net_step:.2f}%）<br>'
        f'每笔 {pos_pct:g}% 仓位 · 最大 {max_lots} 格（{max_pos_pct:g}%）/ 最小 0 · 限价 · 失败即结束开启</p></div>'
        '<div class="step"><span class="n">3</span><h3>复盘 <em>人工</em></h3>'
        f'<p><b>{_esc(pk["review_date"])}</b>；不设截止日期，App 不自动到期。</p></div>'
        '</div>'
    )
    stop = (
        '<div class="stopline"><span class="lab">会提前结束</span><span>'
        f'跌破 <b>{lo:.2f}</b> / 涨破 <b>{hi:.2f}</b>　·　持仓满 <b>{max_lots} 格（{max_pos_pct:g}% 仓位）</b>或不足 1 格　·　'
        '除权除息 / 委托失败　·　失效后次日开盘人工清仓</span></div>'
    )
    return (
        '<div class="panel rv"><div class="sechead"><span class="num">02</span><h2>照着这 3 步设</h2></div>'
        + steps + stop + '</div>'
    )


def _fee_block(pk: dict, view: dict, max_fee: float) -> str:
    tiers = (("万 1", True), ("万 2", False), ("万 3", False), ("万 5", False))
    fees = view.get("fees") or [0.0, 0.0, 0.0, 0.0]
    pos_pct = float(pk.get("pos_pct") or 10.0)
    rows = []
    for i, (nm, hl) in enumerate(tiers):
        c = float(fees[i] or 0.0)
        w = (c / max_fee * 100.0) if max_fee else 0.0
        lab = f'{nm}<em>基准</em>' if hl else nm
        rows.append(
            f'<div class="fee{" hl" if hl else ""}">'
            f'<span class="lab">{lab}</span>'
            f'<span class="track"><span class="bar" style="--w:{w:.1f}%;--fd:{i * 0.08:.2f}s"></span></span>'
            f'<span class="amt"><span class="num">{c:.2f}</span><em>%</em></span></div>'
        )
    return (
        '<div class="fee-block">'
        f'<div class="fee-head"><span>累计手续费占单格仓位</span><span id="feesub">{_esc(view["fee_sub"])}</span></div>'
        f'<div class="fee-grid stag-in">{"".join(rows)}</div>'
        f'<div class="fee-note">单格仓位 = 总资金 {pos_pct:g}% · 含双边佣金、印花税 0.05%、最低 5 元 ｜ 万 5 比 万 1 多花 '
        f'<b id="feediff" style="color:var(--red)">{float(view["fees_diff"]):.2f}</b>% 单格本金</div>'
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
    n = len(dates)
    W, X0, X1, YT, YB = 820, 54, 770, 26, 282
    y0, y1, ystep = _nice_bounds(net, ticks=5)
    p0, p1, pstep = _nice_bounds(price, ticks=5)

    def yN(v: float) -> float:
        return YB - (v - y0) / (y1 - y0) * (YB - YT)

    def yP(v: float) -> float:
        return YB - (v - p0) / (p1 - p0) * (YB - YT)

    def xOf(i: int) -> float:
        return X0 + (X1 - X0) * i / max(n - 1, 1)

    s = []
    s.append(f'<svg viewBox="0 0 {W} 326" role="img" aria-label="策略净值与股价对照">')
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
    s.append('</g>')
    # 十字线（默认隐藏）
    s.append(
        f'<line class="xh-line" x1="{X0}" y1="{YT}" x2="{X0}" y2="{YB}" stroke="#c9bda0" stroke-width="1" '
        'stroke-dasharray="3 3" style="display:none" pointer-events="none"/>'
    )
    s.append('<circle class="xh-n" r="4" fill="#c0392b" stroke="#fffefb" stroke-width="1.5" style="display:none" pointer-events="none"/>')
    s.append('<circle class="xh-p" r="3.5" fill="#6f7681" stroke="#fffefb" stroke-width="1.5" style="display:none" pointer-events="none"/>')
    s.append(f'<rect x="{X0}" y="{YT}" width="{X1-X0}" height="{YB-YT}" fill="transparent" style="cursor:crosshair"/>')
    s.append('</svg>')
    data = {
        "dates": dates,
        "net": [round(v, 2) for v in net],
        "price": [round(v, 2) for v in price],
        "y0": y0, "y1": y1, "p0": p0, "p1": p1,
    }
    return ''.join(s), data


def _period_views(pk: dict, rv: dict) -> dict:
    daily = rv["daily"]
    dates = daily["dates"]
    years: list[str] = []
    for d in dates:
        y = str(d)[:4]
        if y not in years:
            years.append(y)
    keys = [("all", "全部")] + [(y, y) for y in years]
    # 手续费统一换算成「占单格仓位（总资金 10%）的百分比」，不绑定固定本金
    unit_cap = float(pk.get("per_amount") or 50000.0)
    rates = (0.0001, 0.0002, 0.0003, 0.0005)
    out: dict = {}
    for key, label in keys:
        if key == "all":
            idx = list(range(len(dates)))
        else:
            idx = [i for i, d in enumerate(dates) if str(d)[:4] == key]
        if not idx:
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
        trades_in = [t for t in (daily.get("trades") or [])
                     if key == "all" or str(t.get("d", ""))[:4] == key]
        orders_in = [o for o in (daily.get("orders") or [])
                     if key == "all" or str(o.get("d", ""))[:4] == key]
        pairs = len(trades_in)
        wins = sum(1 for t in trades_in if float(t.get("ret") or 0.0) > 0)
        wr = (wins / pairs) if pairs else None
        fees = []
        for rate in rates:
            total = 0.0
            for o in orders_in:
                amt = float(o.get("amt") or unit_cap)
                comm = max(amt * rate, R.MIN_COMMISSION)
                stamp = amt * R.STAMP_TAX if o.get("side") == "S" else 0.0
                total += comm + stamp
            fees.append(round(total / unit_cap * 100.0, 2))
        fee_sub = f'{label} · {sub["dates"][0]} → {sub["dates"][-1]} · {pairs} 对 / {len(orders_in)} 笔'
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
        return '<div class="panel rv"><div class="sechead"><span class="num">03</span><h2>回测与费用</h2></div><div class="fee-note">样本期内暂无可用日线序列</div></div>', None
    views = _period_views(pk, rv)
    if not views:
        return '<div class="panel rv"><div class="sechead"><span class="num">03</span><h2>回测与费用</h2></div><div class="fee-note">样本期内暂无可用日线序列</div></div>', None
    default_key = "all" if "all" in views else next(iter(views))
    max_fee = max((float(info["view"]["fees"][-1]) for info in views.values()), default=1.0) or 1.0
    tabs = ''.join(
        f'<button type="button" data-k="{_esc(k)}" class="{"on" if k == default_key else ""}" '
        f'aria-pressed="{"true" if k == default_key else "false"}">{_esc(info["label"])}</button>'
        for k, info in views.items()
    )
    view_html = ''.join(
        f'<div class="chart-view" data-k="{_esc(k)}"{" hidden" if k != default_key else ""}>{info["svg"]}</div>'
        for k, info in views.items()
    )
    default_v = views[default_key]["view"]
    cdata = {
        "default": default_key,
        "maxFee": round(max_fee, 2),
        "views": {k: info["view"] for k, info in views.items()},
    }
    html = (
        '<div class="panel rv anim-only">'
        f'<div class="sechead"><span class="num">03</span><h2>回测与费用</h2>'
        f'<div class="ptabs" role="group" aria-label="选择回测与费用周期">{tabs}</div></div>'
        f'{_fee_block(pk, default_v, max_fee)}'
        '<div class="chart-legend">'
        '<span><i style="background:linear-gradient(90deg,#c0392b 50%,#1e7d54 50%)"></i>总资金净值</span>'
        f'<span><i style="background:#9aa1ab"></i>{_esc(pk.get("name", ""))}收盘价</span>'
        '<span style="font-size:12px;color:var(--ink3)">净值 100 以上红 · 以下绿</span>'
        '</div>'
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
            sub = "初筛硬门槛通过 · 策略层单格净空间不足，不生成网格参数"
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


# =============== 客户参数卡（总资金百分比口径） ===============

def _client_body(pk: dict) -> str:
    if not pk.get("ok"):
        why = str(pk.get("why") or "未满足筛选条件")
        return (
            '<div class="nogo">本期不做网格<small>'
            f'{_esc(why)}；不生成网格参数。</small></div>'
            '<div class="warn"><b>说明：</b>只有 4 条初筛硬门槛与策略层单格空间都通过的股票，才会生成本页的网格参数。</div>'
        )
    base = float(pk["base"])
    lo, hi = float(pk["lo"]), float(pk["hi"])
    step_pct = float(pk["step_pct"])
    step = float(pk["step"])
    pos_pct = float(pk.get("pos_pct") or 10.0)
    init_pct = float(pk.get("init_pct") or 20.0)
    max_pos_pct = float(pk.get("max_pos_pct") or 30.0)
    init_slots = int(pk.get("init_slots") or 2)
    max_lots = int(pk.get("max_lots") or 3)
    lot_shares = int(pk.get("lot_shares") or 100)
    min_cap = float(pk.get("min_capital") or 0.0)
    min_cap_txt = (
        f'买满 1 手（{lot_shares} 股）所需总资金约 {min_cap / 10000:.1f} 万'
        if min_cap > 0 else '按账户总资金折算股数'
    )
    nums = (
        '<div class="nums">'
        f'<div class="num hero"><div class="k"><b>初始基准价</b></div>'
        f'<div class="v">{base:.2f}</div><div class="s">T 日收盘价</div></div>'
        f'<div class="num"><div class="k"><b>价格区间</b></div>'
        f'<div class="v" style="font-size:28px">{lo:.2f} – {hi:.2f}</div>'
        '<div class="s">近 60 日高低点</div></div>'
        f'<div class="num"><div class="k"><b>每上涨卖出 / 每下跌买入</b></div>'
        f'<div class="v">{step_pct:.2f}<small>%</small></div>'
        f'<div class="s">0.5×ATR20 = {step:.2f} 元</div></div>'
        f'<div class="num"><div class="k"><b>每笔仓位</b></div>'
        f'<div class="v">{pos_pct:g}<small>% 总资金</small></div>'
        f'<div class="s">1 格 · 股数 = 总资金 × {pos_pct:g}% ÷ 基准价，取整到 1 手；{min_cap_txt}</div></div>'
        f'<div class="num wide"><div class="k"><b>初始底仓 / 最大持仓</b></div>'
        f'<div class="v">{init_pct:g}% / {max_pos_pct:g}%</div>'
        f'<div class="s">先买 {init_slots} 格底仓（总资金 {init_pct:g}%），最多 {max_lots} 格（{max_pos_pct:g}%）；最小底仓填 0</div></div>'
        f'<div class="num wide"><div class="k"><b>复盘日</b></div>'
        f'<div class="v" style="font-size:28px">{_esc(pk["review_date"])}</div>'
        f'<div class="s">人工复核 · App 不会自动到期</div></div>'
        '</div>'
    )
    steps = (
        '<div class="lead">App 里这样做<em>智富通 · 智能交易</em></div>'
        '<ol class="ol">'
        f'<li><b>先买 {init_slots} 格底仓（总资金 {init_pct:g}%）：</b>每格股数 = 总资金 × {pos_pct:g}% ÷ 基准价，向下取整到 1 手（{lot_shares} 股）；'
        f'先买 {init_slots} 格 = {init_slots} × 每格股数。{min_cap_txt}。</li>'
        f'<li><b>交易 → 智能交易 → 网格交易：</b>基准价、区间、步长照上面填；每笔仓位 {pos_pct:g}%（1 格）、最大 {max_lots} 格（{max_pos_pct:g}%）、最小底仓 0；'
        '委托选<b>限价</b>，买入价“即时卖一价”、卖出价“即时买一价”；触发失败立即结束<b>打开</b>。</li>'
        f'<li><b>复盘日 {pk["review_date"]} 复核：</b>App 不会自动到期。</li>'
        '</ol>'
        '<div class="todo">'
        f'<div><b>盘中越界：</b>跌破 {lo:.2f} 或涨破 {hi:.2f}，网格立即结束。<span>不会自动卖持仓</span></div>'
        f'<div><b>持仓触线：</b>已持 {max_lots} 格（{max_pos_pct:g}%）后再买，或持仓不足 1 格再卖，网格立即结束。</div>'
        '<div><b>其他：</b>除权除息、触发委托失败（开关已打开）也会结束；结束后请自行处理持仓。</div>'
        '</div>'
        '<div class="warn"><b>提醒：</b>网格适合震荡区间，不适合单边趋势。历史回测与费率见投顾版；'
        '触发不等于成交，不承诺收益。</div>'
    )
    return nums + steps


def render_grid_client(pk: dict) -> str:
    tpl = CLIENT_TEMPLATE_PATH.read_text(encoding="utf-8")
    title = f'{pk.get("name", "")} {pk.get("code", "")} · 网格交易客户参数卡'
    v = float(pk.get("chg_pct", 0.0) or 0.0)
    cls = "up" if v > 0 else ("dn" if v < 0 else "flat")
    sign = "+" if v > 0 else ("−" if v < 0 else "")
    txt = f"{sign}{abs(v):.2f}%"
    if pk.get("ok"):
        cardtag = f'网格交易 · 先买 {int(pk.get("init_slots") or 2)} 格底仓'
    else:
        cardtag = "网格交易 · 本期不做"
    return (
        tpl.replace("{{TITLE}}", _esc(title))
        .replace("{{DATE}}", _esc(pk.get("date", "")))
        .replace("{{NAME}}", _esc(pk.get("name", "")))
        .replace("{{CODE}}", _esc(pk.get("code", "")))
        .replace("{{PX}}", f'{float(pk.get("close", 0.0)):.2f}')
        .replace("{{CHG_CLASS}}", cls)
        .replace("{{CHG_TEXT}}", txt)
        .replace("{{CARDTAG}}", _esc(cardtag))
        .replace("{{MAIN}}", _client_body(pk))
    )
