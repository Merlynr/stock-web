import unittest
from datetime import date, timedelta

from desktop_widget.life import Life


class GrowthTreeTests(unittest.TestCase):
    def test_career_activity_unlocks_real_theme_outfits(self):
        data = {"days": {}}
        life = Life(data)
        self.assertNotIn("程序员眼镜", life.unlocked_outfits())
        self.assertTrue(life.activity("code", 3000))
        self.assertIn("程序员眼镜", life.unlocked_outfits())
        self.assertNotIn("机械键盘", life.unlocked_outfits())
        life.visit(date.fromisoformat(life.today) + timedelta(days=1))
        life.activity("build", 9000)
        self.assertIn("机械键盘", life.unlocked_outfits())
        life.visit(date.fromisoformat(life.today) + timedelta(days=1))
        life.activity("study", 12000)
        self.assertEqual(data["career"], "备考公")
        self.assertIn("学者眼镜", life.unlocked_outfits())
        self.assertIn("备考路线", life.tree())
        self.assertIn("备考路线", life.tree())

    def test_affinity_breakdown_and_plan_streaks(self):
        data = {"days": {}}
        life = Life(data)
        life.row["minutes"] = 30
        life.row["pets"] = 3
        self.assertEqual(life.affinity_breakdown(), (7, 1, 3, 3))
        name = "每日复盘"
        today = date.fromisoformat(life.today)
        life.record("plan:" + name)
        life.visit(today + timedelta(days=1))
        life.record("plan:" + name)
        self.assertEqual(data["streaks"][name], 2)
        self.assertIn("每日复盘 2 天", life.tree())
