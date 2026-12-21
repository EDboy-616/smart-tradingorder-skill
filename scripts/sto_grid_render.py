"""线路 1 网格交易 HTML 渲染：投顾版（参考线路 2 的 V5 单卡版式）+ 客户版。"""
from __future__ import annotations

import html as _html
import json
from pathlib import Path

import sto_render as SR
import sto_rule as R

TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "assets" / "grid-template.html"
CLIENT_TEMPLATE_PATH = Path(__file__).resolve().parent.parent / "assets" / "grid-client-template.html"

FOOT_DISC = (
    "本页为历史回测与参数参考，不构成投资建议。筛选条件与网格参数按一创智富通 App 智能交易底座整理；"
    "触发≠成交；网格失效后 App 不代卖持仓。回测按日线保守估算（两条日内路径取较差、滑点 0.05%、"
    "万1 佣金与 5 元最低佣金、卖出印花 0.05%）。"
)


def _esc(s: str) -> str:
    return _html.escape(str(s), quote=False)


def _chg(pk: dict) -> tuple[str, str]:
    v = pk.get("chg_pct", 0.0) or 0.0
    cls = "up" if v > 0 else ("dn" if v < 0 else "flat")
    sign = "+" if v > 0 else ("−" if v < 0 else "")
    return cls, f"{sign}{abs(v):.2f}%"


def _screen_short(label: str, txt: str) -> str:
    s = txt.split("（")[0]
    if label == "历史数据":
        return s.replace(" 个交易日", " 交易日")
    if label == "波动适中":
        return s
    if label == "区间结构":
        return s
    if label == "长期横盘":
        return s.replace("250日涨跌", "250日").replace("收/MA250", "年线").replace("20日斜率", "斜率")
    if label == "震荡强度":
        return s.replace("ADX14 ", "ADX ")
    if label == "来回穿越":
        return s.replace("近60日穿越MA20 ", "MA20 ").replace(" 次", "次")
    if label == "流动性":
        return s.split("日均成交额 ")[-1].replace(" 亿", " 亿/日")
    return s


def _screenbar(pk: dict) -> str:
    gates = pk.get("gates") or []
    ok_n = sum(1 for g in gates if g.get("ok"))
    total = len(gates)
    chips = []
    for g in gates:
        ok = bool(g.get("ok"))
        label = str(g.get("label", ""))
        full = str(g.get("text") or "")
        chips.append(
            f'<span class="schip{" no" if not ok else ""}" title="{_esc(full)}">'
            f'<em>{"✓" if ok else "✗"}</em>{_esc(label)}'
            f'<small>{_esc(_screen_short(label, full))}</small></span>'
        )
    if pk.get("ok"):
        headline = f'前置筛选 <b class="ok">{ok_n}/{total} 通过</b>'
        res = '→ <b>进入网格参数计算</b>'
    else:
        headline = f'前置筛选 <b class="no">{ok_n}/{total} 通过</b>'
        res = f'<b>不进入参数计算</b> · {_esc(pk.get("why", ""))}'
    return (
        '<div class="screenbar">'
        f'<div class="sheadline"><span>筛选条件</span>{headline}<span class="sres">{res}</span></div>'
        f'<div class="schips">{"".join(chips)}</div>'
        '</div>'
    )


def _review_stats_grid(rv: dict, daily: dict) -> str:
    strat = daily["strat"]
    ret = strat[-1] / strat[0] - 1.0 if strat and strat[0] else 0.0
    nav = f"{100.0 * (1.0 + ret):.1f}"
    trades = daily.get("trades") or []
    n = len(trades)
    wins = sum(1 for t in trades if t.get("ret", 0) > 0)
    avg = (sum(t["ret"] for t in trades) / n) if n else None
    bk = daily.get("bench") or []
    bret = (bk[-1] / bk[0] - 1.0) if bk and bk[0] else None
    peak = strat[0]
    mdd = 0.0
    for v in strat:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1.0 if peak else 0.0)

    def cell(label: str, val: str) -> str:
        return f'<div class="stat"><span>{label}</span><b>{val}</b></div>'

    head = f'<div class="stat nav"><span>策略净值</span><b>{nav}</b><i>4 年总收益 {SR._pct(ret)}</i></div>'
    return (
        head
        + cell("完成对数", str(n))
        + cell("配对胜率", f"{wins / n * 100:.0f}%" if n else "—")
        + cell("平均每对", SR._pct(avg) if avg is not None else "—")
        + (cell("持有对照", SR._pct(bret)) if bret is not None else "")
        + cell("最大回撤", SR._dd(mdd))
    )


