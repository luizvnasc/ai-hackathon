"""simple_yaml.py: the YAML subset metrics.yml is written in, read and written back the same."""
import unittest

from tests.unit._load import load_shared

yaml = load_shared("simple_yaml")


class ParseTest(unittest.TestCase):
    def test_nested_mappings_lists_and_scalars(self):
        text = """
# a comment
defaults:
  workspace: acme   # trailing comment
  labels:
    blocked: [blocked, "on hold", 'won''t do']
    stale:
      - stale
      - "idle #1"
  stale_days: 7
  ratio: 0.5
  flag: true
  nothing: null
projects:
  "gitlab:group/inv":
    last: 4
  plane:INV:
    unit: count
"""
        document = yaml.parse(text)
        self.assertEqual(document["defaults"]["workspace"], "acme")
        self.assertEqual(document["defaults"]["labels"]["blocked"], ["blocked", "on hold", "won't do"])
        self.assertEqual(document["defaults"]["labels"]["stale"], ["stale", "idle #1"])
        self.assertEqual((document["defaults"]["stale_days"], document["defaults"]["ratio"]), (7, 0.5))
        self.assertIs(document["defaults"]["flag"], True)
        self.assertIsNone(document["defaults"]["nothing"])
        self.assertEqual(document["projects"]["gitlab:group/inv"], {"last": 4})
        self.assertEqual(document["projects"]["plane:INV"], {"unit": "count"})

    def test_labels_with_colons_stay_whole(self):
        document = yaml.parse('blocked: [workflow::blocked, "a, b", status::on hold]\n')
        self.assertEqual(document["blocked"], ["workflow::blocked", "a, b", "status::on hold"])

    def test_empty_document_and_empty_key(self):
        self.assertEqual(yaml.parse("# only a comment\n\n"), {})
        self.assertEqual(yaml.parse("defaults:\n"), {"defaults": None})
        self.assertEqual(yaml.parse("labels: []\n"), {"labels": []})

    def test_what_is_refused_names_the_line(self):
        cases = {
            "a:\n\tb: 1\n": "line 2: use spaces",
            "a: {b: 1}\n": "line 1",
            "a: &anchor 1\n": "line 1",
            "a: |\n  text\n": "line 1",
            "a: [1, 2\n": "must end on the same line",
            "a: [[1], 2]\n": "lists inside lists",
            "a: 'open\n": "not closed",
            "a: 1\na: 2\n": "appears twice",
            "just text\n": "expected key: value",
            "a:\n  - 1\n  b: 2\n": "expected a list item",
            "a: 1\n    b: 2\n": "unexpected indentation",
        }
        for text, problem in cases.items():
            with self.subTest(text=text):
                with self.assertRaises(yaml.YamlError) as caught:
                    yaml.parse(text)
                self.assertIn(problem, str(caught.exception))


class DumpTest(unittest.TestCase):
    def test_round_trip(self):
        document = {"defaults": {"workspace": "acme", "labels": {"blocked": ["workflow::blocked", "a, b", "on hold",
                                                                            'say "hi"', "true", "12", "-x", "#tag"]},
                                 "stale_days": 7.5, "last": 4, "grace_days": 0},
                    "projects": {"gitlab:group/inv": {"unit": "count"}}}
        self.assertEqual(yaml.parse(yaml.dump(document)), document)

    def test_plain_words_stay_plain_and_risky_ones_are_quoted(self):
        text = yaml.dump({"labels": ["blocked", "on hold", "workflow::blocked", "null"]})
        self.assertEqual(text, 'labels: [blocked, on hold, "workflow::blocked", "null"]\n')


if __name__ == "__main__":
    unittest.main()
