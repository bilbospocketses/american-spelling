# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.1.2] - 2026-12-31

### Added

- `allow.txt`: ten exceptions for `bilbospocketses/abs-app`, in three files that come from the upstream
  project and stay as they are there: two download files, and French words in the French translation.

## [1.1.1] - 2026-12-27

### Added

- `allow.txt`: exceptions for verbatim license texts in two apps, `bilbospocketses/ws-scrcpy-web` and
  `bilbospocketses/abs-app`. The words belong to the authors of those texts and stay as they are.

### Changed

- `check-allow-public.py` asks GitHub with the token in `GITHUB_TOKEN` when there is one, and CI gives
  it the job's own. Anonymous questions share one small limit with every caller at the same address,
  and a refusal (HTTP 403) turned `main` red. What passes is as strict as before.
- When GitHub refuses to answer, `check-allow-public.py` prints its message and the rate-limit headers,
  and never the token.

## [1.1.0] - 2026-12-26

### Changed

- **An allow entry whose word is not lower-case letters only stops the gate with exit 2.** Words with
  capitals, digits, `_` or `-` were read, but one with `_`, `-` or a digit could never match, and a
  camelCase one matched only the same letters written as one word. Write the piece the gate reports.
- A remote that is a local path no longer gives a repository name. `/srv/git/acme/widgets` was read as
  `acme/widgets`; now no allow entry applies and the gate says so. Pass `--repo-slug` there, and for
  a one-letter SSH host alias (`x:acme/widgets`), which looks like a Windows drive.
- `check-allow-public.py` exits 1, not 2, when one repository is private and another could not be
  asked about, and it says both. When the word list is at fault, it names that file and not the allow file.
- The README says what `.gitattributes` keeps from the gate, how files are read, what `--all` reads and
  when it exits 2, and how an allow entry names a path with a space.
- CI no longer stops a job for taking long. The `timeout-minutes` limits (20, 10 and 5) are gone;
  each step runs under a watchdog that stops it only when, for 20 minutes, it has printed no line
  and shown no other sign of work, and reports its duration as a notice. The watchdog scripts are
  copies of `bilbospocketses/streamflex`'s.

### Fixed

- A commit message with the control character 0x1e in it is read to its end. What came after the
  character was not checked.
- A `textconv` filter in the git settings no longer hides what a branch adds, and an
  `i18n.logOutputEncoding` such as UTF-16 no longer hides its commit messages.
- With `log.showSignature` on, a finding in a commit message is named with its commit.
- A path that the output's encoding cannot hold is printed escaped. It ended in a traceback and exit 1.
- A quoted path keeps letters such as Japanese ones, so an allow entry can name it.
- `check-allow-public.py` exits 2 when an answer is cut off in the middle. It ended in a traceback and
  exit 1, the code of a private repository.
- A path with a space in it is matched by an allow entry that ends in a name or a suffix, such as
  `**/*.txt`, and is printed without a tab at its end.
- No `git` on the `PATH`, and a word list or allow file that is not UTF-8, exit 2 with a message. They
  ended in a traceback and exit 1, the code of a finding.

## [1.0.3] - 2026-10-10

### Added

- `words.txt`: the British spellings of materialize, materializes, materialized, materializing,
  materialization and materializations; 458 pairs in all. A commit message using one passed the gate.

## [1.0.2] - 2026-10-09

### Added

- `allow.txt`: an entry for the public `bilbospocketses/streamflex`, a Linux distribution's name
  in one research note.

## [1.0.1] - 2026-10-09

### Added

- Substring stems: a curated list of 16 British -our stems (the British forms of color,
  behavior, favor, honor, neighbor, flavor, harbor, humor, rumor, labor, vapor, savor, odor,
  armor, clamor and endeavor) is also matched inside a piece that is not a listed word, so a
  compound with no separator is caught. A hit prints as
  `<piece> (contains <stem>) -> <american piece>`. The stems are data: the
  `substring <stem> <american>` lines of `words.txt`. A stem that occurs inside an American
  spelling in the list is a word-list error (exit 2). `glamour`, American too, is excluded.
- Allow entries may name a substring stem or a whole compound piece; either exempts the hit.
  The inline marker skips substring hits like any other.
- `words.txt`: 47 new pairs, 452 in all: the British spellings of math, analog(s), the full
  -ize sets of rasterize, parallelize, localize, virtualize and generalize, and recolor with
  its inflections.
- `allow.txt`: entries for the public `bilbospocketses/streamflex` (a vendored SVG color
  keyword table, and a Prime Video feature name).
- README: "Adopting on an existing branch", since the gate also checks a branch's commit
  messages.

### Changed

- README: the Actions snippet takes the base branch from the repository
  (`github.base_ref || github.event.repository.default_branch`) instead of assuming `main`,
  and pins the gate by full commit SHA with the tag in a trailing comment, which is now the
  recommended pin.

## [1.0.0] - 2026-10-09

### Added

- `check-american-spelling.py`: fails when the lines a branch adds since its merge-base, or
  the commit messages in that range, use British spelling. Stdlib-only Python 3.
- `words.txt`: the word list as data, 405 British -> American pairs with every inflection
  listed. No suffix rules.
- Words are found inside identifiers: letter runs are cut at digits, `_`, `-`, punctuation
  and camelCase boundaries, and only whole pieces count.
- Exceptions: the inline `spelling: allow` marker (files and commit messages), the public
  `allow.txt` for public repositories, and a private allow file passed by `--private-allow`
  or `AMERICAN_SPELLING_PRIVATE_ALLOW`. Entries are `<owner/repo> <path-glob> <word>` under
  a reason comment, selected by `--repo-slug` or the `origin` remote.
- `check-allow-public.py`: fails unless every repository named in `allow.txt` is public.
- `--all` audit mode (report only), `--words`, `--version`.
- Exit 2 for a missing base ref, a shallow clone, no merge-base, or a malformed word list
  or allow file, so a misconfigured run can never read as a pass.
- Test suite on real git fixtures, with mutation checks, run on Linux and Windows.

[Unreleased]: https://github.com/bilbospocketses/american-spelling/compare/v1.1.2...HEAD
[1.1.2]: https://github.com/bilbospocketses/american-spelling/compare/v1.1.1...v1.1.2
[1.1.1]: https://github.com/bilbospocketses/american-spelling/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/bilbospocketses/american-spelling/compare/v1.0.3...v1.1.0
[1.0.3]: https://github.com/bilbospocketses/american-spelling/compare/v1.0.2...v1.0.3
[1.0.2]: https://github.com/bilbospocketses/american-spelling/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/bilbospocketses/american-spelling/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/bilbospocketses/american-spelling/releases/tag/v1.0.0
