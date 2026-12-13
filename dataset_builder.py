"""A股游资动向 - 决策数据集合与三阶段（买前/买中/买后）买卖目标构建器。

基于 recommender.get_recommendations() 输出的候选数据，自动归类：
1. 主力性质（机构主导 / 游资机构共振 / 一线游资主导 / 散户博弈偏散 / 主力兑现撤离 / 暂无龙虎榜）
2. 筹码结构（低位集中吸筹 / 低位待突破 / 中继健康换手 / 高位派发警戒 / 套牢承压）
3. 三阶段操作目标：
   - 买前 (pre_buy): 准入结论 + 4项核验清单
   - 买中 (in_buy): 建议仓位% + 低吸区间 + 突破确认价 + 盘中介入条件
   - 买后 (post_buy): 止盈目标1 + 止盈目标2 + 移动止盈纪律 + 硬止损价 + 时间止损
4. 支持导出标准 CSV（UTF-8 BOM，Excel 兼容）与 JSON。
"""

from __future__ import annotations

import csv
import io
import json
from typing import Any


def classify_main_force(lhb: dict[str, Any]) -> tuple[str, str]:
    """根据龙虎榜净买入与席位结构判断主力性质。"""
    if not lhb or not lhb.get("available"):
        return "暂无龙虎榜", "未上近期龙虎榜，以技术与板块资金为主"

    net_yi = float(lhb.get("net_buy_yi") or 0.0)
    jg_cnt = int(lhb.get("jg_count") or 0)
    lasa_cnt = int(lhb.get("lasa_count") or 0)
    famous_cnt = int(lhb.get("famous_count") or len(lhb.get("hot_seats") or []))

    if net_yi < -0.2 and (lasa_cnt >= 2 or (jg_cnt == 0 and famous_cnt == 0)):
        return "主力兑现撤离", f"龙虎榜净卖出 {net_yi:.2f} 亿，谨防高位接盘"
    if net_yi < -0.5:
        return "主力分歧兑现", f"净卖出 {net_yi:.2f} 亿，资金以兑现为主"
    if jg_cnt >= 1 and famous_cnt >= 1 and net_yi > 0:
        return "游资机构共振", f"机构 {jg_cnt} 席 + 游资 {famous_cnt} 席合力净买 {net_yi:+.2f} 亿"
    if jg_cnt >= 1 and net_yi >= 0:
        return "机构主导", f"机构专用 {jg_cnt} 席次净买入 {net_yi:+.2f} 亿"
    if famous_cnt >= 1 and net_yi >= 0:
        return "一线游资主导", f"知名游资 {famous_cnt} 席次净买入 {net_yi:+.2f} 亿"
    if lasa_cnt >= 2:
        return "散户博弈偏散", f"拉萨系出现 {lasa_cnt} 席次，筹码接力偏散"
    if net_yi > 0:
        return "资金净流入", f"龙虎榜净买入 {net_yi:+.2f} 亿"
    return "多空平衡", "龙虎榜买卖力量接近"


def classify_chip_structure(tech: dict[str, Any], early_acc: dict[str, Any]) -> tuple[str, str]:
    """根据获利盘、90%筹码集中度、均线趋势与吸筹信号判断筹码结构。"""
    chip = (tech or {}).get("chip_distribution") or {}
    profit = float(chip.get("profit_ratio") or 0.0)
    conc = float(chip.get("concentration_90") or 0.0)
    avg_cost = float(chip.get("avg_cost") or 0.0)
    trend = str((tech or {}).get("trend_label") or "震荡整理")
    acc_detected = bool((early_acc or {}).get("detected"))

    if acc_detected and profit <= 75.0:
        return "低位集中吸筹", f"检测到温和吸筹，获利盘 {profit:.1f}%，集中度 {conc:.1f}%"
    if profit >= 85.0:
        return "高位派发警戒", f"获利盘高达 {profit:.1f}%，短线兑现抛压较大"
    if 50.0 <= profit < 85.0 and (conc <= 20.0 or trend == "多头排列"):
        return "中继健康换手", f"平均成本 {avg_cost:.2f}，获利盘 {profit:.1f}%，筹码结构偏强"
    if profit < 30.0:
        return "套牢承压", f"仅 {profit:.1f}% 筹码盈利，上方套牢盘较重"
    if conc > 0 and conc <= 18.0:
        return "低位待突破", f"90%集中度 {conc:.1f}% 偏收敛，等待放量方向选择"
    return "筹码换手震荡", f"平均成本 {avg_cost:.2f}，获利盘 {profit:.1f}%"


def _regime_position_cap(phase: str) -> int:
    return {
        "rally": 30,
        "ignite": 25,
        "repair": 15,
        "climax": 10,
        "ice": 5,
        "ebb": 0,
    }.get(phase, 15)


