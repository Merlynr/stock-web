# stock-web

A 股游资动向、大盘情绪周期、板块快讯、异动监控与 T+1 策略回测看板（零第三方依赖，Python 标准库直跑）。

## 启动方式

```bash
python backend.py
```

访问：`http://127.0.0.1:18888/index.html`

## 运行单元测试

```bash
python -m unittest discover -s . -p "test_*.py" -v
```
