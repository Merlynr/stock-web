"""Unit tests for strategy_backtest.py."""

from __future__ import annotations

import io
import json
import math
import unittest
from unittest.mock import patch

import strategy_backtest as sb


def _make_bar(idx: int, close: float, high: float | None = None, low: float | None = None, volume: float = 1000.0) -> dict:
    h = close if high is None else high
    l = close if low is None else low
    return {
        "date": f"2026-01-{idx + 1:02d}" if idx < 31 else f"2026-02-{idx - 30:02d}",
        "open": close,
        "close": close,
        "high": h,
        "low": l,
        "volume": volume,
    }


class TestPortfolioTPlusOne(unittest.TestCase):
    def test_same_day_sell_prevented_and_next_day_allowed(self) -> None:
        p = sb.Portfolio(init_cash=100_000.0)
        bought = p.buy(day_idx=0, date_str="2026-01-01", close_price=10.0)
        self.assertGreater(bought, 0)
        self.assertEqual(bought % 100, 0)
        self.assertEqual(len(p.lots), 1)
        self.assertEqual(p.lots[0].sellable_from, 1)

        # Same-day sell must be blocked
        sold_same_day = p.sell_all_sellable(day_idx=0, date_str="2026-01-01", close_price=11.0)
        self.assertEqual(sold_same_day, 0)
        self.assertEqual(p.total_shares, bought)
        self.assertEqual(len(p.closed_trades), 0)

        # Next-day sell must succeed
        sold_next_day = p.sell_all_sellable(day_idx=1, date_str="2026-01-02", close_price=11.0)
        self.assertEqual(sold_next_day, bought)
        self.assertEqual(p.total_shares, 0)
        self.assertEqual(len(p.closed_trades), 1)
        self.assertGreater(p.closed_trades[0]["pnl"], 0)

    def test_fifo_partial_t_plus_one_lock(self) -> None:
        p = sb.Portfolio(init_cash=20_000.0)
        # Buy 100 shares on day 0 (~1000 cost)
        s0 = p.buy(day_idx=0, date_str="2026-01-01", close_price=10.0)
        self.assertGreater(s0, 0)

        # Simulate extra cash deposit or smaller initial buy: test two lots directly
        p2 = sb.Portfolio(init_cash=100_000.0)
        p2.lots.append(sb.Lot(shares=200, buy_price=10.0, buy_cost=2000.5, buy_date="2026-01-01", buy_idx=0, sellable_from=1))
        p2.lots.append(sb.Lot(shares=300, buy_price=10.5, buy_cost=3150.8, buy_date="2026-01-02", buy_idx=1, sellable_from=2))

        sold = p2.sell_all_sellable(day_idx=1, date_str="2026-01-02", close_price=11.0)
        self.assertEqual(sold, 200)
        self.assertEqual(p2.total_shares, 300)
        self.assertEqual(p2.lots[0].buy_date, "2026-01-02")


class TestEndOfDataLockedLotValuation(unittest.TestCase):
    def test_end_of_data_locked_lot_does_not_spike_max_drawdown(self) -> None:
        # 29 flat bars at 10.0, then final bar (index 29) triggers volume_breakout buy.
        # On day 29, almost all cash is spent on shares that are T+1 locked (sellable_from=30 > 29).
        # NiuCap's bug zeroed out locked shares at end_of_data, causing max_drawdown ~99.97%.
        klines = [_make_bar(i, close=10.0, high=10.0, volume=1000.0) for i in range(29)]
        klines.append(_make_bar(29, close=11.0, high=11.0, volume=5000.0))

        res = sb.run_backtest(klines, strategy_name="volume_breakout", init_cash=1_000_000.0)
        self.assertEqual(res["trading_days"], 30)
        self.assertLess(res["max_drawdown"], 2.0)
        self.assertGreater(res["total_return"], -1.0)
        self.assertFalse(math.isnan(res["max_drawdown"]))


