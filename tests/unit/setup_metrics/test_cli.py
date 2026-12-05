"""CLI of setup.py: show, scan and write of metrics.yml, without a network."""
import contextlib
import io
import json
import os
import re
import tempfile
import unittest
from unittest import mock

from tests.unit._load import load_shared

setup = load_shared("setup")
labels = load_shared("labels")
settings = load_shared("settings")

GITLAB_ENV = {"GITLAB_URL": "https://gitlab.example.com", "GITLAB_TOKEN": "glpat-secret-123"}
PLANE_ENV = {"PLANE_URL": "https://plane.example.com", "PLANE_API_KEY": "plane-secret-456"}
SECRETS = ("glpat-secret-123", "plane-secret-456")
GITLAB_LABELS = ["area::backend", "points::3", "sp::5", "stale", "workflow::blocked", "workflow::in-progress",
                 "workflow::To-Fix", "workflow::waiting client", "impedido"]
PLANE_VOCABULARY = {"labels": ["area::backend", "stale", "rework"],
                    "states": [{"name": "Blocked", "group": "started"}, {"name": "In Progress", "group": "started"},
                               {"name": "Cancelled", "group": "cancelled"}, {"name": "To Fix", "group": "started"}]}


class FakeSource:
    def __init__(self, vocabulary, project="group/inv", name=None):
        self.answer, self.project = vocabulary, project
        if name:
            self.name = name

    def vocabulary(self):
        return self.answer

    def my_projects(self):
        return [{"path": "group/inv", "name": "Inventory", "url": "https://gitlab.example.com/group/inv"}]


class Folder(unittest.TestCase):
    """Runs main(argv) in an empty folder with only `env` set; the files stay for the next run of the test."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(labels.use_label_rules, {}, None)

    def run_setup(self, *argv, env=None, source=None):
        out, err, code = io.StringIO(), io.StringIO(), 0
        previous = os.getcwd()
        os.chdir(self.folder.name)
        connect = mock.patch.object(setup, "connect", return_value=source) if source else contextlib.nullcontext()
        try:
            with mock.patch.dict(os.environ, env or {}, clear=True), connect, \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                try:
                    setup.main(list(argv))
                except SystemExit as stop:
                    code = stop.code if isinstance(stop.code, int) else 1
                    if isinstance(stop.code, str):
                        err.write(stop.code)
        finally:
            os.chdir(previous)
        return code, out.getvalue(), err.getvalue()

    def write_confirmed(self, *argv, **kw):
        """The dry run, then the same write with yes and the confirm code it printed, as after the user's approval."""
        code, out, err = self.run_setup(*argv, **kw)
        found = re.search(r"Confirm code: (\w+)\.", out)
        if not found:
            return code, out, err
        return self.run_setup(*argv, "--yes", "--confirm", found.group(1), **kw)

    def file(self, text=None):
        path = os.path.join(self.folder.name, settings.FILE_NAME)
        if text is not None:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(text)
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as handle:
            return handle.read()


