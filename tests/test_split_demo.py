import tempfile
import unittest
from pathlib import Path

from reviewguard.demo import split_order_exercise


class SplitOrderDemoTests(unittest.TestCase):
    def test_split_order_demo_runs_interleaved_fulfillment_correction_and_publication(self):
        with tempfile.TemporaryDirectory() as folder:
            result = split_order_exercise(Path(folder) / "desk")
        self.assertEqual(result["order"], "order-combo")
        # 初始只有讲解已核 + 手作普通意见两条；最终多出完成后的手作已核评价。
        self.assertEqual(result["initial_reviews"], 2)
        self.assertEqual(result["final_reviews"], 3)
        # 两条已核（权重 4+4）加一条未核普通意见（权重 1）。
        self.assertEqual(result["final_weight"], 9)
        self.assertNotEqual(result["first_release"], result["final_release"])


if __name__ == "__main__":
    unittest.main()
