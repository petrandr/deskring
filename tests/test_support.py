import os
import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
from phonedesk.support import CALLS, DAYS, SECONDS, Talks, counted, is_time  # noqa: E402

NOW = datetime(2026, 12, 24, 12)


def call(state, path="/1"):
    return SimpleNamespace(path=path, state=state)


class SupportTest(unittest.TestCase):
    def test_only_real_conversations_count(self):
        def talk(*states, seconds):
            talks = Talks()
            for state in states:
                talks.ended([call(state)], 100)
            return talks.ended([], 100 + seconds)
        self.assertEqual(talk("incoming", seconds=99), 0)
        self.assertEqual(talk("dialing", "alerting", seconds=99), 0)
        self.assertEqual(talk("incoming", "active", seconds=SECONDS - 1), 0)
        self.assertEqual(talk("incoming", "active", seconds=SECONDS), 1)
        self.assertEqual(talk("dialing", "active", "held", seconds=SECONDS), 1)

    def test_each_call_counts_once(self):
        talks = Talks()
        talks.ended([call("active")], 0)
        self.assertEqual(talks.ended([call("held"), call("active", "/2")], 50), 0)
        self.assertEqual(talks.ended([call("active")], 60), 0)  # the second one was short
        self.assertEqual(talks.ended([], 70), 1)
        self.assertEqual(talks.ended([], 99), 0)

    def test_asks_after_enough_calls_and_days(self):
        self.assertFalse(is_time({}, NOW))
        kept = counted({}, 1, NOW)
        kept = counted(kept, CALLS - 2, NOW + timedelta(days=DAYS))
        self.assertFalse(is_time(kept, NOW + timedelta(days=DAYS)))
        kept = counted(kept, 1, NOW + timedelta(days=DAYS))
        self.assertFalse(is_time(kept, NOW + timedelta(days=DAYS, seconds=-1)))
        self.assertTrue(is_time(kept, NOW + timedelta(days=DAYS)))
        self.assertFalse(is_time({"done": True}, NOW))


if __name__ == "__main__":
    unittest.main()
