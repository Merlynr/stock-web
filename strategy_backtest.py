"""Zero-dependency A-share T+1 strategy backtest engine & built-in strategies.

Uses only Python 3.10+ standard library.
Fixes the NiuCap end-of-data T+1 valuation bug by marking all held lots
(including T+1 locked lots bought on the final bar) to market at the final
close price rather than zeroing them out or overwriting nav[-1] with cash.
"""

from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

COMMISSION_RATE = 0.00025
STAMP_TAX_RATE = 0.0005
SLIPPAGE = 0.0005
LOT_SIZE = 100
MIN_BARS = 25

STRATEGIES: tuple[str, ...] = (
    "ma_cross",
    "macd",
    "rsi",
    "volume_breakout",
    "shrink_pullback",
    "ma_converge",
    "macd_divergence",
)


def limit_move(code: str) -> float:
    if code.startswith(("4", "8", "92")):
        return 0.295
    if code.startswith(("30", "68")):
        return 0.195
    return 0.095


def blocked_fill(bar, prev_close, code, *, buy):
    """Conservatively skip one-price limit boards and known zero-volume sessions."""
    if bar.get("volume") == 0 or bar["open"] <= 0:
        return True
    if prev_close <= 0 or abs(bar["high"] - bar["low"]) > 0.00001:
        return False
    move = bar["open"] / prev_close - 1.0
    return move >= limit_move(code) if buy else move <= -limit_move(code)


def risk_fill_price(open_price, high_price, low_price, stop, target):
    if stop > 0 and open_price <= stop:
        return open_price, "sl"
    if target > 0 and open_price >= target:
        return open_price, "tp"
    if stop > 0 and 0 < low_price <= stop:
        return stop, "sl"
    if target > 0 and high_price >= target:
        return target, "tp"
    return None, "none"


def _norm_code(raw: str) -> str:
    digits = re.sub(r"\D", "", str(raw or ""))
    return digits[-6:] if len(digits) >= 6 else ""


def _to_tencent_symbol(code: str) -> str:
    c = _norm_code(code)
    if not c:
        return ""
    if c.startswith(("6", "5", "9")):
        return "sh" + c
    if c.startswith(("4", "8")):
        return "bj" + c
    return "sz" + c


def _to_eastmoney_secid(code: str) -> str:
    c = _norm_code(code)
    if not c:
        return ""
    mkt = "1" if c.startswith(("6", "5", "9")) else "0"
    return f"{mkt}.{c}"


def _parse_kline_rows(rows: list[Any]) -> list[dict[str, Any]]:
    klines: list[dict[str, Any]] = []
    for row in rows:
        if isinstance(row, str):
            row = row.split(",")
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        try:
            klines.append(
                {
                    "date": str(row[0]),
                    "open": float(row[1]),
                    "close": float(row[2]),
                    "high": float(row[3]),
                    "low": float(row[4]),
                    "volume": float(row[5]),
                }
            )
        except (TypeError, ValueError):
            continue
    return klines


def _http_get_json(url: str, headers: dict[str, str], timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    return json.loads(raw)


def _fetch_tencent_kline(symbol: str, n_days: int, timeout: float, adjusted: bool = True) -> list[dict[str, Any]]:
    route = "fqkline/get" if adjusted else "kline/kline"
    suffix = ",qfq" if adjusted else ""
    url = (
        f"https://web.ifzq.gtimg.cn/appstock/app/{route}"
        f"?param={symbol},day,,,{n_days}{suffix}"
    )
    payload = _http_get_json(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            "Referer": "https://gu.qq.com/",
        },
        timeout=timeout,
    )
    data = payload.get("data") or {}
    sym_data = data.get(symbol) or {}
    rows = (sym_data.get("qfqday") if adjusted else None) or sym_data.get("day") or []
    return _parse_kline_rows(rows)


def _fetch_eastmoney_kline(secid: str, n_days: int, timeout: float, adjusted: bool = True) -> list[dict[str, Any]]:
    url = (
        f"https://push2his.eastmoney.com/api/qt/stock/kline/get"
        f"?secid={secid}&fields1=f1,f2,f3,f4,f5,f6"
        f"&fields2=f51,f52,f53,f54,f55,f56&klt=101&fqt={int(adjusted)}&end=20500101&lmt={n_days}"
    )
    payload = _http_get_json(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            "Referer": "https://quote.eastmoney.com/",
        },
        timeout=timeout,
    )
    data = payload.get("data") or {}
    rows = data.get("klines") or []
    return _parse_kline_rows(rows)