def build_three_stage_plan(item: dict[str, Any], market: dict[str, Any]) -> dict[str, Any]:
    """为单只候选股生成买前/买中/买后三阶段结构化建议与目标价位。"""
    quote = item.get("quote") or {}
    price = float(quote.get("price") or 0.0)
    tech = item.get("tech") or {}
    levels = tech.get("levels") or {}
    lhb = item.get("lhb") or {}
    early_acc = item.get("early_accumulation") or {}
    intel = item.get("stock_intel") or {}
    trade_plan = item.get("trade_plan") or {}
    score = float(item.get("score") or 0.0)
    risk_tags = list(item.get("risk_tags") or [])

    phase = str((market or {}).get("phase") or "repair")
    phase_label = str((market or {}).get("label") or "修复")

    mf_type, mf_desc = classify_main_force(lhb)
    chip_type, chip_desc = classify_chip_structure(tech, early_acc)

    risk_notices = list(intel.get("risk_notices") or [])
    has_risk_notice = len(risk_notices) > 0
    high_risk = ("高位派发风险" in risk_tags) or (chip_type == "高位派发警戒" and mf_type in ("主力兑现撤离", "散户博弈偏散"))

    # 1. 买前准入判定 (pre_buy)
    if phase in ("ebb", "ice") or high_risk or has_risk_notice or score < 45:
        gate_status = "剔除回避" if (high_risk or has_risk_notice or score < 45 or mf_type == "主力兑现撤离") else "仅低吸观察"
    elif score >= 68 and mf_type not in ("主力兑现撤离", "散户博弈偏散"):
        gate_status = "准入关注"
    elif score >= 55:
        gate_status = "仅低吸观察"
    else:
        gate_status = "剔除回避"

    checklist = [
        {"item": "大盘环境", "ok": phase in ("ignite", "rally", "repair"), "text": f"{phase_label}期"},
        {"item": "主力性质", "ok": mf_type in ("游资机构共振", "机构主导", "一线游资主导", "资金净流入"), "text": mf_type},
        {"item": "筹码结构", "ok": chip_type in ("低位集中吸筹", "中继健康换手", "低位待突破"), "text": chip_type},
        {"item": "公告排雷", "ok": not has_risk_notice, "text": "无风险公告" if not has_risk_notice else f"{len(risk_notices)}条风险公告"},
    ]

    # 2. 买中目标与仓位 (in_buy)
    cap_pct = _regime_position_cap(phase)
    if gate_status == "剔除回避":
        position_pct = 0
    elif gate_status == "仅低吸观察":
        position_pct = min(cap_pct, 10)
    else:
        position_pct = cap_pct if score >= 75 else max(10, int(cap_pct * 0.7))

    buy_zone = list(trade_plan.get("buy_zone") or [0.0, 0.0])
    resistance = float(levels.get("resistance") or 0.0)
    if price > 0:
        breakout_price = round(max(price * 1.015, resistance if resistance > price else price * 1.025), 2)
    else:
        breakout_price = 0.0

    if position_pct == 0:
        entry_condition = f"大盘「{phase_label}」或标的处于风险期，暂不开仓"
    elif chip_type in ("低位集中吸筹", "低位待突破"):
        entry_condition = f"回踩 {buy_zone[0]}~{buy_zone[1]} 缩量企稳低吸，或放量突破 {breakout_price}（量比≥1.5）"
    else:
        entry_condition = f"分时回踩均价线不破且处于 {buy_zone[0]}~{buy_zone[1]} 区间分批介入"

    # 3. 买后卖出目标 (post_buy)
    stop_loss = float(trade_plan.get("stop_loss") or (round(price * 0.96, 2) if price > 0 else 0.0))
    tp1 = float(trade_plan.get("take_profit") or (round(price * 1.06, 2) if price > 0 else 0.0))
    if price > 0:
        tp2 = round(max(tp1 * 1.04, price * 1.11), 2)
    else:
        tp2 = 0.0

    trailing_rule = "冲高获利后若从高点回撤≥3%或收盘跌破MA5则移动止盈"
    if mf_type in ("散户博弈偏散", "主力兑现撤离"):
        trailing_rule = "筹码偏散/主力分歧，触及止盈1建议直接兑现不恋战"

    return {
        "main_force_type": mf_type,
        "main_force_desc": mf_desc,
        "chip_structure": chip_type,
        "chip_desc": chip_desc,
        "pre_buy": {
            "gate_status": gate_status,
            "checklist": checklist,
        },
        "in_buy": {
            "position_pct": position_pct,
            "low_buy_zone": buy_zone,
            "breakout_price": breakout_price,
            "entry_condition": entry_condition,
        },
        "post_buy": {
            "tp1": tp1,
            "tp2": tp2,
            "stop_loss": stop_loss,
            "trailing_rule": trailing_rule,
            "time_stop_days": 5,
            "sell_triggers": list(trade_plan.get("sell_triggers") or []),
        },
    }


