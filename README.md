# stock-web · A 股行情监控与小满桌宠

> A 股游资动向、大盘情绪周期、板块快讯、持仓四重风控、T+1 策略回测看板与 Windows 桌面宠物「小满」（后端零第三方依赖，Python 标准库直跑）。

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](backend.py)
[![Desktop Pet](https://img.shields.io/badge/Xiaoman-Windows%20x64-0078D4?logo=windows&logoColor=white)](desktop_widget/README.md)
[![Hub Integration](https://img.shields.io/badge/zZhuan-Hub%20Sync-10B981)](backend.py)

---

## 1. 整体架构与中台联动

```mermaid
flowchart LR
    Web["Web 看板 (index.html)"] <-->|"HTTP / JSON"| BE["stock-web 后端 (backend.py)<br/>行情聚合 · 持仓风控 · 简报生成"]
    BE -->|"秒级推送告警与持仓变动<br/>(notification_outbox -> zzhuan)"| Hub["zZhuan 个人信息中台"]
    Hub -->|"游标兜底轮询 /api/monitor/state?pet=1"| BE
    Hub -->|"幂等回写 /api/positions/upsert & remove"| BE
    Pet["Windows 桌宠小满 (desktop_widget)"] <-->|"Bearer Token 联通<br/>实时态势 · 账户盈亏 · 建仓平仓"| Hub
    Hub -->|"ForwardRule"| TG["Telegram 通知"]
```

---

## 2. 界面预览

### Web 监控看板（`index.html`）
实时展示监控池内的自选股、持仓、龙虎榜、股吧热榜与热门板块行情，自动标注持仓成本与四重止盈止损点位。

![stock-web 监控看板](docs/images/stock-web-monitor.png)

### Windows 桌宠「小满 · 情报站」
通过 `zZhuan` 中台统一拉取盘中/休市状态、持仓浮盈亏与账户总收益、告警消息及每日简报，支持隐私隐藏金额与快速跳转分析。

![小满情报站](docs/images/xiaoman-center.png)

### 桌宠持仓交易弹窗（建仓 / 加减仓 / 平仓）
在桌宠内即可直接录入建仓、调仓或清仓平仓（支持填写卖出价以计入已实现盈亏），提交后通过 `operation_id` 经 `zZhuan` 中台幂等同步至 `stock-web` 并重算监控池。

![小满持仓交易](docs/images/xiaoman-trade.png)

---

## 3. 核心功能模块

- **监控池与实时风控**（[backend.py](backend.py)、[positions_manager.py](positions_manager.py)）：
  - 合并自选股、近期龙虎榜、股吧热榜与热门板块领涨股，构建去重监控池。
  - **持仓四重卖出提醒**：硬止损（`pos_sl`）、止盈 1/2（`pos_tp1` / `pos_tp2`）、移动止盈（`pos_trailing`）与时间止损（`pos_time`），并随实时行情自动跟踪最高价与分红除权除息。
- **每日简报与增量同步**（[market_assistant.py](market_assistant.py)、[notification_outbox.py](notification_outbox.py)）：
  - 自动生成开盘简报（`brief_open`）与收盘简报（`brief_close`），支持 `/api/monitor/state?pet=1&cursor=...` 游标增量回放（保留近 30 天）与缺口检测。
  - 持久化多通道投递队列（`email`、`tg`、`zzhuan`），接入 `zZhuan` 中台后可实现盘中秒级推送与直连 Telegram 去重。
- **Windows 桌宠「小满」**（[desktop_widget/](desktop_widget/README.md)）：
  - 支持直连服务端或通过 **`zZhuan` 中台**统一连接（DPAPI 加密保存令牌）。
  - 实时展示盘中/休市状态、持仓列表、异动消息、每日简报与**账户维度盈亏**（含已清仓股票的已实现盈亏与自定义账户本金收益率）。
  - 内置「**持仓交易（建仓 / 加减仓 / 平仓）**」弹窗，通过固定 `operation_id` 经中台幂等同步至 `stock-web`。
- **选股推荐与策略回测**（[recommender.py](recommender.py)、[strategy_backtest.py](strategy_backtest.py)）：
  - 支持多指标技术分析、季度题材日历与前复权日线回测。

---

## 3. 快速启动

```bash
# 本地运行（默认监听 127.0.0.1:18888）
python backend.py
```

浏览器访问：`http://127.0.0.1:18888/index.html`

> 与同机 Docker 中的 `zZhuan` 联调时，请使用 `HOST=0.0.0.0`（[deploy.sh](deploy.sh) 已设为默认值）并确保防火墙未对公网开放 `18888` 端口。

---

## 4. 板块数据与页面缓存机制

- **板块快讯与监控快照**：板块快讯、异动监控和今日推荐共用行业、概念两份快照。盘中每类快照最长复用 10 分钟，今日推荐按日期缓存 30 分钟；休市时显示最近一次快照。请求失败时保留已取得的数据并在界面显示采集时间；连续失败分别等待 5、15、30 分钟后再试（HTTP 429 以服务端提示为准）。快照和退避状态保存在 `sector_cache/`。
- **交易时段**：按北京时间判断。2026 年节假日来自[上交所休市安排](https://www.sse.com.cn/disclosure/dealinstruc/closed/)，后续年份公告发布后需更新 [sector_snapshots.py](sector_snapshots.py) 中的休市日期。
- **页面缓存**：今日推荐保留 30 分钟缓存（保存在 `recommendation_snapshot.json`），到期时后台计算更新。大盘和快讯各缓存 60 秒；推荐、回测、历史胜率共用相同代码和周期的前复权日线，缓存 5 分钟。异动监控每轮扫描后等待 20 秒。

---

## 5. 运行单元测试

```bash
python -m unittest discover -s . -p "test_*.py" -v
```

---

## 6. 发布与自动升级规范（Git Tag）

生产环境**不随 `master` 日常提交自动升级**，统一通过 `v*.*.*` 标签发版（同时触发 GitHub Actions 打包桌宠 `Xiaoman` 与 VPS 服务端自动升级）：

1. **发版流程（供开发者与后续 AI 遵循）**：
   - 将代码提交并推送到 `master`。
   - 若涉及桌宠改动，先更新 [desktop_widget/updater.py](desktop_widget/updater.py) 版本号与 [desktop_widget/RELEASE_NOTES.md](desktop_widget/RELEASE_NOTES.md) 并提交。
   - 打标签并推送：`git tag vX.Y.Z && git push origin vX.Y.Z`。
2. **VPS 自动升级与回滚**：
   - 使用 `./deploy.sh --watch-tag`（配合 `cron` 每 5 分钟运行一次）。检测到新 `v*.*.*` 标签后自动切换标签、校验语法、重启服务并检查 `/status`；若失败自动回滚到上一版本。
   - 手动指定标签部署：`./deploy.sh --tag vX.Y.Z`。

```cron
*/5 * * * * /data/workspace/stock-web/deploy.sh --watch-tag >> /home/user/stock-web-upgrade.log 2>&1
```

更多桌宠文档：[使用与构建](desktop_widget/README.md) · [研发计划](desktop_widget/ROADMAP.md)