def _review_block_grid(pk: dict, rv: dict) -> str:
    daily = rv.get("daily")
    if not daily or not daily.get("dates"):
        return '<div class="bmeta"><span>筛选通过后的样本期内暂无可用日线序列</span></div>'
    svg = SR.build_zoom_svg(daily["dates"], daily["strat"], daily.get("bench"), daily.get("px"))
    js = json.dumps(daily, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    stats = _review_stats_grid(rv, daily)
    meta = (
        "示例 15 万 · 先买 1 格底仓 · 最多 3 格 · 仅筛选通过日建网格 · 万1 佣金（5 元地板）· 滑点 0.05%"
    )
    note2 = (
        "保守口径：日线两条日内路径取较差；盘中越界 / 最大持仓 / 除权即结束；"
        "失效后按次日开盘人工清仓；20 日仅人工复盘，不强制到期。"
    )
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
        '<div class="lg"><span><i class="s1"></i>策略净值</span>'
        '<span><i class="s2"></i>该票持有（含分红）</span>'
        '<span><i class="s3"></i>股价（右轴）</span></div>'
        f'<div class="bmeta"><span>样本 {daily["dates"][0]} → {daily["dates"][-1]} · '
        f'{len(daily["dates"])} 交易日 · {meta}</span><span>{note2}</span></div>'
        f'<script class="cdata" type="application/json">{js}</script>'
    )


def _fee_block_grid(pk: dict, rv: dict) -> str:
    amount = float(pk.get("amount") or 50000.0)
    tiers = (("万1", 0.0001), ("万2", 0.0002), ("万3", 0.0003), ("万5", 0.0005))
    rows = []
    costs = []
    for nm, rate in tiers:
        c = max(amount * rate, R.MIN_COMMISSION) * 2 + amount * R.STAMP_TAX
        costs.append((nm, c))
    cmax = max(c for _, c in costs) or 1.0
    for nm, c in costs:
        base = nm == "万1"
        w = max(6, int(round(c / cmax * 100)))
        rows.append(
            f'<div class="frow{" base" if base else ""}">'
            f'<span class="frate">{nm}{"<em>基准</em>" if base else ""}</span>'
            f'<span class="fnet">{c:.1f}<small>元</small></span>'
            f'<span class="fbarbox"><i style="width:{w}%"></i></span>'
            f'<span class="fcost"><b>{c / amount * 100:.3f}%</b></span></div>'
        )
    n = int(rv.get("orders_count") or 0)
    fees = float(rv.get("fees_total") or 0.0)
    html = (
        f'<div class="feehz">'
        '<div class="frow head"><span>全佣费率</span><span>每对往返费用</span>'
        '<span>柱长＝费用</span><span>占每笔</span></div>' + "".join(rows) + '</div>'
    )
    note = (
        f'以单笔约 {SR._money(amount)} 元网格往返为例（双边佣金 + 卖出印花 0.05% + 5 元最低佣金）· '
        f'基准万1 · 回测窗口内 <span class="feeord">{n}</span> 笔委托 · 累计手续费 '
        f'<span class="feetot">{fees:,.0f}</span> 元（含底仓买入与失效人工清仓）'
    )
    return html + f'<div class="feenote">{note}</div>'


