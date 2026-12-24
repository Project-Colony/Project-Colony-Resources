#!/usr/bin/env python3
"""Puts the written summary at the top of a release pull request.

    tools/release_summary.py OWNER/REPO PR [--dry-run]

release-please builds the GitHub release from the body its pull request has
when it is merged, and rewrites that body on every push to main. So the summary
is kept in a comment on the pull request, whose first line is `/summary`, and
this script copies it into the body right before the merge.

A release made only of dependency updates gets one standard sentence. Any other
release needs the comment, and a change merged after the comment was last edited
makes it stale. See design/releases.md, "The summary".

Exit status: 0 the body is ready, 3 a person has to write or update the
summary, 1 something failed. One line on stdout says which and why.
"""

import json
import os
import re
import subprocess
import sys

COMMAND = "/summary"
START, END = "<!-- release-summary -->", "<!-- /release-summary -->"
MAINTENANCE = "This is a maintenance release. It updates the dependencies listed below."
# Anyone can comment on a public pull request, so the author decides.
AUTHORS = os.environ.get("SUMMARY_AUTHORS", "MotherSphere").split(",")

HEADING = re.compile(r"^#{2,} \[?\d+\.\d+\.\d+")
COMPARE = re.compile(r"/compare/([^)\s]+?)\.\.\.")
SUBJECT = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]*)\))?(?P<bang>!)?: ")
VISIBLE = {"feat", "fix", "perf", "refactor", "docs", "revert"}
CLOSES = re.compile(
    r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+"
    r"(?:(?:[\w.-]+/[\w.-]+)?#|https://github\.com/[\w.-]+/[\w.-]+/issues/)\d+",
    re.I,
)


class Needed(Exception):
    """A person has to write or update the summary."""


def gh(*args, stdin=None):
    done = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(done.stderr.strip().split("\n")[0] or f"gh {args[0]} failed")
    return done.stdout


def pages(path):
    """Every item of a paginated list endpoint."""
    return [item for page in json.loads(gh("api", "--paginate", "--slurp", path)) for item in page]


def split(body):
    """(lines up to the version heading, lines after it), without an old summary."""
    lines = body.replace("\r\n", "\n").split("\n")
    if START in lines and END in lines:
        del lines[lines.index(START) : lines.index(END) + 1]
    if "---" not in lines:
        raise RuntimeError("the body has no --- line, so release-please could not read it")
    at = lines.index("---") + 1
    while at < len(lines) and not lines[at].strip():
        at += 1
    if at == len(lines) or not HEADING.match(lines[at]):
        raise RuntimeError("the body does not start with one version heading")
    return lines[: at + 1], lines[at + 1 :]


def insert(body, summary):
    head, rest = split(body)
    while rest and not rest[0].strip():
        rest.pop(0)
    return "\n".join([*head, "", START, summary.strip(), END, "", *rest])


def dependency(subject):
    found = SUBJECT.match(subject)
    return bool(found) and (found["scope"] or "").startswith("deps")


def listed_changes(rest):
    """The generated entries that are not dependency updates."""
    entries = [line[2:] for line in rest if line.startswith("* ")]
    return [e for e in entries if not re.match(r"\*\*deps(?:-dev)?:\*\*", e)]


def commits_since(repo, previous, base):
    out = []
    for page in json.loads(
        gh("api", "--paginate", "--slurp", f"repos/{repo}/compare/{previous}...{base}?per_page=100")
    ):
        out += page["commits"]
    return out


def closes_issue(repo, message):
    if CLOSES.search(message):
        return True
    number = re.search(r"\(#(\d+)\)$", message.split("\n")[0])
    if not number:
        return False
    pull = json.loads(gh("api", f"repos/{repo}/pulls/{number[1]}"))
    return bool(CLOSES.search(pull.get("body") or ""))


def worth_telling(repo, commits):
    """(date, subject) of the commits a reader should hear about.

    release-please hides test, ci and chore commits. One that closes an issue
    still counts: whoever reported it looks for the answer in the release.
    """
    out = []
    for commit in commits:
        message = commit["commit"]["message"]
        subject = message.split("\n")[0]
        kind = SUBJECT.match(subject)
        if (commit.get("author") or {}).get("login") == "dependabot[bot]" or subject.startswith(
            "chore(main): release"
        ):
            continue
        shown = bool(kind) and (kind["type"] in VISIBLE or bool(kind["bang"]))
        if (shown and not dependency(subject)) or closes_issue(repo, message):
            out.append((commit["commit"]["committer"]["date"], subject))
    return out


def written(repo, number):
    """(text, last edit) of the newest summary comment, or None."""
    for comment in reversed(pages(f"repos/{repo}/issues/{number}/comments?per_page=100")):
        first, _, text = comment["body"].replace("\r\n", "\n").strip().partition("\n")
        if first.strip() == COMMAND and comment["user"]["login"] in AUTHORS:
            return text.strip(), comment["updated_at"]
    return None


def choose(repo, pull):
    """The summary to publish. Raises Needed when a person has to write it."""
    head, rest = split(pull["body"])
    previous = COMPARE.search(head[-1])
    commits = commits_since(repo, previous[1], pull["base"]["ref"]) if previous else []
    told = worth_telling(repo, commits)
    comment = written(repo, pull["number"])
    if comment is None:
        changes = [subject for _, subject in told] or listed_changes(rest)
        if changes:
            raise Needed(f"no summary yet, and it is more than dependency updates: {changes[-1]}")
        return MAINTENANCE
    text, edited = comment
    if not text:
        raise Needed("the summary comment is empty")
    if "<details" in text.lower():
        raise Needed("the summary uses <details>, which release-please reads as a separate release")
    # Both dates are UTC in the same ISO form, so they compare as text.
    late = [subject for date, subject in told if date > edited]
    if late:
        raise Needed(f"the summary is older than: {late[-1]}")
    return text


def prepare(repo, number, dry_run):
    pull = json.loads(gh("api", f"repos/{repo}/pulls/{number}"))
    summary = choose(repo, pull)
    body = insert(pull["body"], summary)
    kind = "standard sentence" if summary == MAINTENANCE else "written summary"
    if dry_run:
        return f"would add the {kind}"
    if body != pull["body"].replace("\r\n", "\n"):
        gh("api", "-X", "PATCH", f"repos/{repo}/pulls/{number}", "--input", "-", stdin=json.dumps({"body": body}))
        saved = json.loads(gh("api", f"repos/{repo}/pulls/{number}"))["body"].replace("\r\n", "\n")
        if saved.strip() != body.strip():
            raise RuntimeError("the body changed while the summary was being added")
    return f"{kind} in place"


def main(argv):
    args = [a for a in argv if a != "--dry-run"]
    if len(args) != 2 or not re.fullmatch(r"[\w.-]+/[\w.-]+", args[0]) or not args[1].isdigit():
        print(__doc__.split("\n\n")[1].strip(), file=sys.stderr)
        return 1
    try:
        print(prepare(args[0], int(args[1]), "--dry-run" in argv))
        return 0
    except Needed as why:
        print(why)
        return 3
    except Exception as error:  # noqa: BLE001 - one line for the caller, whatever broke
        print(f"could not prepare the summary: {error}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
