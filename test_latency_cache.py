from __future__ import annotations

import json
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import backend
import recommender


class TestLatencyCache(unittest.TestCase):
    def setUp(self) -> None:
        self.context = ExitStack()
        self.addCleanup(self.context.close)
        self.context.enter_context(patch.object(backend, "_CACHE", {}))
        self.context.enter_context(patch.object(recommender, "_LOCAL_CACHE", {}))

    def test_news_sources_run_together_and_limits_share_the_result(self) -> None:
        ready = Barrier(2, timeout=3)

        def fetch(source):
            ready.wait()
            return [{"content": f"{source} {index}", "ts_key": str(index)} for index in range(25)]

        with patch.object(backend, "fetch_sina_news", side_effect=lambda: fetch("sina")) as sina, \
             patch.object(backend, "fetch_ths_news", side_effect=lambda: fetch("ths")) as ths:
            self.assertEqual(len(backend.get_news(20)["list"]), 20)
            self.assertEqual(len(backend.get_news(40)["list"]), 40)
        sina.assert_called_once()
        ths.assert_called_once()

    def test_news_outage_preserves_old_data_and_does_not_retry_every_request(self) -> None:
        item = {"content": "Previous headline"}
        backend._CACHE["news:latest"] = (
            time.time() - backend.NEWS_CACHE_SECONDS - 1,
            {"list": [item], "updated_at": "12:30:00", "errors": {}, "stale": False},
        )
        with patch.object(backend, "fetch_sina_news", side_effect=TimeoutError) as sina, \
             patch.object(backend, "fetch_ths_news", side_effect=ConnectionResetError) as ths:
            result = backend.get_news()
            self.assertEqual(backend.get_news(), result)
        self.assertEqual(result["list"], [item])
        self.assertEqual(result["updated_at"], "12:30:00")
        self.assertTrue(result["stale"])
        self.assertEqual(set(result["errors"]), {"sina", "ths"})
        sina.assert_called_once()
        ths.assert_called_once()

    def test_kline_cache_is_shared_by_symbol_aliases_but_separates_periods(self) -> None:
        rows = [{"date": "2026-12-11", "close": 5}]
        with patch.object(backend.strategy_backtest, "fetch_kline", return_value=rows) as fetch:
            self.assertEqual(backend.get_cached_kline("sh600519"), rows)
            self.assertEqual(backend.get_cached_kline("600519"), rows)
            fetch.assert_called_once()
            self.assertEqual(backend.get_cached_kline("600519", days=90), rows)
            self.assertEqual(fetch.call_count, 2)

    def test_old_recommendations_survive_failure_and_retry_updates_the_snapshot(self) -> None:
        directory = self.context.enter_context(tempfile.TemporaryDirectory())
        path = Path(directory) / "recommendation_snapshot.json"
        date = recommender.datetime.now(recommender._CST).date().isoformat()
        old = {"date": date, "list": [{"code": "600519"}],
               "generated_ts": time.time() - recommender.RECS_CACHE_TTL - 1}
        latest = {**old, "generated_ts": time.time(), "list": [{"code": "000001"}]}
        path.write_text(json.dumps(old), encoding="utf-8")
        self.context.enter_context(patch.multiple(
            recommender, _RECS_SNAPSHOT_PATH=path, _RECS_SNAPSHOT_LOADED=False,
            _RECS_ACTIVE_DATE=None, _RECS_RETRY_AT={},
        ))
        with patch.object(recommender.threading, "Thread") as worker, \
             patch.object(recommender, "get_recommendations", side_effect=[RuntimeError("offline"), latest]):
            first = recommender.request_recommendations(date)
            self.assertEqual(first["list"], old["list"])
            self.assertTrue(first["refreshing"])
            recommender.request_recommendations(date)
            worker.assert_called_once()
            with self.assertLogs("recommender", level="ERROR"):
                recommender._refresh_recommendations(date, False)
            failed = recommender.request_recommendations(date)
            self.assertEqual(failed["list"], old["list"])
            self.assertGreater(failed["retry_after"], 0)
            worker.assert_called_once()
            recommender._RECS_RETRY_AT[date] = time.time() - 1
            recommender.request_recommendations(date)
            self.assertEqual(worker.call_count, 2)
            # In production get_recommendations updates the in-memory cache before persisting.
            recommender._cache_set(f"recs:{date}", latest)
            recommender._refresh_recommendations(date, False)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), latest)
            self.assertFalse(recommender.request_recommendations(date)["stale"])


if __name__ == "__main__":
    unittest.main()
