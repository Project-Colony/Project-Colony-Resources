# Dependencies

## The rule

**Every dependency is on its latest release. Always.**

This is not a preference or a nice-to-have. It applies:

- when a repository is created: start on the current version of everything, never
  on whatever a tutorial or an older sibling repo happened to use;
- when a feature is added: bring the tree current first, then write the feature;
- when a bug is fixed: same;
- on the weekly automated pass, whether or not anything else is happening.

There is no "we'll upgrade later". Later is how a two-line bump becomes a
week-long migration.

## Why it is absolute

An upgrade is cheap in proportion to how recently you last did one. A crate
skipped for six months is a changelog you have to read, an API you have to
relearn, and a set of behaviour changes you have to distinguish from your own
bugs, all at once, usually while trying to ship something else. Doing it weekly
means each step is small enough to be boring.

The second reason is the supply chain. A dependency you have not updated is a
dependency whose published advisories you have not read.

## How versions are written

Pin the **full current version** in the manifest:

```toml
anyhow = "1.0.104"
serde = { version = "1.0.229", features = ["derive"] }
toml = "1.1.4"
```

Not `"1.0"`. Cargo would happily resolve `"1.0"` to the newest 1.x, so a
floating minor *looks* current forever while the lockfile quietly ages, and the
manifest, which is what a human reads, stops telling the truth. Writing the full
version means staleness shows up in a diff, and `cargo update` produces a change
somebody has to look at.

A workspace declares them once in `[workspace.dependencies]` and members inherit
with `dep.workspace = true`. One place to bump.

## Lockfiles

Commit `Cargo.lock`. Every repository here either ships a binary or is consumed
as a git dependency, and in both cases a reproducible build matters more than
the flexibility a floating lock would buy.

## Automation

`templates/dependabot.yml`: weekly, grouped so a routine week is one PR rather
than fifteen. It covers both Cargo and GitHub Actions: a stale action is the
same problem as a stale crate, with more privileges.

Dependabot opening a PR is not the same as the rule being followed. The PR still
has to be merged, and the week it is ignored is the week the rule stopped
applying.

A repository without Cargo drops the `cargo` entry and adds the one for its own
ecosystem instead (`npm`, and so on), with the same schedule, cooldown and
`commit-message`, and with groups named after the ecosystem the way the Cargo
ones are (`npm-minor`, `npm-security`). weekly-merge.yml merges only the Cargo
and npm groups (see "Automatic merges" below).

One exception, in Project-Colony/nix only. Its `.github/dependabot.yml` keeps
the `github-actions` entry and has no `nix` entry, although Dependabot supports
that ecosystem (version updates of `flake.lock` inputs, public repositories).
Its update workflow already keeps `flake.lock` current: any run that bumps no
app and finds the pinned nixpkgs more than 7 days old runs `nix flake update`,
builds every package on both architectures, and commits only once they all
build. Nothing waits for a merge there, so the rule is followed without a pull
request. A `nix` entry would add a second writer of `flake.lock`, and every one
of those commits would leave its open pull request stale. A check of that
repository expects the `github-actions` entry alone.

## Automatic merges

Dependabot runs every Friday at 07:00, Brussels time, for Cargo, npm and
GitHub Actions alike. Every entry sets `cooldown: default-days: 7`, so a
version must have been public for a week before Dependabot proposes it.
Security updates skip the cooldown. "Latest release" in the rule at the top of
this page therefore means the latest one that is at least a week old, unless a
security fix is waiting.

The Dependencies workflow of this repository
(`.github/workflows/dependencies.yml`, Mondays at 06:00 UTC and on demand)
follows the same cooldown. Its lockfile check runs `cargo update` and looks up
on crates.io each new version that Cargo treats as compatible with a version
already in `Cargo.lock`: same major from 1.0, same minor for 0.x, same version
for 0.0.x. A crate new to the lockfile, or a second copy of one at an
incompatible version, is judged through the update that pulled it in. The
cutoff follows Dependabot's last Friday run: a version published before 07:00,
Brussels time, on the Friday one week before that run is pending and fails the
check. On Monday 7 December 2026, for example, the cutoff is Friday 27 November
at 07:00. A later version is listed as held by the cooldown and does not fail
the check. A lookup that fails counts as pending.

The commit prefix decides whether an update ships. Cargo and npm entries use
`prefix: fix` with `include: scope`, so their pull requests and squash commits
read `fix(deps): ...`, or `fix(deps-dev): ...` for npm devDependencies.
release-please lists them under Fixes and cuts a patch release. Cargo entries
keep `allow: dependency-type: all`, so transitive crates move too, and an
update that only touches `Cargo.lock` still releases. The GitHub Actions entry
uses `prefix: chore`, a hidden section, so action updates never cause a
release. Dependabot counts every Cargo dependency as production,
dev-dependencies included. A repository that wants dev-only crates kept out of
releases lists them in a `cargo-dev` group and in the `exclude-patterns` of
`cargo-minor`. SAM's npm devDependencies ship in the frontend bundle, so its
npm updates are all `fix`, devDependencies included.

Minor and patch updates arrive grouped in `cargo-minor` and `npm-minor`.
Security fixes that are minor or patch arrive in `cargo-security` or
`npm-security`. Dependabot never groups updates of transitive Cargo crates, so
each of those comes as its own pull request, on a branch such as
`dependabot/cargo/allocator-api2-0.2.22`. Anything Dependabot treats as major
for Cargo or npm also comes as its own pull request, including a 0.x minor jump
such as 0.41 to 0.43. A person decides on majors. GitHub Actions updates,
majors included, arrive together in the `actions` group.

`.github/workflows/weekly-merge.yml` in this repository runs at 10:07 every day
except Monday and at 16:07 on Friday, Brussels time. In each repository listed
in `WEEKLY_MERGE_REPOS`, it squash-merges a Dependabot pull request when all of
these hold:

