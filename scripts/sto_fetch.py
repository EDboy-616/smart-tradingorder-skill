"""行情取数：腾讯公开行情接口（日线，不复权 / 后复权）+ 名称解析。

只用标准库；不读写任何凭据；不做任何交易动作。
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import urllib.parse
import urllib.request

KLINE_HOSTS = ("https://ifzq.gtimg.cn", "https://web.ifzq.gtimg.cn")
KLINE_PATH = "/appstock/app/fqkline/get"
CHUNK_COUNT = 640
SMARTBOX_URL = "https://smartbox.gtimg.cn/s3/"
USER_AGENT = "Mozilla/5.0"

# 线路 2 取数起点：保证 2023-01-03 起每个交易日都有 181 根以上历史
HISTORY_START = "2021-12-01"
# 线路 1 取数起点：回测窗口 5 年 + 约 4 年指标预热（3 年横盘筛选 + MA250/ATR/120 日箱体）
GRID_BACKTEST_YEARS = 5
GRID_WARMUP_YEARS = 4


def _years_ago(years: int, today: _dt.date | None = None) -> str:
    d = today or _dt.date.today()
    try:
        return d.replace(year=d.year - years).isoformat()
    except ValueError:
        return d.replace(year=d.year - years, day=28).isoformat()


GRID_HISTORY_START = _years_ago(GRID_BACKTEST_YEARS + GRID_WARMUP_YEARS)


class FetchError(RuntimeError):
    """取数失败（网络、接口、代码错误）。"""


def _http_get(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Referer": "https://gu.qq.com/"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
    except Exception as exc:  # noqa: BLE001
        raise FetchError(f"网络请求失败：{exc}") from exc
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gbk", "replace")


def _parse_hint(text: str) -> list[dict]:
    m = re.search(r'v_hint="(.*?)"', text, re.S)
    if not m or not m.group(1):
        return []
    try:
        payload = json.loads('"' + m.group(1) + '"')
    except json.JSONDecodeError:
        payload = m.group(1)
    out = []
    for item in payload.split("^"):
        parts = item.split("~")
        if len(parts) >= 5 and parts[1].isdigit():
            out.append(
                {"market": parts[0], "code": parts[1], "name": parts[2], "type": parts[4]}
            )
    return out


def _smartbox(query: str) -> list[dict]:
    url = SMARTBOX_URL + "?v=2&q=" + urllib.parse.quote(query) + "&t=all"
    return _parse_hint(_http_get(url))


def resolve(query: str) -> dict:
    """把用户输入（600519 / sh600519 / 贵州茅台）解析成 {symbol, code, market, name}。"""
    q = (query or "").strip()
    if not q:
        raise FetchError("缺少股票代码或名称")

    m = re.fullmatch(r"(?i)(sh|sz)?\s*(\d{6})", q)
    if m:
        market = (m.group(1) or "").lower()
        code = m.group(2)
        if not market:
            if code.startswith(("60", "68")):
                market = "sh"
            elif code.startswith(("00", "30")):
                market = "sz"
            else:
                raise FetchError(f"不支持该代码：{code}（仅沪深 A 股）")
        hits = _smartbox(code)
        hit = next(
            (h for h in hits if h["code"] == code and h["market"] == market
             and str(h.get("type", "")).startswith("GP-A")),
            None,
        )
        if hit is None:
            raise FetchError(f"未找到沪深 A 股代码 {code}")
        return {"symbol": market + code, "code": code, "market": market, "name": hit["name"]}

    hits = [h for h in _smartbox(q) if str(h.get("type", "")).startswith("GP-A")]
    if not hits:
        raise FetchError(f"未找到名称匹配「{q}」的沪深 A 股")
    exact = [h for h in hits if h["name"] == q]
    if exact:
        hit = exact[0]
    elif len(hits) == 1:
        hit = hits[0]
    else:
        brief = "、".join(f"{h['name']}({h['code']})" for h in hits[:6])
        raise FetchError(f"名称「{q}」匹配到多只：{brief}；请直接输入代码")
    return {
        "symbol": hit["market"] + hit["code"],
        "code": hit["code"],
        "market": hit["market"],
        "name": hit["name"],
    }


def _kline_once(symbol: str, start: str, end: str, fq: str) -> list[list]:
    """优先走不复权专用接口 kline/kline；复权数据走 fqkline/get。两域名互为备份。"""
    paths = ["/appstock/app/fqkline/get"] if fq else ["/appstock/app/kline/kline", "/appstock/app/fqkline/get"]
    last_err: Exception | None = None
    for path in paths:
        for host in KLINE_HOSTS:
            url = f"{host}{path}?param={symbol},day,{start},{end},{CHUNK_COUNT},{fq}"
            try:
                text = _http_get(url)
                data = json.loads(text)
            except (FetchError, json.JSONDecodeError) as exc:
                last_err = exc
                continue
            node = (data.get("data") or {}).get(symbol) or {}
            for key in ([fq + "day", "day"] if fq else ["day"]):
                if isinstance(node.get(key), list) and node[key]:
                    return node[key]
            if node:
                return []
    raise FetchError(f"行情接口不可用：{last_err}")


def fetch_daily(symbol: str, start: str = HISTORY_START, end: str = "", fq: str = "") -> list[dict]:
    """取日线（自动分段翻页）。fq="" 不复权，fq="qfq" 前复权，fq="hfq" 后复权。

    返回按日期升序的 [{"date","open","close","high","low","volume"}]。
    """
    from datetime import date, timedelta

    if not end:
        end = date.today().isoformat()
    rows_by_date: dict[str, list] = {}
    cur_end = end
    for _ in range(12):
        chunk = _kline_once(symbol, start, cur_end, fq)
        added = 0
        for row in chunk:
            if isinstance(row, list) and len(row) >= 6 and row[0] not in rows_by_date:
                rows_by_date[row[0]] = row
                added += 1
        if not added:
            break
        first = min(rows_by_date)
        if first <= start:
            break
        cur_end = (date.fromisoformat(first) - timedelta(days=1)).isoformat()
        if cur_end < start:
            break

    bars = []
    for d in sorted(rows_by_date):
        row = rows_by_date[d]
        try:
            extra = row[6] if len(row) > 6 and isinstance(row[6], dict) else None
            div_cash = 0.0
            if extra and extra.get("fh_sh") not in (None, ""):
                try:
                    div_cash = float(extra["fh_sh"]) / 10.0  # 每 10 股派现 -> 每股
                except (TypeError, ValueError):
                    div_cash = 0.0
            bars.append(
                {
                    "date": row[0],
                    "open": float(row[1]),
                    "close": float(row[2]),
                    "high": float(row[3]),
                    "low": float(row[4]),
                    "volume": float(row[5]) if row[5] not in ("", None) else 0.0,
                    "ex_div": bool(extra and extra.get("cqr")),
                    "div_text": (extra or {}).get("FHcontent", ""),
                    "div_cash": div_cash,
                }
            )
        except (TypeError, ValueError):
            continue
    if not bars:
        raise FetchError(f"{symbol} 的日线数据为空")
    return bars
