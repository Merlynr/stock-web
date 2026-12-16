# stock-web

Windows 桌宠小满 · [使用与构建](desktop_widget/README.md) · [研发计划](desktop_widget/ROADMAP.md)

A 股游资动向、大盘情绪周期、板块快讯、异动监控与 T+1 策略回测看板（零第三方依赖，Python 标准库直跑）。

## 启动方式

```bash
python backend.py
```

访问：`http://127.0.0.1:18888/index.html`

## 板块数据更新

板块快讯、异动监控和今日推荐共用行业、概念两份快照。盘中每类快照最长复用 10 分钟，今日推荐仍按日期缓存 30 分钟。休市时显示最近一次快照。首次使用且还没有快照时，每类可尝试查询一次。

请求失败时保留已取得的数据，页面显示采集时间。连续失败分别等待 5、15、30 分钟后再试。HTTP 429 如果提供了更长的等待时间，以服务器提示为准。快照和退避状态保存在 `sector_cache/`，请求结果和耗时记录在后端控制台。

交易时段按北京时间判断。2026 年节假日来自[上交所休市安排](https://www.sse.com.cn/disclosure/dealinstruc/closed/)。后续年份公告发布后需更新 `sector_snapshots.py` 中的休市日期。

## 页面缓存

今日推荐保留 30 分钟缓存，到期时通过后台计算更新，页面先展示同一日期最近一次的结果。最近生成的快照保存在 `recommendation_snapshot.json`。没有快照时，页面每 5 秒查询一次生成状态。

大盘和快讯各缓存 60 秒。大盘指数和涨停池并行请求，新浪和同花顺快讯也并行请求。快讯更新失败时会显示上次结果和更新时间。推荐、回测、历史胜率共用相同代码和周期的前复权日线，缓存 5 分钟。异动监控仍每轮扫描后等待 20 秒，状态接口读取上次后台扫描结果。

## 运行单元测试

```bash
python -m unittest discover -s . -p "test_*.py" -v
```

## 发布与自动升级规范（Git Tag）

生产环境**不随 `master` 日常提交自动升级**，统一通过 `v*.*.*` 标签发版（同时触发 GitHub Actions 打包桌宠 `Xiaoman` 与 VPS 服务端自动升级）：

1. **发版流程（供开发者与后续 AI 遵循）**：
   - 将代码提交并推送到 `master`。
   - 更新 `desktop_widget/updater.py` 版本号与 `desktop_widget/RELEASE_NOTES.md`（若涉及桌宠），提交后打标签并推送：`git tag vX.Y.Z && git push origin vX.Y.Z`。
2. **VPS 自动升级与回滚**：
   - 使用 `./deploy.sh --watch-tag`（配合 `cron` 每 5 分钟运行一次）。检测到新 `v*.*.*` 标签后自动切换标签、校验语法、重启服务并检查 `/status`；若失败自动回滚到上一版本。
   - 手动指定标签部署：`./deploy.sh --tag vX.Y.Z`。

```cron
*/5 * * * * /data/workspace/stock-web/deploy.sh --watch-tag >> /var/log/stock-web-upgrade.log 2>&1
```
