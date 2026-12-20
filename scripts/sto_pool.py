# ================= 组合池状态表 =================

def render_pool_page(rows):
    n_ok = sum(1 for x in rows if x.get("ok"))
    total_amt = sum(x.get("amount") or 0 for x in rows if x.get("ok"))
    date0 = rows[0].get("date", "") if rows else ""
    reset0 = rows[0].get("next_reset", "") if rows else ""
    trs = []
    for x in rows:
        if x.get("ok"):
            st = ('<td class="ok">发卡</td>'
                  f'<td>{x["trigger"]:.2f}</td>'
                  f'<td>{x.get("bounce_pct") or 0:.2f}%</td>'
                  f'<td>{(x.get("shares") or 0):,}</td>'
                  f'<td>{(x.get("amount") or 0):,.0f}</td>'
                  f'<td>{x.get("valid_to")}</td>'
                  f'<td>{x.get("next_reset")}</td>')
        else:
            st = ('<td class="no">不发</td><td colspan="6" class="why">'
                  + (x.get("why") or "") + '</td>')
        rv_ret = x.get("total_ret")
        rv_txt = "—" if rv_ret is None else f"{rv_ret*100:+.1f}%"
        trs.append(
            '<tr><td class="nm">' + (x.get("name") or "") +
            ' <small>' + (x.get("code") or "") + '</small></td>'
            f'<td>{x.get("close") or 0:.2f}</td>' + st +
            f'<td>{x.get("n_trades") or 0} 笔</td><td>{rv_txt}</td></tr>')
    body = "".join(trs)
    L = []
    A = L.append
    A('<!DOCTYPE html>')
    A('<html lang="zh-CN">')
    A('<head><meta charset="UTF-8"/><title>低吸组合池 · 状态表</title>')
    A('<style>')
    A(':root { --ink:#1c1b18; --muted:#6b6458; --line:#d8d0bf; --red:#b23a2a; --paper:#f4f1e8; }')
    A('* { box-sizing: border-box; }')
    A('body { margin:0; background:var(--paper); color:var(--ink);')
    A('  font-family:"Microsoft YaHei","PingFang SC",sans-serif; font-size:14px; line-height:1.5; }')
    A('.wrap { max-width:1080px; margin:0 auto; padding:28px 24px; }')
    A('.kick { font:600 11px/1 Consolas,monospace; letter-spacing:.2em; color:var(--muted); text-transform:uppercase; }')
    A('h1 { font-family:"Songti SC","SimSun",serif; font-size:30px; margin:6px 0 4px; }')
    A('.sub { color:var(--muted); font-size:13px; margin-bottom:14px; }')
    A('.rule { height:2px; background:var(--ink); margin:12px 0 18px; }')
    A('.kpis { display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin-bottom:18px; }')
    A('.kpi { border:1px solid var(--line); padding:12px 14px; background:#fff; }')
    A('.kpi .k { font-size:12px; color:var(--muted); }')
    A('.kpi .v { font-size:26px; font-weight:800; font-family:"Songti SC","SimSun",serif; }')
    A('table { width:100%; border-collapse:collapse; background:#fff; border:1px solid var(--line); font-size:13.5px; }')
    A('th,td { padding:9px 10px; border-bottom:1px solid var(--line); text-align:right; white-space:nowrap; }')
    A('th { font-size:11px; letter-spacing:.06em; color:var(--muted); font-weight:600;')
    A('  border-bottom:1.5px solid var(--ink); text-align:right; }')
    A('th:first-child, td:first-child { text-align:left; }')
    A('td.nm { font-weight:700; } td.nm small { color:var(--muted); font-weight:400; margin-left:6px; font-family:Consolas,monospace; }')
    A('td.ok { color:#1f7a4d; font-weight:700; } td.no { color:var(--red); font-weight:700; }')
    A('td.why { text-align:left; color:var(--muted); }')
    A('.notes { font-size:12.5px; color:var(--muted); margin-top:14px; line-height:1.7; }')
    A('.foot { margin-top:16px; border-top:1px solid var(--line); padding-top:10px; font-size:11px; color:var(--muted); }')
    A('</style></head><body><div class="wrap">')
    A('<div class="kick">SMART TRADING ORDER · 低吸组合池 · 单卡单次</div>')
    A('<h1>组合池状态表</h1>')
    A('<div class="sub">每票一张「反弹买入」卡 · 一笔 15 万资金共同监控 · 先到价先得 · 数据截至 '
      + date0 + ' 收盘</div>')
    A('<div class="rule"></div>')
    A('<div class="kpis">')
    A('  <div class="kpi"><div class="k">池内票数</div><div class="v">' + str(len(rows)) + '</div></div>')
    A('  <div class="kpi"><div class="k">本期可发卡</div><div class="v">' + str(n_ok) + '</div></div>')
    A('  <div class="kpi"><div class="k">合计金额（可发部分）</div><div class="v">'
      + f"{total_amt/10000:.1f} 万" + '</div></div>')
    A('  <div class="kpi"><div class="k">监控时段</div><div class="v" style="font-size:16px">9:30-11:30 / 13:00-14:57</div></div>')
    A('</div>')
    A('<table><thead><tr>')
    A('  <th>标的</th><th>现价</th><th>状态</th><th>监控价</th><th>反弹幅度</th><th>股数</th><th>金额(元)</th>')
    A('  <th>截止日</th><th>下期重设</th><th>4年触发</th><th>4年收益</th>')
    A('</tr></thead><tbody>' + body + '</tbody></table>')
    A('<div class="notes">')
    A('· 先到价先得：任一票先触发并成交，其余票的买单仍挂着（触发≠成交）；同一时间最多一笔在途持仓（单卡单次）。<br/>')
    A('· 成交后：该票第 5 个交易日收盘前卖出同股数（客户经理第 4 日提醒）；其余票继续等。<br/>')
    A('· 没触发：各票到期自动作废，' + reset0 + ' 前后统一重设新一期。<br/>')
    A('· 触发 ≠ 成交；跌停或急跌可能买不到；除权除息当日策略单自动失效。')
    A('</div>')
    A('<div class="foot">数据来源：腾讯日线（不复权）· 万1 佣金（最低 5 元）+ 卖出印花 0.05% · '
      '4 年收益为该票 2023 年以来单卡回放累计。仅供内部参考，不构成投资建议，不承诺收益。</div>')
    A('</div></body></html>')
    html = "\n".join(L)
    low = html.lower()
    for t in ("http://", "https://", "src=", "href=", "@import", "url("):
        if t in low:
            raise RuntimeError("输出含外部引用：" + t)
    return html