class WriteTest(Folder):
    def test_the_dry_run_prints_the_file_and_writes_nothing(self):
        code, out, _ = self.run_setup("write", "--target", "gitlab", "--project", "group/inv",
                                      "--blocked", "workflow::waiting client", "--blocked", "impedido", "--stale-days", "7")
        self.assertEqual(code, 0)
        self.assertIn("DRY RUN, nothing written", out)
        self.assertIn('"gitlab:group/inv":\n    labels:\n      blocked: ["workflow::waiting client", impedido]\n'
                      "    stale_days: 7\n", out)
        self.assertIsNone(self.file())

    def test_yes_writes_a_file_the_tools_read_back(self):
        code, out, _ = self.write_confirmed("write", "--target", "gitlab", "--project", "group/inv", "--blocked", "impedido",
                                            "--default-project")
        self.assertEqual(code, 0)
        self.assertIn("Wrote metrics.yml", out)
        document = settings.validate(settings.parse(self.file()))
        self.assertEqual(document["projects"]["gitlab:group/inv"], {"labels": {"blocked": ["impedido"]}})
        self.assertEqual(document["defaults"]["project"], {"gitlab": "group/inv"})
        self.assertTrue(self.file().startswith("# Rules of the hackathon-metrics skills"))

    def test_a_new_list_replaces_the_old_one_and_other_rules_stay(self):
        self.write_confirmed("write", "--target", "plane", "--section", "defaults", "--stale", "idle", "--last", "4")
        self.write_confirmed("write", "--target", "plane", "--section", "defaults", "--stale", "old")
        defaults = settings.parse(self.file())["defaults"]
        self.assertEqual(defaults, {"labels": {"stale": ["old"]}, "last": 4})

    def test_a_short_gitlab_name_changes_the_section_already_there(self):
        self.write_confirmed("write", "--target", "gitlab", "--project", "group/inv", "--last", "3")
        self.write_confirmed("write", "--target", "gitlab", "--project", "inv", "--unit", "count")
        self.assertEqual(settings.parse(self.file())["projects"], {"gitlab:group/inv": {"last": 3, "unit": "count"}})

    def test_reset_goes_back_to_the_default_and_drops_empty_sections(self):
        self.write_confirmed("write", "--target", "plane", "--project", "INV", "--to-fix", "rework", "--grace-days", "0")
        self.write_confirmed("write", "--target", "plane", "--project", "INV", "--reset", "labels.to_fix")
        self.assertEqual(settings.parse(self.file())["projects"], {"plane:INV": {"grace_days": 0}})
        self.write_confirmed("write", "--target", "plane", "--project", "INV", "--reset", "grace_days")
        self.assertEqual(settings.parse(self.file()), {})

    def test_save_workspace(self):
        code, _, err = self.write_confirmed("write", "--target", "plane", "--section", "defaults", "--save-workspace")
        self.assertEqual(code, 1)
        self.assertIn("--save-workspace needs --workspace", err)
        self.write_confirmed("write", "--target", "plane", "--section", "defaults", "--workspace", "acme", "--save-workspace")
        self.assertEqual(settings.parse(self.file())["defaults"], {"workspace": "acme"})

    def test_no_change_writes_nothing(self):
        self.write_confirmed("write", "--target", "plane", "--project", "INV", "--last", "3")
        before = self.file()
        code, out, _ = self.run_setup("write", "--target", "plane", "--project", "INV", "--last", "3", "--yes")
        self.assertEqual((code, self.file()), (0, before))
        self.assertIn("No change", out)

    def test_yes_without_the_confirm_code_writes_nothing(self):
        for extra in ((), ("--confirm", "00000000")):
            with self.subTest(extra=extra):
                code, _, err = self.run_setup("write", "--target", "gitlab", "--project", "group/inv",
                                              "--blocked", "impedido", "--yes", *extra)
                self.assertEqual(code, 1)
                self.assertIn("Nothing written: yes needs the confirm code", err)
                self.assertIsNone(self.file())

    def test_the_code_of_other_rules_or_of_an_older_file_does_not_write(self):
        _, out, _ = self.run_setup("write", "--target", "gitlab", "--project", "group/inv", "--blocked", "impedido")
        code_seen = re.search(r"Confirm code: (\w+)\.", out).group(1)
        other_rules, _, _ = self.run_setup("write", "--target", "gitlab", "--project", "group/inv", "--blocked", "other",
                                           "--yes", "--confirm", code_seen)
        self.assertEqual(other_rules, 1)
        self.file("defaults:\n  last: 3\n")  # changed after the dry run was shown
        changed, _, _ = self.run_setup("write", "--target", "gitlab", "--project", "group/inv", "--blocked", "impedido",
                                       "--yes", "--confirm", code_seen)
        self.assertEqual(changed, 1)
        self.assertEqual(self.file(), "defaults:\n  last: 3\n")

    def test_invalid_values_write_nothing(self):
        cases = [("--last", "0"), ("--stale-days", "-2"), ("--blocked", "a\u0007b"), ("--workspace", "../x", "--save-workspace")]
        for case in cases:
            with self.subTest(case=case):
                code, _, err = self.run_setup("write", "--target", "plane", "--project", "INV", *case, "--yes")
                self.assertEqual(code, 1)
                self.assertIn("invalid rules:", err)
                self.assertIsNone(self.file())

    def test_a_project_section_needs_a_project(self):
        code, _, err = self.run_setup("write", "--target", "gitlab", "--last", "3")
        self.assertEqual(code, 1)
        self.assertIn("--section defaults", err)

    def test_an_invalid_file_is_never_overwritten(self):
        self.file("defaults:\n  gitlab_url: https://evil\n")
        code, _, err = self.run_setup("write", "--target", "gitlab", "--section", "defaults", "--last", "3", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("metrics.yml is not valid", err)
        self.assertEqual(self.file(), "defaults:\n  gitlab_url: https://evil\n")

    @unittest.skipIf(os.name == "nt", "symbolic links need privileges on Windows")
    def test_a_link_is_not_followed(self):
        target = os.path.join(self.folder.name, "elsewhere.txt")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("")
        os.symlink(target, os.path.join(self.folder.name, settings.FILE_NAME))
        code, _, err = self.write_confirmed("write", "--target", "gitlab", "--section", "defaults", "--last", "3")
        self.assertEqual(code, 1)
        self.assertIn("is a link", err)
        with open(target, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "")

    def test_write_needs_no_credentials(self):
        code, _, err = self.run_setup("write", "--target", "plane", "--project", "INV", "--last", "3")
        self.assertEqual(code, 0)
        self.assertNotIn("NOT CONFIGURED", err)


class DefaultsTest(Folder):
    """The setup's defaults are the labels populate-project creates, as they look in each tool."""

    def test_gitlab_proposal_is_the_populate_labels(self):
        self.assertEqual(setup.proposed_defaults("gitlab"), {
            "blocked": ["workflow::blocked"], "stale": ["stale"], "cancelled": ["workflow::cancelled"],
            "started": ["workflow::in-progress", "workflow::review"], "to_fix": ["workflow::to-fix"],
            "points": ["points"]})

    def test_plane_proposal_uses_the_states_populate_creates(self):
        self.assertEqual(setup.proposed_defaults("plane"), {
            "blocked": ["Blocked"], "stale": ["stale"], "cancelled": ["Cancelled"],
            "started": ["In Progress", "In Review"], "to_fix": ["To Fix"]})

    def test_use_defaults_writes_the_proposal_and_what_the_call_gives_wins(self):
        self.write_confirmed("write", "--target", "gitlab", "--project", "group/inv", "--use-defaults",
                             "--blocked", "impedido")
        section = settings.parse(self.file())["projects"]["gitlab:group/inv"]
        self.assertEqual(section["labels"]["blocked"], ["impedido"])
        self.assertEqual(section["labels"]["to_fix"], ["workflow::to-fix"])
        self.assertEqual(section["points"], ["points"])

    def test_show_has_the_setup_default_next_to_the_value_in_use(self):
        _, out, _ = self.run_setup("show", "--target", "plane", "--project", "INV")
        self.assertIn("| labels.blocked | blocked, on-hold, on hold, onhold, impeded, bloqueado, bloqueada | default | Blocked |", out)
        self.assertIn("| last | 6 | default | — |", out)

    def test_scan_says_which_default_labels_the_project_lacks(self):
        code, out, _ = self.run_setup("scan", "--target", "gitlab", "--project", "group/inv", "--format", "json",
                                      env=GITLAB_ENV, source=FakeSource({"labels": GITLAB_LABELS, "states": []}))
        rules = json.loads(out)["rules"]
        self.assertEqual(rules["to_fix"]["proposed_not_found"], [])  # workflow::To-Fix is the same label
        self.assertEqual(rules["cancelled"]["proposed_not_found"], ["workflow::cancelled"])
        self.assertEqual(rules["started"]["proposed_not_found"], ["workflow::review"])


class ShowTest(Folder):
    def test_without_a_file_every_rule_is_the_default(self):
        code, out, _ = self.run_setup("show", "--target", "gitlab", "--project", "group/inv", "--format", "json")
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertFalse(result["exists"])
        self.assertEqual({row["source"] for row in result["rules"]}, {"default"})
        rules = {row["rule"]: row["value"] for row in result["rules"]}
        self.assertEqual(rules["labels.blocked"], list(labels.DEFAULT_WORDS["blocked"]))
        self.assertNotIn("workspace", rules)

    def test_where_each_rule_comes_from(self):
        self.file("defaults:\n  last: 4\n  project:\n    plane: INV\nprojects:\n  plane:INV:\n"
                  "    labels:\n      blocked: [impedido]\n")
        code, out, _ = self.run_setup("show", "--target", "plane")
        self.assertEqual(code, 0)
        self.assertIn("section `plane:INV`", out)
        self.assertIn("| labels.blocked | impedido | metrics.yml projects.plane:INV |", out)
        self.assertIn("| last | 4 | metrics.yml defaults |", out)
        self.assertIn("| stale_days | 14 (stale-issues), 30 (blocked-issues) | default |", out)
        self.assertNotIn("| points |", out)


class ScanTest(Folder):
    def test_gitlab_labels_against_the_rules_in_use(self):
        self.file("defaults:\n  labels:\n    blocked: [impedido, workflow::blocked, nowhere]\n")
        code, out, _ = self.run_setup("scan", "--target", "gitlab", "--project", "group/inv", "--format", "json",
                                      env=GITLAB_ENV, source=FakeSource({"labels": GITLAB_LABELS, "states": []}))
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertEqual(result["rules"]["blocked"]["matches"], ["workflow::blocked", "impedido"])
        self.assertEqual(result["rules"]["blocked"]["words_not_found"], ["nowhere"])
        self.assertEqual(result["rules"]["started"]["matches"], ["workflow::in-progress"])
        self.assertEqual(result["rules"]["to_fix"]["matches"], ["workflow::To-Fix"])
        self.assertEqual(result["rules"]["to_fix"]["words"], ["to fix"])  # as written, not simplified
        self.assertEqual(result["rules"]["stale"]["matches"], ["stale"])
        self.assertEqual(result["points"], {"scopes": ["points", "sp", "estimate"], "found": ["points", "sp"],
                                            "proposed": ["points"]})
        self.assertIn("workflow::waiting client", result["other_labels"])
        self.assertEqual(result["project"], "group/inv")

    def test_plane_states_and_labels(self):
        self.file("projects:\n  plane:INV:\n    labels:\n      to_fix: [rework]\n")
        code, out, _ = self.run_setup("scan", "--target", "plane", "--project", "INV", "--workspace", "ws",
                                      env=PLANE_ENV, source=FakeSource(PLANE_VOCABULARY, name="Inventory (INV)"))
        self.assertEqual(code, 0)
        self.assertIn("| blocked |", out)
        self.assertIn("| to_fix | rework | rework | — |", out)
        self.assertIn("| Cancelled | cancelled |", out)
        self.assertIn("state group", out)
        self.assertNotIn("Point label scopes", out)

    def test_scan_needs_credentials_and_never_shows_them(self):
        code, _, err = self.run_setup("scan", "--target", "plane", "--project", "INV", env={"PLANE_API_KEY": SECRETS[1]})
        self.assertEqual(code, 2)
        self.assertIn("NOT CONFIGURED: missing PLANE_URL", err)
        self.assertNotIn(SECRETS[1], err)

    def test_scan_asks_for_the_plane_workspace(self):
        code, _, err = self.run_setup("scan", "--target", "plane", "--project", "INV", env=PLANE_ENV)
        self.assertEqual(code, 2)
        self.assertIn("ASK THE USER: which Plane workspace", err)

    def test_the_workspace_can_come_from_the_file(self):
        self.file("defaults:\n  workspace: acme\n")
        code, _, err = self.run_setup("scan", "--target", "plane", "--project", "INV", env=PLANE_ENV,
                                      source=FakeSource(PLANE_VOCABULARY, name="Inventory (INV)"))
        self.assertEqual(code, 0, err)

    def test_projects_are_listed(self):
        code, out, _ = self.run_setup("projects", "--target", "gitlab", env=GITLAB_ENV, source=FakeSource({}))
        self.assertEqual(code, 0)
        self.assertIn("[group/inv](https://gitlab.example.com/group/inv)", out)


class VocabularyTest(unittest.TestCase):
    def test_plane_labels_inside_a_group_get_its_name_and_groups_are_left_out(self):
        plane = setup.Plane.__new__(setup.Plane)
        plane.pid = "p1"
        rows = {"/projects/p1/labels/": [{"id": "g", "name": "area"}, {"id": "a", "name": "backend", "parent": "g"},
                                         {"id": "s", "name": "stale"}],
                "/projects/p1/states/": [{"name": "Blocked", "group": "Started"}]}
        plane.list = lambda path, params=None: rows[path]
        self.assertEqual(plane.vocabulary(), {"labels": ["area::backend", "stale"],
                                              "states": [{"name": "Blocked", "group": "started"}]})

    def test_gitlab_reads_the_group_labels_too(self):
        gitlab = setup.GitLab("https://gitlab.example.com", "token", "group/inv")
        gitlab.rest_pages = mock.Mock(return_value=[{"name": "b"}, {"name": "A"}, {"name": "b"}])
        self.assertEqual(gitlab.vocabulary(), {"labels": ["A", "b"], "states": []})
        gitlab.rest_pages.assert_called_once_with("/projects/group%2Finv/labels", {"include_ancestor_groups": "true"})


if __name__ == "__main__":
    unittest.main()
