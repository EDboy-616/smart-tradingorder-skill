# 数据源策略（线 2 · 免费行情）

原则：**免费、无 token、可随时替换**。卡面 HTML 不显示数据源（内部口径用）。

## 现状
- **主源：腾讯**（`ifzq.gtimg.cn` / `web.ifzq.gtimg.cn`，日线不复权+前复权；`smartbox.gtimg.cn` 名称解析）。
  双 host 降级、501 限流重试，已稳定跑 4 年全样本回测与 8 只样张。

## 备源（已验证可用，按优先级）
| 源 | 接口 | 验证结果 | 用法 | 局限 |
|---|---|---|---|---|
| **baostock**（本地 Python 库，已装） | `query_history_k_data_plus` | 2026-12-14→18 收盘价与腾讯逐日一致（25.44/25.21/25.20/25.19/25.15） | 免费无 token，`login()` 会话制；日线/复权因子/财务齐全；批量取数最稳 | 仅 A 股+指数；无实时盘口；登录态需单线程 |
| 新浪 klc | `finance.sina.com.cn/.../klc_kl.js` | 返回 56KB 加密序列（可解析，格式需逆向一次） | 无需 key | 数据加密格式，解析成本一次性 |
| 东财 push2his | `push2his.eastmoney.com/api/qt/stock/kline/get` | 本机直连被重置（可能 UA/频控），加代理或换 ut 后可通 | 字段最全 | 反爬较严，需节流 |
| 网易 chddata | `quotes.money.163.com/service/chddata.html` | 502（接口近年不稳定） | CSV 直下 | 时有故障 |

## 切换与校验规则（供 Agent 调用）
1. **默认腾讯**；连续 2 次取数失败 → 自动切 baostock 补齐缺失日期。
2. **双源校验**（可选，报告抽查用）：同一票最近 N 日收盘价两源对比，误差 >0.5% 判异常并标注。
3. **不复权口径不变**：无论哪个源，卡面参数只用不复权真实价；除权除息日策略单失效由底座保证。
4. baostock 取数后必须 `bs.logout()`；登录失败重试 1 次后放弃并报错。

## Agent 调用约定
- 取日线：`sto_fetch.fetch_kline(symbol)`（腾讯）→ 失败时 `baostock` 兜底（待实现：`sto_fetch.fetch_kline_bs`）。
- 名称解析：`smartbox`（腾讯）；baostock 无名称服务，兜底时名称由调用方传入。
- 批量回测/选股：优先 baostock（批量稳定），样张卡面：腾讯（取数快、字段直接）。