def _panel_grid(pk: dict, rv: dict) -> str:
    ok = pk.get("ok", False)
    vcls = "" if ok else " nogo"
    verdict = "网格交易" if ok else "不做"
    why = "" if ok else f'<div class="vwhy">{_esc(pk.get("why", ""))}</div>'
    screen = _screenbar(pk)
    if not ok:
        body = (
            f'<section class="verdict{vcls}"><div class="vlabel">操作建议</div><h2>{verdict}</h2>{why}</section>'
            + screen
            + '<div class="nopanel"><b>筛选未通过，不进入网格参数计算。</b>'
            '只有前置筛选全部通过后，才计算基准价、步长、区间、每笔股数与最大持仓；'
            '本票本期不生成网格参数、回测与费率页面。</div>'
        )
        return f'<div data-mode="g">{body}</div>'

    base = float(pk["base"])
    lo, hi = float(pk["lo"]), float(pk["hi"])
    step_pct = float(pk["step_pct"])
    step = float(pk["step"])
    sh = int(pk["shares"])
    max_sh = int(pk["max_shares"])
    amount = float(pk["amount"])

    s1 = (
        f'<div><span>初始基准价</span><b>{base:.2f}</b>'
        f'<small>先买 {sh:,} 股底仓 · 首档卖 {pk["up_px"]:.2f} / 买 {pk["down_px"]:.2f}</small></div>'
    )
    s2 = (
        f'<div><span>每涨 / 每跌</span><b>{step_pct:.2f}<em>%</em></b>'
        f'<small>0.5×ATR20 = {step:.2f} 元 · 涨跌同幅</small></div>'
    )
    s3 = (
        f'<div><span>每笔委托</span><b>{sh:,}<em>股</em></b>'
        f'<small>≈ {SR._money(amount)} 元 / 笔 · 最大持仓 {max_sh:,} 股（3 格）</small></div>'
    )
    rows = (
        SR._prow("初始基准价", f'{base:.2f}<em>T 日收盘</em>')
        + SR._prow("价格区间", f'{lo:.2f} – {hi:.2f}<em>近 60 日高低点</em>')
        + SR._prow("每上涨卖出 / 每下跌买入", f'{step_pct:.2f}%<em>0.5×ATR20 = {step:.2f} 元</em>')
        + SR._prow("每笔委托数量", f'{sh:,} 股<em>≈ {SR._money(amount)} 元</em>')
        + SR._prow("初始底仓", f'{sh:,} 股<em>先买 1 格，约 {SR._money(amount)} 元</em>')
        + SR._prow("最大持仓 / 最小底仓", f'{max_sh:,} 股 / 0 股<em>3 格 / 0</em>')
        + SR._prow("复盘日", f'{pk["review_date"]}<em>T+20 交易日 · App 不会自动到期</em>')
    )
    setup = (
        '<div class="steps">'
        f'<div class="step"><span class="n">01</span>先买 1 格底仓：{sh:,} 股（约 {SR._money(amount)} 元）</div>'
        '<div class="step"><span class="n">02</span>交易 → 智能交易 → 网格交易；照 01 填区间 / 基准价 / 涨跌% / 每笔数量 / 最大持仓 / 最小底仓</div>'
        '<div class="step"><span class="n">03</span>委托：限价 · 买入即时卖一价 · 卖出即时买一价 · 触发失败立即结束＝开启</div>'
        f'<div class="step"><span class="n">04</span>复盘日 {pk["review_date"]} 复核；失效后 App 不会代卖持仓</div>'
        "</div>"
    )
    mon = (
        f'<li><b>触发</b>每次触发后基准价＝最新价，按同一 {step_pct:.2f}% 继续</li>'
        '<li><b>成交</b>触发≠成交 · 当日未成作废</li>'
        f'<li><b>越界</b>盘中跌破 {lo:.2f} 或涨破 {hi:.2f} 立即结束</li>'
        f'<li><b>持仓</b>已持 {max_sh:,} 股后再触发买入 / 持仓不足 1 格再触发卖出 → 结束</li>'
        '<li><b>变动</b>除权除息 / 触发委托失败（开关开启）→ 结束</li>'
    )
    review_html = _review_block_grid(pk, rv)
    fee_html = _fee_block_grid(pk, rv)
    body = (
        f'<section class="verdict{vcls}"><div class="vlabel">操作建议</div><h2>{verdict}</h2>{why}</section>'
        '<div class="scene"><b>适用</b>震荡区间 · 先买 1 格底仓 · 总预算 15 万（示例 50 万的 30%）'
        '<span class="opp">App 不会自动到期 · 20 交易日仅人工复盘</span></div>'
        + screen
        + f'<div class="stripe">{s1}{s2}{s3}</div>'
        + '<div class="duo">'
        + '<section class="sec"><div class="shead"><span class="num">01</span><h3>关键参数</h3>'
        + '<span class="hint">5 个数 + 2 道持仓线</span></div>' + rows + '</section>'
        + '<div class="side">'
        + '<section class="sec"><div class="shead"><span class="num">02</span><h3>设置</h3></div>' + setup + '</section>'
        + '<section class="sec"><div class="shead"><span class="num">03</span><h3>监控</h3></div>'
        + f'<ul class="mon">{mon}</ul></section>'
        + '</div></div>'
        + '<section class="sec"><div class="shead"><span class="num">04</span><h3>策略回测（本票）</h3>'
        + '<span class="hint">筛选通过才建网格</span></div>' + review_html + '</section>'
        + '<section class="sec"><div class="shead"><span class="num">05</span><h3>费率影响</h3>'
        + '<span class="hint">网格 · 5 万 / 笔往返</span></div>' + fee_html + '</section>'
    )
    return f'<div data-mode="g">{body}</div>'


