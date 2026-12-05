"""settings.py: metrics.yml is validated, merged per project and applied to a call; labels.py follows it."""
import argparse
import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock

from tests.unit._load import load_shared

settings = load_shared("settings")
labels = load_shared("labels")

FILE = """
defaults:
  workspace: acme
  project:
    gitlab: group/inv
    plane: INV
  labels:
    blocked: [impedido]
    to_fix: [rework]
  stale_days: 10
  last: 4
projects:
  gitlab:group/inv:
    labels:
      blocked: ["workflow::waiting client"]
    points: [sp]
    stale_days: 3
  plane:INV:
    workspace: other
"""


def namespace(**values):
    base = {"command": "report", "target": "gitlab", "project": None, "workspace": None, "format": "md"}
    return argparse.Namespace(**{**base, **values})


class InFolder(unittest.TestCase):
    """Each test runs in an empty folder with only the files it writes, and puts the default words back."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.previous = os.getcwd()
        os.chdir(self.folder.name)
        self.addCleanup(self.restore)

    def restore(self):
        os.chdir(self.previous)
        self.folder.cleanup()
        labels.use_label_rules({}, None)

    def write(self, text):
        with open(settings.FILE_NAME, "w", encoding="utf-8") as handle:
            handle.write(text)

    def apply(self, args, environment=None, **defaults):
        err = io.StringIO()
        with mock.patch.dict(os.environ, environment or {}, clear=True), contextlib.redirect_stderr(err):
            settings.apply(args, **defaults)
        return err.getvalue()


class ValidateTest(unittest.TestCase):
    def test_a_good_file(self):
        document = settings.validate(settings.parse(FILE))
        self.assertEqual(document["defaults"]["labels"]["blocked"], ["impedido"])

    def test_bad_files_say_what_is_wrong(self):
        cases = {
            "gitlab_url: https://evil\n": "unknown key(s) in the file: gitlab_url",
            "defaults:\n  token: x\n": "unknown key(s) in defaults: token",
            "defaults:\n  labels:\n    blockd: [x]\n": "unknown key(s) in defaults.labels: blockd",
            "defaults:\n  labels:\n    blocked: []\n": "non-empty",
            "defaults:\n  labels:\n    blocked: blocked\n": "non-empty [list]",
            "defaults:\n  stale_days: -1\n": "from 0 to 3650",
            "defaults:\n  last: 2.5\n": "whole number",
            "defaults:\n  last: true\n": "whole number",
            "defaults:\n  unit: hours\n": "unit must be one of",
            "defaults:\n  workspace: ../x\n": "workspace slug",
            "defaults:\n  project:\n    jira: X\n": "unknown key(s) in defaults.project: jira",
            "projects:\n  INV:\n    last: 2\n": "must be gitlab:<group/project>",
            "projects:\n  plane:INV:\n    project:\n      plane: X\n": "unknown key(s) in projects.plane:INV: project",
            "- a\n": "must be a mapping",
        }
        for text, problem in cases.items():
            with self.subTest(text=text):
                with self.assertRaises(settings.SettingsError) as caught:
                    settings.validate(settings.parse(text))
                self.assertIn(problem, str(caught.exception))

    def test_long_or_multi_line_words_are_refused(self):
        for word in ("x" * 201, "a\u0007b", "  "):
            with self.subTest(word=word):
                with self.assertRaises(settings.SettingsError):
                    settings.validate({"defaults": {"labels": {"blocked": [word]}}})


class SectionTest(unittest.TestCase):
    def setUp(self):
        self.document = settings.validate(settings.parse(FILE))

    def test_exact_and_case_insensitive(self):
        self.assertEqual(settings.find_section(self.document, "gitlab", "Group/Inv"), "gitlab:group/inv")
        self.assertEqual(settings.find_section(self.document, "plane", "inv"), "plane:INV")

    def test_a_gitlab_project_without_its_group(self):
        self.assertEqual(settings.find_section(self.document, "gitlab", "inv"), "gitlab:group/inv")

    def test_two_groups_with_the_same_project_match_neither(self):
        document = {"projects": {"gitlab:a/inv": {}, "gitlab:b/inv": {}}}
        self.assertIsNone(settings.find_section(document, "gitlab", "inv"))
        self.assertEqual(settings.find_section(document, "gitlab", "b/inv"), "gitlab:b/inv")

    def test_other_target_or_no_project(self):
        self.assertIsNone(settings.find_section(self.document, "plane", "group/inv"))
        self.assertIsNone(settings.find_section(self.document, "gitlab", None))

    def test_the_section_replaces_defaults_key_by_key(self):
        rules, key = settings.merged_rules(self.document, "gitlab", "group/inv")
        self.assertEqual(key, "gitlab:group/inv")
        self.assertEqual(rules["labels"], {"blocked": ["workflow::waiting client"], "to_fix": ["rework"]})
        self.assertEqual((rules["stale_days"], rules["last"], rules["points"]), (3, 4, ["sp"]))
        self.assertNotIn("project", rules)


class ApplyTest(InFolder):
    def test_no_file_keeps_every_default(self):
        args = namespace(project="g/a", last=None, unit=None)
        note = self.apply(args, {"PLANE_WORKSPACE": "env-ws"}, reads=("blocked",), last=6, unit="auto")
        self.assertEqual((args.last, args.unit, args.workspace), (6, "auto", "env-ws"))
        self.assertEqual(labels.BLOCKED_VALUES, set(labels.DEFAULT_WORDS["blocked"]))
        self.assertEqual(note, "")

    def test_the_file_fills_what_the_call_left_out(self):
        self.write(FILE)
        args = namespace(project="group/inv", last=None, stale_days=None)
        note = self.apply(args, reads=("blocked", "stale", "points"), last=6, stale_days=14)
        self.assertEqual((args.last, args.stale_days), (4, 3))
        self.assertEqual(labels.BLOCKED_VALUES, {"waiting client"})
        self.assertEqual(labels.STALE_VALUES, {"stale"})
        self.assertEqual(labels.POINT_SCOPES, ["sp"])
        self.assertIn("team rules from metrics.yml (defaults + gitlab:group/inv): labels.blocked, points, "
                      "last, stale_days.", note)

    def test_what_the_call_gives_wins(self):
        self.write(FILE)
        args = namespace(project="group/inv", last=2, workspace="mine")
        self.apply(args, {"PLANE_WORKSPACE": "env-ws"}, last=6)
        self.assertEqual((args.last, args.workspace), (2, "mine"))

    def test_workspace_from_the_project_then_defaults_then_environment(self):
        self.write(FILE)
        plane = namespace(target="plane", project="INV")
        self.apply(plane, {"PLANE_WORKSPACE": "env-ws"})
        self.assertEqual(plane.workspace, "other")
        self.write("defaults:\n  last: 3\n")
        plane = namespace(target="plane", project="INV")
        self.apply(plane, {"PLANE_WORKSPACE": "env-ws"})
        self.assertEqual(plane.workspace, "env-ws")

    def test_the_default_project_is_used_only_when_none_is_given(self):
        self.write(FILE)
        args = namespace(target="plane")
        self.apply(args)
        self.assertEqual(args.project, "INV")
        listing = namespace(target="plane", command="projects")
        self.apply(listing)
        self.assertIsNone(listing.project)

    def test_to_fix_feeds_the_fix_names_option(self):
        self.write(FILE)
        args = namespace(project="other/app", fix_names=None)
        self.apply(args, fix_names=["to fix"])
        self.assertEqual(args.fix_names, ["rework"])

    def test_a_whole_to_fix_label_becomes_its_value_for_delivery_quality(self):
        self.write("defaults:\n  labels:\n    to_fix: [workflow::to-fix, To Fix]\n")
        args = namespace(project="g/a", fix_names=None)
        self.apply(args, fix_names=["to fix"])
        self.assertEqual(args.fix_names, ["to-fix", "to fix"])

    def test_the_next_call_without_a_file_goes_back_to_the_defaults(self):
        self.write(FILE)
        self.apply(namespace(project="group/inv"))
        os.remove(settings.FILE_NAME)
        self.apply(namespace(project="group/inv"))
        self.assertEqual(labels.BLOCKED_VALUES, set(labels.DEFAULT_WORDS["blocked"]))
        self.assertEqual(labels.POINT_SCOPES, list(labels.DEFAULT_POINT_SCOPES))

    def test_json_output_gets_no_note(self):
        self.write(FILE)
        note = self.apply(namespace(project="group/inv", format="json", last=None), reads=("blocked",), last=6)
        self.assertEqual(note, "")

    def test_plane_rules_that_only_gitlab_reads_are_not_in_the_note(self):
        self.write("defaults:\n  points: [sp]\n  labels:\n    started: [doing]\n    blocked: [x]\n")
        note = self.apply(namespace(target="plane", project="INV", workspace="w"), reads=("started", "points", "blocked"))
        self.assertIn("labels.blocked.", note)
        self.assertNotIn("points", note)
        self.assertNotIn("started", note)

    def test_an_invalid_file_stops_the_call_with_what_to_fix(self):
        self.write("defaults:\n  gitlab_url: https://evil\n")
        with self.assertRaises(SystemExit) as caught:
            self.apply(namespace(project="g/a"))
        self.assertIn("metrics.yml is not valid: unknown key(s) in defaults: gitlab_url", str(caught.exception.code))
        self.assertIn("setup-metrics", str(caught.exception.code))


class LabelWordsTest(unittest.TestCase):
    def tearDown(self):
        labels.use_label_rules({}, None)

    def test_whole_labels_count_by_their_value(self):
        labels.use_label_rules({"blocked": ["workflow::Waiting Client"], "cancelled": ["status::Dropped"]}, ["SP::"])
        self.assertEqual(labels.BLOCKED_VALUES, {"waiting client"})
        self.assertTrue(labels.has_cancelled_label(["workflow::dropped"]))
        self.assertFalse(labels.has_cancelled_label(["workflow::duplicate"]))
        self.assertEqual(labels.label_points(["points::3", "sp::5"]), 5)

    def test_the_sets_are_changed_in_place_so_every_importer_sees_them(self):
        stale = load_shared("stale")
        labels.use_label_rules({"started": ["building"]}, None)
        self.assertIs(stale.STARTED_VALUES, labels.STARTED_VALUES)
        self.assertEqual(stale.STARTED_VALUES, {"building"})


if __name__ == "__main__":
    unittest.main()
