import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.observation import ViewLedger


class ViewLedgerIntegrity(unittest.TestCase):
    def test_invalid_limits_and_poses_are_rejected(self):
        for limit in (0, -1, True, 10001):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                ViewLedger(limit)
        ledger = ViewLedger()
        for pose in ([0, 0], [0, 0, float('nan')], [0, 0, 10**1000], [True, 0, 0]):
            with self.subTest(pose=pose), self.assertRaises(ValueError):
                ledger.add(pose, [1, 2, 3])
        self.assertEqual(ledger.summary()['views'], [])

    def test_stamps_are_real_distinct_positive_integers_and_ledger_is_bounded(self):
        ledger = ViewLedger(2)
        self.assertFalse(ledger.add([0, 0, 0], [True, -1, 0, 1, 1]))
        for i in range(3):
            self.assertTrue(ledger.add([i, 0, 0], [1, 2, 3]))
        summary = ledger.summary()
        self.assertEqual([row['pose'][0] for row in summary['views']], [1, 2])
        self.assertFalse(summary['complete_visual_coverage'])
        summary['views'][0]['pose'][0] = 999
        self.assertEqual(ledger.summary()['views'][0]['pose'][0], 1)


if __name__ == '__main__':
    unittest.main()