def render_grid_page(pk: dict, rv: dict | None = None) -> str:
    tpl = TEMPLATE_PATH.read_text(encoding="utf-8")
    title = f'{pk.get("name", "")} {pk.get("code", "")} · 网格交易投顾底稿'
    cls, txt = _chg(pk)
    main = _panel_grid(pk, rv or {})
    return (
        tpl.replace("{{TITLE}}", _esc(title))
        .replace("{{DATE}}", _esc(pk.get("date", "")))
        .replace("{{NAME}}", _esc(pk.get("name", "")))
        .replace("{{CODE}}", _esc(pk.get("code", "")))
        .replace("{{PX}}", f'{float(pk.get("close", 0.0)):.2f}')
        .replace("{{CHG_CLASS}}", cls)
        .replace("{{CHG_TEXT}}", txt)
        .replace("{{MAIN}}", main)
        .replace("{{FOOT_DISC}}", _esc(FOOT_DISC))
    )


def render_grid_client(pk: dict) -> str:
    tpl = CLIENT_TEMPLATE_PATH.read_text(encoding="utf-8")
    title = f'{pk.get("name", "")} {pk.get("code", "")} · 网格交易客户参数卡'
    cls, txt = _chg(pk)
    if not pk.get("ok"):
        main = (
            '<div class="nogo">本期不进入网格<small>'
            f'{_esc(pk.get("why", ""))}；前置筛选未通过，不计算网格参数。</small></div>'
            '<div class="warn"><b>说明：</b>只有满足全部筛选条件的股票，才会生成本页的网格参数。</div>'
        )
    else:
        base = float(pk["base"])
        lo, hi = float(pk["lo"]), float(pk["hi"])
        step_pct = float(pk["step_pct"])
        step = float(pk["step"])
        sh = int(pk["shares"])
        max_sh = int(pk["max_shares"])
        amount = float(pk["amount"])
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
            f'<div class="num"><div class="k"><b>每笔股数</b></div>'
            f'<div class="v">{sh:,}<small>股</small></div>'
            f'<div class="s">约 {SR._money(amount)} 元</div></div>'
            f'<div class="num wide"><div class="k"><b>最大持仓 / 最小底仓</b></div>'
            f'<div class="v">{max_sh:,}<small>股 / 0 股</small></div>'
            f'<div class="s">先买 {sh:,} 股底仓（1 格），最多 3 格；最小底仓填 0</div></div>'
            '</div>'
        )
        steps = (
            '<div class="lead">App 里这样做<em>智富通 · 智能交易</em></div>'
            '<ol class="ol">'
            f'<li><b>先买 1 格底仓：</b>{sh:,} 股，约 {SR._money(amount)} 元。</li>'
            '<li><b>交易 → 智能交易 → 网格交易：</b>照上面 5 个数填；委托选<b>限价</b>，'
            '买入价“即时卖一价”、卖出价“即时买一价”；触发失败立即结束<b>打开</b>。</li>'
            f'<li><b>复盘日 {pk["review_date"]} 复核：</b>App 不会自动到期。</li>'
            '</ol>'
            '<div class="todo">'
            f'<div><b>盘中越界：</b>跌破 {lo:.2f} 或涨破 {hi:.2f}，网格立即结束。<span>不会自动卖持仓</span></div>'
            f'<div><b>持仓触线：</b>已持 {max_sh:,} 股后再买，或持仓不足 1 格再卖，网格立即结束。</div>'
            '<div><b>其他：</b>除权除息、触发委托失败（开关已打开）也会结束；结束后请自行处理持仓。</div>'
            '</div>'
            '<div class="warn"><b>提醒：</b>网格适合震荡区间，不适合单边趋势。历史回测与费率见投顾版；'
            '触发不等于成交，不承诺收益。</div>'
        )
        main = nums + steps
    return (
        tpl.replace("{{TITLE}}", _esc(title))
        .replace("{{DATE}}", _esc(pk.get("date", "")))
        .replace("{{NAME}}", _esc(pk.get("name", "")))
        .replace("{{CODE}}", _esc(pk.get("code", "")))
        .replace("{{PX}}", f'{float(pk.get("close", 0.0)):.2f}')
        .replace("{{CHG_CLASS}}", cls)
        .replace("{{CHG_TEXT}}", txt)
        .replace("{{MAIN}}", main)
    )