- it comes from a `cargo-minor`, `cargo-dev`, `cargo-security`, `npm-minor` or
  `npm-security` branch, or it is a single update that passes the rule below;
- its title starts with `fix(deps)` or `fix(deps-dev)`;
- every commit on it is a verified Dependabot commit;
- every required check passed.

A single update is a Cargo or npm pull request from any other Dependabot
branch. The workflow reads the `updated-dependencies` block that Dependabot
writes into its signed commit message. It merges only when that block lists
exactly one update, with the name and new version given in the title, and
that update is one of these:

- a patch update (`update-type: version-update:semver-patch`), unless the new
  version is 0.0.x;
- a minor update (`update-type: version-update:semver-minor`) to version 1.0
  or later.

Anything else is left for a person, with the reason in the run summary: a
major update, a 0.x minor such as unicode-width 0.1.14 to 0.2.3, any 0.0.x
update, a block that is missing or unreadable, or one that lists more than one
update. A group or single pull request that is still not mergeable 4 days after
it opened goes to the attention issue (design/releases.md, "The Sunday
release").

A `cargo-dev` pull request is squashed under a `chore(deps)` subject, so it
never releases. That covers only the crates the group lists. A transitive
crate that only they pull in, such as a dependency of criterion, arrives as a
single update marked `dependency-type: indirect` like any other, so it merges
as `fix(deps)` and releases. The runs of the Sunday release window
(design/releases.md, "The Sunday release") merge no Dependabot pull request,
and the daily run skips Monday because Monday morning is part of that window.

It merges with the colony-release-bot App on purpose. A merge made with
GITHUB_TOKEN starts no workflow, so release.yml would not run and the release
pull request would never include the update. Workflows started by Dependabot
cannot read the App key, which is why the merges come from a scheduled job here
and not from a workflow in each repository.

GitHub Actions pull requests are never merged automatically, in any
repository. They arrive with the Friday batch and a person merges them by hand.
Merging them would need the `workflows` permission on the App, and with it a
leaked App key could add a workflow that reads COLONY_SIGNING_KEY_PEM. They are
`chore(deps)` and release nothing.

The workflow skips any repository whose "Protect default branch" ruleset
requires no status checks. Without required checks, a pull request whose CI
never ran looks mergeable. Each program's ruleset requires that program's own
CI job names, with GitHub Actions (integration id 15368) as the source and "up
to date" off.
Never require the CodeQL default setup checks (`Analyze (...)`, `CodeQL`): they
are absent or neutral on Dependabot pull requests. A check that is not required
can fail without blocking a merge.

Copy templates/dependabot.yml as is. Add only repository-specific ignores,
directories, a `cargo-dev` group, or the entry for another ecosystem described
under "Automation".

## Toolchain

Declare `rust-version` in `Cargo.toml` and mean it. It is a promise about who can
build the program, so it belongs in CI: an untested floor is a guess.

Move it forward deliberately, when a language feature is worth it, not by
accident because a dependency raised its own floor.

Make the lockfile keep that promise too: resolve with `resolver = "3"`. It
picks, for each crate, the newest release whose own `rust-version` is not above
yours, so `cargo update` never pulls in a transitive crate that needs a newer
toolchain than the one you declare; raise `rust-version` and the next update
takes those releases. Edition 2024 turns it on by default. On edition 2021,
set it in `[workspace]`, or in `[package]` for a single crate:

```toml
[workspace]
resolver = "3"
```

"Latest release" in the rule above means the latest release that builds on
your declared `rust-version`.

In CI, install Rust with `rustup`, which every GitHub-hosted runner image
already carries:

```yaml
- name: Install Rust
  shell: bash
  run: |
    rustup toolchain install stable --profile minimal --no-self-update
    rustup default stable
```

A third-party toolchain action is one more pin to keep current, and one that
publishes no versions to bump has nothing Dependabot can move. `shell: bash`
keeps the same step working on the Windows and macOS legs.

## GitHub Actions

Colony pins actions by commit SHA with the version in a trailing comment, and
lets Dependabot bump both together. That is the right posture for any workflow
holding `contents: write`. A release workflow can sign and publish, so a
compromised tag in a third-party action is a compromised release.

The workflow template in this repository ships pinned the same way, including
its call to the shared signing workflow. Copy it with the pins intact and add
the `github-actions` entry from `templates/dependabot.yml`, so the action SHAs
keep moving after you adopt them. Dependabot does not read `templates/`, so
the pins there are bumped by hand, to the current release of each action.

This repository's CI keeps those hand bumps honest: its `action pins` job
fails when any `uses:` in `.github/workflows/` or `templates/` is not a full
commit SHA with its version in a trailing comment, or when one action is pinned
at two different commits. A Dependabot PR that bumps an action the template
also uses goes red until the template is bumped in the same PR.

## Where the ecosystem stands

`colony-ui` is the shared floor. It declares iced once, in
`[workspace.dependencies]`, so every program that depends on it builds against
the same iced instead of each repository drifting on its own. Its `rust-version`
is the organisation toolchain, 1.100 (iced alone would accept 1.88), and CI
builds on exactly that toolchain, so a program that depends on `colony-ui`
cannot usefully declare a lower one.

## Doing an upgrade

```bash
cargo update
cargo test
```

If the tests pass, commit as `fix(deps): update dependencies`, with the
notable jumps in the body, so the next release ships them. If they fail, fix
them *now*: a failing upgrade you postpone is the exact thing this page exists
to prevent, and it will not be smaller next week.

For a major bump, read the changelog before the compiler tells you. `cargo test`
proves the code still compiles and the tests still pass; it does not prove a
behaviour change did not slip past.