def fetch_kline(code: str, days: int = 130, timeout: float = 10.0, *, adjusted: bool = True) -> list[dict[str, Any]]:
    """Fetch forward-adjusted (qfq) daily K-lines with Tencent primary and Eastmoney fallback.

    Supports 6-digit A-share codes (e.g. '600519', '000001', '300750') as well
    as prefixed symbols (e.g. 'sh600519', '000001.SZ').
    """
    symbol = _to_tencent_symbol(code)
    secid = _to_eastmoney_secid(code)
    if not symbol:
        return []
    n_days = max(1, int(days))

    last_exc: Exception | None = None
    for fetcher, arg in ((_fetch_tencent_kline, symbol), (_fetch_eastmoney_kline, secid)):
        if not arg:
            continue
        try:
            klines = fetcher(arg, n_days, timeout) if adjusted else fetcher(arg, n_days, timeout, adjusted=False)
            if klines:
                return klines
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, ValueError) as exc:
            last_exc = exc

    if last_exc is not None:
        raise RuntimeError(f"Failed to fetch kline for {symbol}: {last_exc}") from last_exc
    return []


@dataclass
class Lot:
    """Represents a single purchased lot subject to A-share T+1 lock."""

    shares: int
    buy_price: float
    buy_cost: float
    buy_date: str
    buy_idx: int
    sellable_from: int
    pending_stop: bool = False