class TestStrategies(unittest.TestCase):
    def test_ma_cross_strategy(self) -> None:
        # Downtrend then strong uptrend then downtrend to trigger golden & death cross
        prices = [20.0 - i * 0.2 for i in range(25)] + [15.0 + i * 0.8 for i in range(20)] + [30.0 - i * 0.9 for i in range(20)]
        klines = [_make_bar(i, p) for i, p in enumerate(prices)]
        res = sb.run_backtest(klines, strategy_name="ma_cross")
        self.assertEqual(res["strategy"], "ma_cross")
        self.assertEqual(res["trading_days"], len(klines))
        self.assertGreaterEqual(res["trades"], 1)
        self.assertLessEqual(len(res["recent_trades"]), 10)

    def test_macd_strategy(self) -> None:
        # Oscillating wave to ensure DIF/DEA crosses after bar 26
        prices = [10.0 + 3.0 * math.sin(i / 4.0) for i in range(80)]
        klines = [_make_bar(i, p) for i, p in enumerate(prices)]
        res = sb.run_backtest(klines, strategy_name="macd")
        self.assertEqual(res["strategy"], "macd")
        self.assertGreaterEqual(res["trades"], 1)

    def test_rsi_strategy(self) -> None:
        # Sharp drop to push RSI14 < 30, then rebound > 30, then rally > 70, then drop < 70
        prices = (
            [20.0] * 5
            + [20.0 - i * 0.8 for i in range(1, 16)]   # drop -> RSI < 30
            + [8.0 + i * 0.9 for i in range(1, 20)]    # rally -> RSI crosses > 30 then > 70
            + [25.0 - i * 0.8 for i in range(1, 15)]   # drop -> RSI crosses < 70
        )
        klines = [_make_bar(i, p) for i, p in enumerate(prices)]
        res = sb.run_backtest(klines, strategy_name="rsi")
        self.assertEqual(res["strategy"], "rsi")
        self.assertGreaterEqual(res["trades"], 1)

    def test_volume_breakout_strategy(self) -> None:
        klines = [_make_bar(i, close=10.0, high=10.0, volume=1000.0) for i in range(25)]
        # Signal on bar 25, buy at the next opening.
        klines.append(_make_bar(25, close=12.0, high=12.0, volume=5000.0))
        klines.append(_make_bar(26, close=12.2, high=12.2, volume=1200.0))
        # Drop below MA10 at bar 27 to trigger sell
        klines.append(_make_bar(27, close=9.0, high=9.5, volume=1200.0))
        klines.append(_make_bar(28, close=9.2, high=9.5, low=9.1, volume=1200.0))
        res = sb.run_backtest(klines, strategy_name="volume_breakout")
        self.assertEqual(res["strategy"], "volume_breakout")
        self.assertEqual(res["trades"], 1)
        self.assertEqual(res["recent_trades"][0]["buy_date"], klines[26]["date"])
        self.assertEqual(res["recent_trades"][0]["sell_date"], klines[28]["date"])

    def test_unknown_strategy_raises(self) -> None:
        with self.assertRaises(ValueError):
            sb.run_backtest([], strategy_name="nonexistent")


