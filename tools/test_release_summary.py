"""python3 -m unittest discover -s tools"""

import json
import unittest
from unittest import mock

import release_summary as rs

HEADING = "## [1.2.0](https://github.com/o/r/compare/v1.1.0...v1.2.0) (2026-12-24)"
DEPS = "* **deps:** bump a from 1 to 2 ([#1](https://github.com/o/r/issues/1)) ([aaaaaaa](https://github.com/o/r/commit/a))"
FIX = "* keep the window open ([#2](https://github.com/o/r/issues/2)) ([bbbbbbb](https://github.com/o/r/commit/b))"


def body(*entries, heading=HEADING):
    return "\n".join(["Merging this tags it.", "---", "", "", heading, "", "", "### Fixes", "", *entries, "", "---", "This PR was generated."])


def commit(subject, date="2026-12-20T10:00:00Z", login="MotherSphere", text=""):
    return {"commit": {"message": f"{subject}\n\n{text}".strip(), "committer": {"date": date}}, "author": {"login": login}}


def comment(text, date="2026-12-21T10:00:00Z", login="MotherSphere"):
    return {"body": text, "updated_at": date, "user": {"login": login}}


class Github:
    """Answers the calls release_summary makes, and keeps the last edit."""

    def __init__(self, text, commits=(), comments=(), pulls=None, compare_error=False):
        self.body, self.commits, self.comments = text, list(commits), list(comments)
        self.pulls, self.compare_error, self.edits = pulls or {}, compare_error, 0

    def __call__(self, *args, stdin=None):
        path = next(a for a in args if a.startswith("repos/"))
        if "-X" in args:
            self.body, self.edits = json.loads(stdin)["body"], self.edits + 1
            return "{}"
        if "/compare/" in path:
            if self.compare_error:
                raise RuntimeError("HTTP 502")
            return json.dumps([{"commits": self.commits}])
        if "/comments" in path:
            return json.dumps([self.comments])
        number = int(path.rsplit("/", 1)[1])
        text = self.body if number == 9 else self.pulls.get(number, "")
        return json.dumps({"number": number, "body": text, "base": {"ref": "main"}})


def run(github, dry_run=False):
    with mock.patch.object(rs, "gh", github):
        return rs.prepare("o/r", 9, dry_run)


class Summary(unittest.TestCase):
    def needed(self, github, reason):
        with self.assertRaisesRegex(rs.Needed, reason):
            run(github)
        self.assertEqual(github.edits, 0)

    def test_dependencies_alone_get_the_standard_sentence(self):
        g = Github(body(DEPS), [commit("fix(deps): bump a from 1 to 2 (#1)", login="dependabot[bot]"), commit("ci: pin an action (#3)")])
        run(g)
        self.assertIn(rs.MAINTENANCE, g.body)
        self.assertIn(DEPS, g.body)

    def test_a_fix_needs_a_summary(self):
        self.needed(Github(body(DEPS, FIX), [commit("fix: keep the window open (#2)")]), "keep the window open")

    def test_a_first_release_has_no_compare_link(self):
        self.needed(Github(body(FIX, heading="## 1.0.0 (2026-12-24)")), "keep the window open")

    def test_a_hidden_commit_that_closes_an_issue_needs_a_summary(self):
        # What happened to Colony Firewall Control 0.10.2 and its issue 95.
        g = Github(body(DEPS), [commit("test: copy sh, not sleep (#126)")], pulls={126: "Fixes #95."})
        self.needed(g, "copy sh")

    def test_a_dependabot_changelog_quoting_an_issue_does_not(self):
        g = Github(body(DEPS), [commit("fix(deps): bump a (#1)", login="dependabot[bot]", text="fixes #12")])
        run(g)
        self.assertIn(rs.MAINTENANCE, g.body)

    def test_the_summary_goes_under_the_heading_release_please_looks_for(self):
        g = Github(body(FIX), [commit("fix: keep the window open (#2)")], [comment("/summary\nThe window stays open.\n\n### More\n\nText.")])
        run(g)
        lines = g.body.split("\n")
        content = lines[lines.index("---") + 1 : len(lines) - 1 - lines[::-1].index("---")]
        text = "\n".join(content).strip()
        self.assertTrue(text.startswith(HEADING))
        self.assertLess(text.index("The window stays open."), text.index("### Fixes"))
        self.assertIn(FIX, text)

    def test_running_twice_changes_nothing(self):
        g = Github(body(FIX), [commit("fix: keep the window open (#2)")], [comment("/summary\nThe window stays open.")])
        run(g)
        first = g.body
        run(g)
        self.assertEqual((g.body, g.edits), (first, 1))

    def test_an_edited_summary_replaces_the_old_one(self):
        g = Github(body(FIX), [commit("fix: keep the window open (#2)")], [comment("/summary\nOld words.")])
        run(g)
        g.comments = [comment("/summary\nNew words.")]
        run(g)
        self.assertNotIn("Old words.", g.body)
        self.assertEqual(g.body.count(rs.START), 1)

    def test_a_change_merged_after_the_summary_makes_it_stale(self):
        g = Github(body(FIX), [commit("feat: add a menu (#4)", date="2026-12-22T10:00:00Z")], [comment("/summary\nThe window stays open.")])
        self.needed(g, "older than: feat: add a menu")

    def test_a_dependency_merged_after_the_summary_does_not(self):
        late = commit("fix(deps): bump a (#1)", date="2026-12-22T10:00:00Z", login="dependabot[bot]")
        g = Github(body(FIX, DEPS), [commit("fix: keep the window open (#2)"), late], [comment("/summary\nThe window stays open.")])
        run(g)
        self.assertIn("The window stays open.", g.body)

    def test_only_listed_people_can_write_it(self):
        g = Github(body(FIX), [commit("fix: keep the window open (#2)")], [comment("/summary\nBuy my things.", login="stranger")])
        self.needed(g, "no summary yet")

    def test_an_empty_or_details_summary_is_refused(self):
        for text, reason in (("/summary", "empty"), ("/summary\n<details>x</details>", "separate release")):
            self.needed(Github(body(FIX), [commit("fix: keep it (#2)")], [comment(text)]), reason)

    def test_a_dry_run_edits_nothing(self):
        g = Github(body(DEPS))
        run(g, dry_run=True)
        self.assertEqual(g.edits, 0)

    def test_failures_are_errors_and_not_a_go_ahead(self):
        with mock.patch.object(rs, "gh", Github(body(DEPS), compare_error=True)):
            self.assertEqual(rs.main(["o/r", "9"]), 1)
        with mock.patch.object(rs, "gh", Github("no separator")):
            self.assertEqual(rs.main(["o/r", "9"]), 1)
        with mock.patch.object(rs, "gh", Github(body(FIX))):
            self.assertEqual(rs.main(["o/r", "9"]), 3)
        self.assertEqual(rs.main(["o/r"]), 1)


if __name__ == "__main__":
    unittest.main()
