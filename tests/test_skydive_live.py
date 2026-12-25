"""Unit tests for Skydive Live companion parsing & safety."""
import unittest

from skydive_live import parse_action_json
from voice_trigger import strip_wake_phrase


class TestSkydiveLive(unittest.TestCase):
    def test_parses_plain_json_action(self):
        obj = parse_action_json('{"action":"guide_point","args":{"x":100,"y":200,"label":"Click"},"say":"Look here"}')
        self.assertEqual(obj["action"], "guide_point")
        self.assertEqual(obj["args"]["x"], 100)

    def test_parses_fenced_json_action(self):
        raw = '```json\n{"action":"done","args":{"summary":"All set"},"say":"Done"}\n```'
        obj = parse_action_json(raw)
        self.assertEqual(obj["action"], "done")
        self.assertEqual(obj["args"]["summary"], "All set")

    def test_falls_back_to_done_on_plain_text(self):
        obj = parse_action_json("I finished checking the page.")
        self.assertEqual(obj["action"], "done")
        self.assertIn("finished checking", obj["say"])

    def test_wake_phrase_stripping(self):
        self.assertEqual(strip_wake_phrase("Hey Sky, open YouTube", "hey sky"), "open YouTube")
        self.assertIsNone(strip_wake_phrase("normal chat with friend", "hey sky"))
        self.assertEqual(strip_wake_phrase("open Brave", ""), "open Brave")


if __name__ == "__main__":
    unittest.main()