class TestEdgeCasesAndFetch(unittest.TestCase):
    def test_empty_klines(self) -> None:
        res = sb.run_backtest([])
        self.assertEqual(res["trading_days"], 0)
        self.assertEqual(res["trades"], 0)
        self.assertEqual(res["total_return"], 0.0)
        self.assertEqual(res["max_drawdown"], 0.0)
        self.assertEqual(res["recent_trades"], [])

    def test_short_klines_under_25_bars(self) -> None:
        klines = [_make_bar(i, 10.0 + i * 0.1) for i in range(15)]
        res = sb.run_backtest(klines, strategy_name="ma_cross")
        self.assertEqual(res["trading_days"], 15)
        self.assertEqual(res["trades"], 0)
        self.assertEqual(res["total_return"], 0.0)
        self.assertGreater(res["benchmark_return"], 0.0)

    def test_zero_trades_flat_market(self) -> None:
        klines = [_make_bar(i, 10.0) for i in range(40)]
        res = sb.run_backtest(klines, strategy_name="ma_cross")
        self.assertEqual(res["trades"], 0)
        self.assertEqual(res["total_return"], 0.0)
        self.assertEqual(res["win_rate"], 0.0)
        self.assertEqual(res["pl_ratio"], 0.0)
        self.assertEqual(res["sharpe"], 0.0)

    def test_zero_price_no_crash(self) -> None:
        klines = [_make_bar(i, 0.0 if i % 5 == 0 else 10.0) for i in range(35)]
        res = sb.run_backtest(klines, strategy_name="ma_cross")
        self.assertEqual(res["trading_days"], 35)
        self.assertEqual(res["benchmark_return"], 0.0)

    def test_fetch_kline_parses_tencent_qfqday(self) -> None:
        sample = {
            "code": 0,
            "data": {
                "sh600519": {
                    "qfqday": [
                        ["2026-01-02", "1500.0", "1510.0", "1520.0", "1495.0", "25000"],
                        ["2026-01-03", "1510.0", "1525.0", "1530.0", "1505.0", "28000", {"fh": "0"}],
                    ]
                }
            },
        }
        fake_resp = io.BytesIO(json.dumps(sample).encode("utf-8"))
        with patch("urllib.request.urlopen") as mock_open:
            mock_open.return_value.__enter__.return_value = fake_resp
            klines = sb.fetch_kline("600519", days=2)

        self.assertEqual(len(klines), 2)
        self.assertEqual(klines[0]["date"], "2026-01-02")
        self.assertEqual(klines[1]["close"], 1525.0)
        self.assertEqual(sb._to_tencent_symbol("000001"), "sz000001")
        self.assertEqual(sb._to_tencent_symbol("600519"), "sh600519")
        self.assertEqual(sb._to_tencent_symbol("430047"), "bj430047")

    def test_fetch_kline_falls_back_to_eastmoney_on_501(self) -> None:
        import urllib.error

        em_sample = {
            "rc": 0,
            "data": {
                "code": "300604",
                "klines": [
                    "2026-01-02,40.0,41.5,42.0,39.8,15000",
                    "2026-01-03,41.5,42.8,43.1,41.0,18000",
                ],
            },
        }
        seen_urls: list[str] = []

        def fake_urlopen(req, timeout=10.0):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            seen_urls.append(url)
            if "gtimg.cn" in url:
                raise urllib.error.HTTPError(url, 501, "Not Implemented", {}, None)
            cm = unittest.mock.MagicMock()
            cm.__enter__.return_value = io.BytesIO(json.dumps(em_sample).encode("utf-8"))
            return cm

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            klines = sb.fetch_kline("300604", days=2)

        self.assertEqual(len(seen_urls), 2)
        self.assertIn("secid=0.300604", seen_urls[1])
        self.assertEqual(len(klines), 2)
        self.assertEqual(klines[0]["date"], "2026-01-02")
        self.assertEqual(klines[1]["close"], 42.8)
        self.assertEqual(sb._to_eastmoney_secid("600519"), "1.600519")
        self.assertEqual(sb._to_eastmoney_secid("300604"), "0.300604")

    def test_community_strategies_and_short_risk(self):
        bars = [
            _make_bar(i, 10 + (i % 7) * 0.4 + i * 0.05)
            for i in range(60)
        ]
        for strat in ("shrink_pullback", "ma_converge", "macd_divergence"):
            res = sb.run_backtest(bars, strategy_name=strat, short_risk=True)
            self.assertEqual(res["strategy"], strat)
            self.assertGreaterEqual(res["max_drawdown"], 0.0)
            self.assertLessEqual(res["max_drawdown"], 100.0)


if __name__ == "__main__":
    unittest.main()