class Portfolio:
    """A-share T+1 FIFO lot-based portfolio."""

    def __init__(self, init_cash: float = 1_000_000.0) -> None:
        self.init_cash = float(init_cash)
        self.cash = float(init_cash)
        self.lots: list[Lot] = []
        self.closed_trades: list[dict[str, Any]] = []

    @property
    def total_shares(self) -> int:
        return sum(lot.shares for lot in self.lots)

    def buy(self, day_idx: int, date_str: str, close_price: float) -> int:
        """Buy maximum affordable 100-share lots at close * (1 + SLIPPAGE)."""
        if close_price <= 0 or self.cash <= 0:
            return 0
        exec_price = close_price * (1.0 + SLIPPAGE)
        cost_per_lot = LOT_SIZE * exec_price * (1.0 + COMMISSION_RATE)
        if cost_per_lot <= 0:
            return 0
        num_lots = int(self.cash // cost_per_lot)
        if num_lots <= 0:
            return 0
        shares = num_lots * LOT_SIZE
        total_cost = shares * exec_price * (1.0 + COMMISSION_RATE)
        if total_cost > self.cash:
            return 0
        self.cash -= total_cost
        self.lots.append(
            Lot(
                shares=shares,
                buy_price=exec_price,
                buy_cost=total_cost,
                buy_date=date_str,
                buy_idx=day_idx,
                sellable_from=day_idx + 1,
            )
        )
        return shares

    def sell_all_sellable(self, day_idx: int, date_str: str, close_price: float) -> int:
        """Sell all T+1 unlocked lots in FIFO order at close * (1 - SLIPPAGE)."""
        if close_price <= 0 or not self.lots:
            return 0
        exec_price = close_price * (1.0 - SLIPPAGE)
        remaining_lots: list[Lot] = []
        sold_total = 0

        for lot in self.lots:
            if day_idx < lot.sellable_from:
                # T+1 locked: cannot sell on the same day it was bought.
                remaining_lots.append(lot)
                continue

            gross = lot.shares * exec_price
            commission = gross * COMMISSION_RATE
            stamp_tax = gross * STAMP_TAX_RATE
            net_proceeds = gross - commission - stamp_tax
            self.cash += net_proceeds

            pnl = net_proceeds - lot.buy_cost
            ret_pct = (pnl / lot.buy_cost * 100.0) if lot.buy_cost > 0 else 0.0
            self.closed_trades.append(
                {
                    "buy_date": lot.buy_date,
                    "sell_date": date_str,
                    "shares": lot.shares,
                    "buy_price": round(lot.buy_price, 4),
                    "sell_price": round(exec_price, 4),
                    "pnl": round(pnl, 2),
                    "return_pct": round(ret_pct, 2),
                }
            )
            sold_total += lot.shares

        self.lots = remaining_lots
        return sold_total

    def market_value(self, mark_price: float) -> float:
        """Total equity including cash and all held lots (unlocked + T+1 locked)."""
        if mark_price <= 0:
            return self.cash
        return self.cash + self.total_shares * mark_price

    def sell_if_risk_triggered(
        self,
        day_idx: int,
        date_str: str,
        open_price: float,
        high_price: float,
        low_price: float,
        close_price: float,
        take_profit: float = 0.06,
        stop_loss: float = 0.04,
        max_hold_days: int = 5,
        *,
        can_sell: bool = True,
    ) -> int:
        """Apply short-term take-profit (+6%), stop-loss (-4%), and time-stop (5d) on T+1 unlocked lots."""
        if close_price <= 0 or not self.lots:
            return 0
        remaining_lots: list[Lot] = []
        sold_total = 0

        for lot in self.lots:
            if day_idx < lot.sellable_from:
                remaining_lots.append(lot)
                continue

            tp_target = lot.buy_price * (1.0 + take_profit)
            sl_target = lot.buy_price * (1.0 - stop_loss)
            fill_price = None
            fill_price, hit = risk_fill_price(open_price, high_price, low_price, sl_target, tp_target)
            if not can_sell:
                lot.pending_stop |= hit == "sl"
                remaining_lots.append(lot)
                continue
            if lot.pending_stop:
                fill_price = open_price
            if fill_price is None and (day_idx - lot.buy_idx) >= max_hold_days:
                fill_price = close_price

            if fill_price is None:
                remaining_lots.append(lot)
                continue

            exec_price = fill_price * (1.0 - SLIPPAGE)
            gross = lot.shares * exec_price
            commission = gross * COMMISSION_RATE
            stamp_tax = gross * STAMP_TAX_RATE
            net_proceeds = gross - commission - stamp_tax
            self.cash += net_proceeds

            pnl = net_proceeds - lot.buy_cost
            ret_pct = (pnl / lot.buy_cost * 100.0) if lot.buy_cost > 0 else 0.0
            self.closed_trades.append(
                {
                    "buy_date": lot.buy_date,
                    "sell_date": date_str,
                    "shares": lot.shares,
                    "buy_price": round(lot.buy_price, 4),
                    "sell_price": round(exec_price, 4),
                    "pnl": round(pnl, 2),
                    "return_pct": round(ret_pct, 2),
                }
            )
            sold_total += lot.shares

        self.lots = remaining_lots
        return sold_total


def _sma(values: list[float], period: int) -> list[float | None]:
    n = len(values)
    out: list[float | None] = [None] * n
    if period <= 0 or n < period:
        return out
    window_sum = sum(values[:period])
    out[period - 1] = window_sum / period
    for i in range(period, n):
        window_sum += values[i] - values[i - period]
        out[i] = window_sum / period
    return out


def _ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    alpha = 2.0 / (period + 1.0)
    out = [values[0]]
    for i in range(1, len(values)):
        out.append(alpha * values[i] + (1.0 - alpha) * out[-1])
    return out


def _rsi(closes: list[float], period: int = 14) -> list[float | None]:
    n = len(closes)
    out: list[float | None] = [None] * n
    if n <= period:
        return out

    gains: list[float] = [0.0] * n
    losses: list[float] = [0.0] * n
    for i in range(1, n):
        diff = closes[i] - closes[i - 1]
        if diff > 0:
            gains[i] = diff
        else:
            losses[i] = -diff

    avg_gain = sum(gains[1 : period + 1]) / period
    avg_loss = sum(losses[1 : period + 1]) / period

    def _calc(ag: float, al: float) -> float:
        if al == 0.0:
            return 100.0 if ag > 0.0 else 50.0
        rs = ag / al
        return 100.0 - 100.0 / (1.0 + rs)

    out[period] = _calc(avg_gain, avg_loss)
    for i in range(period + 1, n):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        out[i] = _calc(avg_gain, avg_loss)
    return out


def _generate_signals(
    bars: list[dict[str, float | str]],
    strategy_name: str,
) -> list[str]:
    """Return per-bar signal in {'buy', 'sell', 'hold'}."""
    n = len(bars)
    signals = ["hold"] * n
    closes = [float(b["close"]) for b in bars]
    highs = [float(b["high"]) for b in bars]
    volumes = [float(b["volume"]) for b in bars]

    if strategy_name == "ma_cross":
        ma5 = _sma(closes, 5)
        ma20 = _sma(closes, 20)
        for i in range(20, n):
            if ma5[i - 1] is None or ma20[i - 1] is None or ma5[i] is None or ma20[i] is None:
                continue
            if ma5[i - 1] <= ma20[i - 1] and ma5[i] > ma20[i]:
                signals[i] = "buy"
            elif ma5[i - 1] >= ma20[i - 1] and ma5[i] < ma20[i]:
                signals[i] = "sell"

    elif strategy_name == "macd":
        ema12 = _ema(closes, 12)
        ema26 = _ema(closes, 26)
        dif = [ema12[i] - ema26[i] for i in range(n)]
        dea = _ema(dif, 9)
        for i in range(26, n):
            if dif[i - 1] <= dea[i - 1] and dif[i] > dea[i]:
                signals[i] = "buy"
            elif dif[i - 1] >= dea[i - 1] and dif[i] < dea[i]:
                signals[i] = "sell"

    elif strategy_name == "rsi":
        rsi14 = _rsi(closes, 14)
        for i in range(15, n):
            prev_r = rsi14[i - 1]
            curr_r = rsi14[i]
            if prev_r is None or curr_r is None:
                continue
            if prev_r <= 30.0 and curr_r > 30.0:
                signals[i] = "buy"
            elif prev_r >= 70.0 and curr_r < 70.0:
                signals[i] = "sell"

    elif strategy_name == "volume_breakout":
        ma10 = _sma(closes, 10)
        for i in range(20, n):
            high_20 = max(highs[i - 20 : i])
            avg_vol_20 = sum(volumes[i - 20 : i]) / 20.0
            if avg_vol_20 > 0 and closes[i] > high_20 and volumes[i] > 1.5 * avg_vol_20:
                signals[i] = "buy"
            elif ma10[i] is not None and closes[i] < ma10[i]:
                signals[i] = "sell"

    elif strategy_name == "shrink_pullback":
        # 强势股缩量回调低吸：MA20之上 + 近10日曾出现>=4.5%放量阳线 + 缩量回踩MA10附近企稳
        ma10 = _sma(closes, 10)
        ma20 = _sma(closes, 20)
        lows = [float(b["low"]) for b in bars]
        opens = [float(b["open"]) for b in bars]
        for i in range(20, n):
            if ma10[i] is None or ma20[i] is None:
                continue
            avg_vol_20 = sum(volumes[i - 20 : i]) / 20.0
            has_strong_day = any(
                closes[j - 1] > 0 and (closes[j] / closes[j - 1] - 1.0) >= 0.045
                for j in range(max(1, i - 10), i)
            )
            is_shrink = avg_vol_20 > 0 and volumes[i] < 0.75 * avg_vol_20
            near_ma10 = lows[i] <= ma10[i] * 1.015 and closes[i] >= ma20[i] and closes[i] >= opens[i]
            if closes[i] > ma20[i] and has_strong_day and is_shrink and near_ma10:
                signals[i] = "buy"
            elif closes[i] < ma20[i]:
                signals[i] = "sell"

    elif strategy_name == "ma_converge":
        # 均线粘合 + 放量突破：前一日MA5/10/20极度收敛(<2.5%)，当日放量突破三线之上
        ma5 = _sma(closes, 5)
        ma10 = _sma(closes, 10)
        ma20 = _sma(closes, 20)
        opens = [float(b["open"]) for b in bars]
        for i in range(21, n):
            if None in (ma5[i - 1], ma10[i - 1], ma20[i - 1], ma5[i], ma10[i], ma20[i]):
                continue
            prev_vals = (ma5[i - 1], ma10[i - 1], ma20[i - 1])
            p_min, p_max = min(prev_vals), max(prev_vals)
            converged = p_min > 0 and (p_max - p_min) / p_min < 0.025
            avg_vol_20 = sum(volumes[i - 20 : i]) / 20.0
            top_ma = max(ma5[i], ma10[i], ma20[i])
            breakout = avg_vol_20 > 0 and closes[i] > top_ma and closes[i] > opens[i] and volumes[i] > 1.3 * avg_vol_20
            if converged and breakout:
                signals[i] = "buy"
            elif closes[i] < ma10[i]:
                signals[i] = "sell"

    elif strategy_name == "macd_divergence":
        # MACD 底背离：近10日价格创新低(<前15日低点)，但DIF低点抬高且DIF金叉/拐头
        ema12 = _ema(closes, 12)
        ema26 = _ema(closes, 26)
        dif = [ema12[i] - ema26[i] for i in range(n)]
        dea = _ema(dif, 9)
        lows = [float(b["low"]) for b in bars]
        for i in range(26, n):
            recent_low = min(lows[i - 9 : i + 1])
            prev_low = min(lows[i - 24 : i - 9])
            recent_dif_low = min(dif[i - 9 : i + 1])
            prev_dif_low = min(dif[i - 24 : i - 9])
            diverged = recent_low < prev_low and recent_dif_low > prev_dif_low
            turn_up = dif[i] > dif[i - 1] and dif[i - 1] <= dea[i - 1] and dif[i] > dea[i]
            if diverged and turn_up:
                signals[i] = "buy"
            elif dif[i - 1] >= dea[i - 1] and dif[i] < dea[i]:
                signals[i] = "sell"

    else:
        raise ValueError(f"Unknown strategy: {strategy_name}")

    return signals


def _normalize_klines(klines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for k in klines or []:
        if not isinstance(k, dict):
            continue
        try:
            close = float(k.get("close", 0.0) or 0.0)
            open_p = float(k.get("open", close) or close)
            high = float(k.get("high", close) or close)
            low = float(k.get("low", close) or close)
            volume = float(k.get("volume", 0.0) or 0.0)
            date_str = str(k.get("date", ""))
        except (TypeError, ValueError):
            continue
        normalized.append(
            {
                "date": date_str,
                "open": open_p,
                "close": close,
                "high": high,
                "low": low,
                "volume": volume,
            }
        )
    return normalized


def _compute_max_drawdown(nav: list[float]) -> float:
    if not nav:
        return 0.0
    peak = nav[0]
    max_dd = 0.0
    for val in nav:
        if val > peak:
            peak = val
        if peak > 0:
            dd = (peak - val) / peak * 100.0
            if dd > max_dd:
                max_dd = dd
    return round(max_dd, 2)


def _compute_sharpe(nav: list[float]) -> float:
    if len(nav) < 2:
        return 0.0
    daily_rets: list[float] = []
    for i in range(1, len(nav)):
        prev = nav[i - 1]
        if prev > 0:
            daily_rets.append((nav[i] - prev) / prev)
        else:
            daily_rets.append(0.0)
    if len(daily_rets) < 2:
        return 0.0
    mean_r = sum(daily_rets) / len(daily_rets)
    var_r = sum((r - mean_r) ** 2 for r in daily_rets) / (len(daily_rets) - 1)
    std_r = math.sqrt(var_r)
    if std_r <= 1e-12:
        return 0.0
    return round(mean_r / std_r * math.sqrt(252.0), 2)


def run_backtest(
    klines: list[dict[str, Any]],
    strategy_name: str = "ma_cross",
    init_cash: float = 1_000_000.0,
    short_risk: bool = False,
    *,
    code: str = "",
    evaluate_from: int = 0,
) -> dict[str, Any]:
    """Run a pure T+1 A-share backtest on daily K-lines.

    Returns:
        {
            "strategy": str,
            "start_date": str,
            "end_date": str,
            "trading_days": int,
            "total_return": float,      # %
            "benchmark_return": float,  # %
            "max_drawdown": float,      # %
            "win_rate": float,          # %
            "trades": int,
            "pl_ratio": float,
            "sharpe": float,
            "recent_trades": list[dict],
        }
    """
    if strategy_name not in STRATEGIES:
        raise ValueError(f"Unknown strategy: {strategy_name}. Supported: {STRATEGIES}")

    bars = _normalize_klines(klines)
    n = len(bars)

    if n == 0:
        return {
            "strategy": strategy_name,
            "start_date": "",
            "end_date": "",
            "trading_days": 0,
            "total_return": 0.0,
            "benchmark_return": 0.0,
            "max_drawdown": 0.0,
            "win_rate": 0.0,
            "trades": 0,
            "pl_ratio": 0.0,
            "sharpe": 0.0,
            "recent_trades": [],
        }

    evaluate_from = min(max(evaluate_from, 0), n - 1)
    start_date = bars[evaluate_from]["date"]
    end_date = bars[-1]["date"]
    first_close = bars[evaluate_from]["close"]
    last_close = bars[-1]["close"]
    benchmark_return = (
        round((last_close / first_close - 1.0) * 100.0, 2)
        if first_close > 0 and last_close > 0
        else 0.0
    )

    if n < MIN_BARS or init_cash <= 0:
        return {
            "strategy": strategy_name,
            "start_date": start_date,
            "end_date": end_date,
            "trading_days": n - evaluate_from,
            "total_return": 0.0,
            "benchmark_return": benchmark_return,
            "max_drawdown": 0.0,
            "win_rate": 0.0,
            "trades": 0,
            "pl_ratio": 0.0,
            "sharpe": 0.0,
            "recent_trades": [],
        }

    signals = _generate_signals(bars, strategy_name)
    portfolio = Portfolio(init_cash=init_cash)
    nav: list[float] = []
    last_valid_close = first_close if first_close > 0 else 0.0

    pending_sell = False
    for i in range(evaluate_from, n):
        bar = bars[i]
        close = bar["close"]
        date_str = bar["date"]
        if close > 0:
            last_valid_close = close
            prev_close = bars[i - 1]["close"] if i else 0.0
            signal = signals[i - 1] if i else "hold"
            pending_sell = pending_sell or (signal == "sell" and portfolio.total_shares > 0)
            can_sell = not blocked_fill(bar, prev_close, code, buy=False)
            if pending_sell and can_sell:
                portfolio.sell_all_sellable(i, date_str, bar["open"])
                pending_sell = portfolio.total_shares > 0
            if short_risk and bar["volume"] > 0 and bar["open"] > 0:
                portfolio.sell_if_risk_triggered(
                    i,
                    date_str,
                    bar["open"],
                    bar["high"],
                    bar["low"],
                    close,
                    can_sell=can_sell,
                )
            if signal == "buy" and not pending_sell and not blocked_fill(bar, prev_close, code, buy=True):
                portfolio.buy(i, date_str, bar["open"])

        # Mark-to-market ALL held lots (including T+1 locked lots) at current/last valid close.
        # At end_of_data (i == n - 1), locked lots are marked at final close rather than zeroed out.
        mark_price = close if close > 0 else last_valid_close
        nav.append(portfolio.market_value(mark_price))

    final_equity = nav[-1]
    total_return = round((final_equity / init_cash - 1.0) * 100.0, 2)
    max_drawdown = _compute_max_drawdown(nav)
    sharpe = _compute_sharpe(nav)

    closed = portfolio.closed_trades
    num_trades = len(closed)
    wins = [t["pnl"] for t in closed if t["pnl"] > 0]
    losses = [abs(t["pnl"]) for t in closed if t["pnl"] < 0]
    win_rate = round(len(wins) / num_trades * 100.0, 2) if num_trades > 0 else 0.0

    if wins and losses:
        avg_win = sum(wins) / len(wins)
        avg_loss = sum(losses) / len(losses)
        pl_ratio = round(avg_win / avg_loss, 2) if avg_loss > 0 else 0.0
    else:
        pl_ratio = 0.0

    return {
        "strategy": strategy_name,
        "start_date": start_date,
        "end_date": end_date,
        "trading_days": n - evaluate_from,
        "total_return": total_return,
        "benchmark_return": benchmark_return,
        "max_drawdown": max_drawdown,
        "win_rate": win_rate,
        "trades": num_trades,
        "pl_ratio": pl_ratio,
        "sharpe": sharpe,
        "recent_trades": closed[-10:],
    }
