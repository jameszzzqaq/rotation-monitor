import json
import re
import runpy
import unittest
from contextlib import chdir
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd


generate_page = runpy.run_path(str(Path(__file__).resolve().parents[1] / ".github/workflows/generate_page.py"))["generate_page"]


class SnapshotTest(unittest.TestCase):
    def generate(self, dates, closes):
        cyb = pd.DataFrame({"date": dates, "close": closes, "open": closes})
        hldb = pd.DataFrame({"date": dates, "close": 100, "open": 100})
        with TemporaryDirectory() as directory, chdir(directory):
            generate_page(indices=(cyb, hldb))
            public = Path("public")
            raw = (public / "latest.json").read_text(encoding="utf-8")
            snapshot = json.loads(raw, parse_constant=self.fail)
            text = (public / "llms.txt").read_text(encoding="utf-8")
            version = (public / "version.txt").read_text(encoding="utf-8")
            html = (public / "index.html").read_text(encoding="utf-8")

        datetime.strptime(version, "%Y-%m-%d %H:%M")
        self.assertEqual(version, snapshot["updated"])
        self.assertIn(f"更新于 {version}", html)
        self.assertIn(f"生成时间：{version}（北京时间）", text)
        self.assertIn(f"最新行情日：{snapshot['asof']}", text)
        self.assertIn("https://invest.yygq.me/rotation/latest.json", text)
        self.assertIn("不构成投资建议", text)
        self.assertIn(snapshot["latest"]["signal"], html)
        self.assertIn(snapshot["latest"]["signal"], text)
        self.assertGreaterEqual(html.count("<svg "), 2)
        self.assertEqual(len(snapshot["recent_20d"]), 20)
        self.assertEqual(
            re.findall(r"^\| (\d{4}-\d{2}-\d{2}) \|", text, re.MULTILINE),
            dates[-10:].strftime("%Y-%m-%d").tolist(),
        )
        return snapshot

    def test_signal_before_execution(self):
        dates = pd.bdate_range("2025-01-01", "2025-08-29")
        closes = [32, 30, 28, 26, 24, 22, 19, 21]
        prices = [closes[d.month - 1] for d in dates]
        prices[-1] = 41
        snapshot = self.generate(dates, prices)
        self.assertEqual(set(snapshot), {
            "updated", "asof", "strategy", "latest", "backtest_baseline", "backtest_rsi", "recent_20d",
        })
        self.assertEqual(snapshot["asof"], "2025-08-29")
        self.assertEqual(snapshot["strategy"], {
            "name": "科技红利轮动策略", "cyb_code": "399006", "hldb_code": "H30269",
            "buy_threshold": 0.2, "sell_threshold": 0.4,
        })
        latest = snapshot["latest"]
        self.assertEqual(latest, {
            "date": "2025-08-29", "cyb_close": 41, "hldb_close": 100,
            "ratio": 0.41, "ratio_pct": 41, "signal": "买入红利低波", "current_position": "cyb",
            "dist_to_buy_pct": 21, "dist_to_sell_pct": -1,
            "cyb_chg_1d_pct": (41 / 21 - 1) * 100, "hldb_chg_1d_pct": 0,
        })
        self.assertEqual([row["date"] for row in snapshot["recent_20d"]], dates[-20:].strftime("%Y-%m-%d").tolist())
        last = snapshot["recent_20d"][-1]
        self.assertEqual(set(last), {"date", "cyb_close", "hldb_close", "ratio_pct", "position", "nav"})
        self.assertEqual(last["position"], latest["current_position"])
        self.assertAlmostEqual(last["nav"], 1_000_000 / 19 * 41)
        metrics = {"total_return_pct", "annual_return_pct", "max_drawdown_pct", "trade_count", "last_trade"}
        base = snapshot["backtest_baseline"]
        self.assertEqual(set(base), metrics | {"start_date"})
        self.assertEqual(base["start_date"], "2025-01-01")
        self.assertEqual(base["trade_count"], 1)
        self.assertEqual(base["last_trade"]["signal_date"], "2025-07-01")
        self.assertEqual(base["last_trade"]["date"], "2025-07-02")
        rsi = snapshot["backtest_rsi"]
        self.assertEqual(set(rsi), metrics | {
            "rsi_period", "rsi_oversold", "month_drop_threshold", "latest_prev_month_rsi", "latest_prev_month_drop_pct",
        })
        self.assertEqual(rsi["trade_count"], 2)
        self.assertEqual(rsi["last_trade"]["date"], "2025-08-04")
        self.assertEqual(rsi["latest_prev_month_rsi"], 0)
        self.assertAlmostEqual(rsi["latest_prev_month_drop_pct"], (19 / 22 - 1) * 100)

    def test_missing_monthly_history_and_no_trades(self):
        dates = pd.bdate_range("2025-01-01", periods=20)
        snapshot = self.generate(dates, [20, 40] * 10)
        for key in ("backtest_baseline", "backtest_rsi"):
            self.assertEqual(snapshot[key]["trade_count"], 0)
            self.assertIsNone(snapshot[key]["last_trade"])
        self.assertIsNone(snapshot["backtest_rsi"]["latest_prev_month_rsi"])
        self.assertIsNone(snapshot["backtest_rsi"]["latest_prev_month_drop_pct"])
        self.assertEqual(snapshot["latest"]["signal"], "维持持有红利低波")