def build_decision_dataset(recs_payload: dict[str, Any]) -> dict[str, Any]:
    """将推荐结果包装成标准决策数据集（含三阶段建议与汇总统计）。"""
    market = recs_payload.get("market") or {}
    items = recs_payload.get("list") or []
    phase = str(market.get("phase") or "repair")

    rows: list[dict[str, Any]] = []
    gate_counts = {"准入关注": 0, "仅低吸观察": 0, "剔除回避": 0}

    for it in items:
        stages = build_three_stage_plan(it, market)
        gs = stages["pre_buy"]["gate_status"]
        gate_counts[gs] = gate_counts.get(gs, 0) + 1

        quote = it.get("quote") or {}
        lhb = it.get("lhb") or {}
        tech = it.get("tech") or {}
        chip = tech.get("chip_distribution") or {}
        best = it.get("best_strategy") or {}
        intel = it.get("stock_intel") or {}

        rows.append({
            "code": it.get("code", ""),
            "name": it.get("name", ""),
            "score": it.get("score", 0),
            "action": it.get("action", ""),
            "sources": it.get("sources") or [],
            "price": quote.get("price", 0),
            "pct": quote.get("pct", 0),
            "vol_ratio": quote.get("vol_ratio", 0),
            "turnover": quote.get("turnover", 0),
            "industry": intel.get("industry") or it.get("sector_name") or "",
            "lhb_net_yi": lhb.get("net_buy_yi", 0),
            "avg_cost": chip.get("avg_cost", 0),
            "profit_ratio": chip.get("profit_ratio", 0),
            "concentration_90": chip.get("concentration_90", 0),
            "trend_label": tech.get("trend_label", ""),
            "best_strategy": best.get("strategy", ""),
            "best_win_rate": best.get("win_rate", 0),
            "best_sharpe": best.get("sharpe", 0),
            "reasons": it.get("reasons") or [],
            "risk_tags": it.get("risk_tags") or [],
            **stages,
        })

    return {
        "date": recs_payload.get("date", ""),
        "updated_at": recs_payload.get("updated_at", ""),
        "market": market,
        "dynamic_themes": recs_payload.get("dynamic_themes") or [],
        "month_themes": recs_payload.get("month_themes") or [],
        "suggested_total_position_pct": _regime_position_cap(phase) * 2 if phase in ("rally", "ignite") else _regime_position_cap(phase),
        "gate_counts": gate_counts,
        "count": len(rows),
        "records": rows,
    }


def export_dataset_csv(dataset: dict[str, Any]) -> str:
    """导出带 UTF-8 BOM 的 CSV 文本（兼容 Excel 直接打开）。"""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "代码", "名称", "综合评分", "所属行业", "现价", "涨幅%", "量比", "换手%",
        "主力性质", "龙虎榜净买(亿)", "筹码结构", "平均成本", "获利盘%", "90%集中度%",
        "买前准入", "建议仓位%", "低吸买点区间", "突破确认价",
        "止盈目标1", "止盈目标2", "硬止损价", "时间止损(天)",
        "最佳策略", "策略胜率%", "夏普比率", "风险标记", "盘中介入条件",
    ])
    for r in dataset.get("records") or []:
        pre = r.get("pre_buy") or {}
        inb = r.get("in_buy") or {}
        post = r.get("post_buy") or {}
        bz = inb.get("low_buy_zone") or [0, 0]
        bz_str = f"{bz[0]}~{bz[1]}" if len(bz) >= 2 and bz[0] else ""
        writer.writerow([
            r.get("code", ""),
            r.get("name", ""),
            r.get("score", 0),
            r.get("industry", ""),
            r.get("price", 0),
            r.get("pct", 0),
            r.get("vol_ratio", 0),
            r.get("turnover", 0),
            r.get("main_force_type", ""),
            r.get("lhb_net_yi", 0),
            r.get("chip_structure", ""),
            r.get("avg_cost", 0),
            r.get("profit_ratio", 0),
            r.get("concentration_90", 0),
            pre.get("gate_status", ""),
            inb.get("position_pct", 0),
            bz_str,
            inb.get("breakout_price", 0),
            post.get("tp1", 0),
            post.get("tp2", 0),
            post.get("stop_loss", 0),
            post.get("time_stop_days", 5),
            r.get("best_strategy", ""),
            r.get("best_win_rate", 0),
            r.get("best_sharpe", 0),
            ";".join(r.get("risk_tags") or []),
            inb.get("entry_condition", ""),
        ])
    return "\ufeff" + buf.getvalue()


def export_dataset_json(dataset: dict[str, Any]) -> str:
    return json.dumps(dataset, ensure_ascii=False, indent=2)
