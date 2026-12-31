#!/usr/bin/env python3
"""Tests for check-american-spelling.py, the American spelling gate.

WHAT THIS PINS, and the direction in which each defect would read as a pass:

  * an ADDED line with a British word fails, named as path:line: word -> american,
    and the line number is the line in the new file;
  * text that was already there is NOT scanned: an untouched British line in a
    file the branch edits, a line the branch REMOVES, a file the branch only
    RENAMES, and a line main deleted after the branch point (a diff against
    main's tip instead of the merge-base would blame the branch for it);
  * identifiers are cut into words: COLOURS, colour_for, bgColour, my-colour,
    HTMLColour and a word between digits are all found;
  * the words a suffix rule would flag are not: promise, exercise, otherwise,
    precise, enterprise, surprise, advise, revise, comprise, expertise, rise,
    wise, licensed, analyses (the American plural of analysis), cancellation,
    parameter, programmer, greyhound, four, hour, more;
  * the substring stems (the `substring` lines of words.txt) are found inside
    a compound with no separator -- colourpick, bgcolourx, savoury, and in a
    commit message -- reported as `<piece> (contains <stem>) -> <american>`,
    and never inside an American word (glamour, colorpick, paramour, flour);
    an allow entry naming the stem or the whole piece skips a substring hit,
    an entry naming another piece does not, and the marker skips it too; a
    stem inside an American spelling of the list is exit 2;
  * the marker `spelling: allow` skips its line, in a file and in a commit
    message; an allow entry (public allow.txt, or the private file named by
    --private-allow or $AMERICAN_SPELLING_PRIVATE_ALLOW) skips a word only for
    the repository its slug names (--repo-slug, else the origin remote URL),
    only on the paths its glob matches, never in a commit message; with no
    slug no entry applies and stderr says so; an entry with no reason, a
    malformed line, a word not in the list, a word that is not lower-case
    letters only (my_colour, bgColour: no piece can ever equal it), and a named
    private file that does not exist, are exit 2 rather than a silent no-op;
  * an unusual commit message or path hides nothing: a 0x1e in a message, a
    textconv filter on a file, a space in a path (git ends that header line
    with a tab); a file .gitattributes marks as binary is not read, as documented;
  * the git settings log.showSignature and i18n.logOutputEncoding change nothing:
    a signature is not read as message text, and no message is hidden;
  * a path that the output's encoding cannot hold is printed escaped, and the exit
    code stays the one of the table, also with no standard output at all;
  * no git on the PATH, and a word list or allow file that is not UTF-8, are
    exit 2 with BLOCKED, never the exit 1 of a finding;
  * check-allow-public.py passes only a 200 with "private": false, and fails
    a private repo, a 404, a rate limit or a network error (the API is mocked:
    the suite stays offline); without a gate script it can load it is exit 2;
    with GITHUB_TOKEN set it asks with that token, which makes nothing pass that
    is not public and never stands in the output; a refusal is printed with
    GitHub's reason;
  * the word list is the data file (words.txt, or --words): a word it lists is
    found, a word it does not list is not, and a malformed, duplicated,
    self-mapping, empty or missing list is exit 2;
  * the gate's own files are skipped only in the gate's own repository; a
    consumer's files that happen to share their names are scanned;
  * a commit message with a British word fails; the base and main commits carry
    British messages, so a gate reading messages over all history (not
    merge-base..HEAD) fails every clean scenario; a branch that MERGES main is
    flagged for its own lines and messages and never for main's;
  * a base ref that does not resolve is exit 2, and so is a SHALLOW clone --
    with no merge-base (it would compare against nothing) and with one whose
    parents are cut off (it would read history down to the cut);
  * --all scans every tracked text file and skips binary files: findings exit 0,
    setup errors exit 2;
  * MUTANTS: the gate is loaded by path and broken on purpose -- no camelCase
    cut, `_` or `-` kept inside a word, substring matching instead of whole
    words, the substring stems ignored, context and removed lines counted as
    added, the diff taken from main's tip, commit messages read over all
    history or cut at a 0x1e, signatures shown, messages in the encoding of
    the git settings, textconv filters on, the tab after a path kept -- and
    each mutant must turn at least one of these cases red.
    A green suite is then evidence that the cases are sensitive to the gate,
    not merely compatible with it.

Every fixture is a real git repository under this run's temp root, removed on
exit; the base is a real ref (refs/remotes/origin/main), because the gate reads
it with git.

Stdlib only, Python 3. ASCII only.

Run:  python tests/run_tests.py
Exit: 0 all passed, 1 any failure.
"""
import atexit
import contextlib
import http.client
import http.server
import importlib.util
import io
import json
import os
import pathlib
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, ".."))
GATE = os.path.join(REPO, "check-american-spelling.py")
WORDS = os.path.join(REPO, "words.txt")

# One temp root for the whole run, removed on every normal exit path. Set before
# anything below can create a temp path, so every mkdtemp lands inside it.
TMP_ROOT = tempfile.mkdtemp(prefix="american-spelling-tests-")
tempfile.tempdir = TMP_ROOT


def _make_writable_and_retry(func, path, _exc):
    os.chmod(path, stat.S_IWRITE)  # git writes read-only object files; Windows refuses to delete them
    func(path)


def _cleanup():
    tempfile.tempdir = None
    if sys.version_info >= (3, 12):
        shutil.rmtree(TMP_ROOT, onexc=_make_writable_and_retry)
    else:
        shutil.rmtree(TMP_ROOT, onerror=_make_writable_and_retry)


atexit.register(_cleanup)

# A private allow file named by the environment of the machine running the suite must not
# leak into any case; the cases that test the variable set it explicitly.
PRIVATE_ENV = "AMERICAN_SPELLING_PRIVATE_ALLOW"
os.environ.pop(PRIVATE_ENV, None)
os.environ.pop("GITHUB_TOKEN", None)  # the same holds for a token: no case may send a real one

RESULTS = []


def check(name, condition, detail=""):
    RESULTS.append((name, bool(condition), detail))


def load(modname, path=GATE):
    spec = importlib.util.spec_from_file_location(modname, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git(repo, *args):
    p = subprocess.run(["git", "-C", repo] + list(args), capture_output=True)
    if p.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), p.stderr.decode("utf-8", "replace")))
    return p.stdout.decode("utf-8", "replace")


def in_tmp_root(path):
    """PATH relative to this run's temp root. Every fixture write goes through it, so a
    test can never write outside TMP_ROOT -- it raises instead."""
    rel = os.path.relpath(os.path.abspath(path), TMP_ROOT)
    if rel == os.pardir or rel.startswith(os.pardir + os.sep) or os.path.isabs(rel):
        raise RuntimeError("refusing to write outside the test temp root: %r" % path)
    return rel


def write(repo, rel, text, mode="w"):
    """Write TEXT (str or bytes) to REPO/REL, which must lie inside the temp root."""
    inside = in_tmp_root(os.path.join(repo, rel))
    assert tempfile.gettempdir() == TMP_ROOT, "tempfile.tempdir no longer points at the run's root"
    os.makedirs(os.path.join(tempfile.gettempdir(), os.path.dirname(inside)), exist_ok=True)
    if isinstance(text, bytes):
        with open(os.path.join(tempfile.gettempdir(), inside), "wb") as fh:
            fh.write(text)
    else:
        with open(os.path.join(tempfile.gettempdir(), inside), mode, encoding="utf-8",
                  newline="\n") as fh:
            fh.write(text)


BASE_MESSAGE = "base: organise the neighbour list"
MAIN_MESSAGE = "main: normalise the centre handling"
OLD_WORDS = ("organise", "neighbour", "normalise", "centre", "favourite", "colour")


def new_repo(base_files):
    """A repo whose first commit is the base, marked as refs/remotes/origin/main,
    with branch `feat` checked out on it. Returns the repo path."""
    repo = tempfile.mkdtemp(prefix="spell-")
    subprocess.run(["git", "-C", repo, "init", "-q", "-b", "main"], check=True, capture_output=True)
    for key, val in (("user.email", "t@example.invalid"), ("user.name", "t"),
                     ("commit.gpgsign", "false"), ("tag.gpgsign", "false"),
                     ("core.hooksPath", os.devnull), ("core.autocrlf", "false")):
        git(repo, "config", key, val)
    for rel, text in base_files.items():
        write(repo, rel, text)
    git(repo, "add", ".")
    # A BRITISH message on purpose: the base is not the branch's, so a gate that read commit
    # messages over all history (not merge-base..HEAD) turns every exit-0 scenario red.
    git(repo, "commit", "-q", "--allow-empty", "-m", BASE_MESSAGE)
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "checkout", "-q", "-b", "feat")
    return repo


def commit(repo, msg, files=None, remove=(), rename=()):
    for rel, text in (files or {}).items():
        write(repo, rel, text)
    for rel in remove:
        git(repo, "rm", "-q", rel)
    for old, new in rename:
        os.makedirs(os.path.dirname(os.path.join(repo, new)), exist_ok=True)
        git(repo, "mv", old, new)
    git(repo, "add", ".")
    git(repo, "commit", "-q", "--allow-empty", "-m", msg)


def run_cli(repo, *extra, gate=GATE, cwd=None, env=None):
    args = [sys.executable, gate] + (["--repo", repo] if repo is not None else []) + list(extra)
    p = subprocess.run(args, capture_output=True, cwd=cwd, env=env)
    return p.returncode, p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")


def run_mod(mod, repo, *extra):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = mod.main(["--repo", repo] + list(extra))
    return code, out.getvalue()


def findings(out):
    """The `where: word -> american` lines of a gate run."""
    return [ln.strip() for ln in out.splitlines() if " -> " in ln and not ln.startswith("  top:")]


# ---- the scenarios, each a function of a gate runner --------------------------
# Each returns [(label, ok, detail)], so the same scenario runs against the real
# gate (as a CLI) and against every mutant (in process). A scenario's repository
# is built ONCE (cached) and only read by every run after it: the gate never
# writes to the repository it checks, and git setup is the slow part.

_REPOS = {}


def cached(build):
    if build not in _REPOS:
        _REPOS[build] = build()
    return _REPOS[build]


def _build_added():
    repo = new_repo({"a.txt": "nothing here\n"})
    commit(repo, "add text", {"a.txt": "nothing here\nthe colour of the sky\n",
                              "docs-x/new.md": "# Title\n\nOur favourite behaviour.\n"})
    return repo


def sc_added_flagged(run):
    code, out = run(cached(_build_added))
    got = findings(out)
    return [("added British words fail (exit 1)", code == 1, out),
            ("...named path:line: word -> american, the line in the NEW file",
             "a.txt:2: colour -> color" in got and "docs-x/new.md:3: favourite -> favorite" in got
             and "docs-x/new.md:3: behaviour -> behavior" in got, got)]


def _build_untouched():
    repo = new_repo({"old.txt": "line one\nthe colour stays\nline three\n"})
    commit(repo, "edit around the old text",
           {"old.txt": "line one\nthe colour stays\nline three\nline four is new\n"})
    return repo


def sc_untouched_not_flagged(run):
    code, out = run(cached(_build_untouched))
    return [("an untouched British line in an edited file is not scanned (exit 0)",
             code == 0 and not findings(out), out)]


def _build_removed():
    repo = new_repo({"gone.txt": "keep\nthe behaviour goes\n"})
    commit(repo, "drop a line", {"gone.txt": "keep\n"})
    return repo


def sc_removed_not_flagged(run):
    code, out = run(cached(_build_removed))
    return [("a British line the branch REMOVES is not scanned (exit 0)",
             code == 0 and not findings(out), out)]


def _build_renamed():
    repo = new_repo({"move.txt": "the honour of moving\nand more lines\nso the rename\nis detected\n"})
    commit(repo, "move a file", rename=(("move.txt", "moved/move.txt"),))
    return repo


def sc_renamed_not_flagged(run):
    code, out = run(cached(_build_renamed))
    return [("a file the branch only RENAMES is not scanned (exit 0)",
             code == 0 and not findings(out), out)]


def _build_main_moved():
    # main deletes a British line AFTER the branch point; the branch still has it.
    # Diffed from main's tip, that line reads as ADDED by the branch.
    repo = new_repo({"shared.txt": "alpha\nthe neighbour line\nomega\n"})
    commit(repo, "branch work", {"branch.txt": "plain\n"})
    git(repo, "checkout", "-q", "main")
    commit(repo, MAIN_MESSAGE, {"shared.txt": "alpha\nomega\n"})
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "checkout", "-q", "feat")
    return repo


def sc_main_moved(run):
    code, out = run(cached(_build_main_moved))
    return [("a line main deleted after the branch point is not blamed on the branch (exit 0)",
             code == 0 and not findings(out), out)]


def _build_merges_main():
    # The branch works, main moves on (British lines AND a British message), the branch
    # merges main, then works again. The merge-base is now main's tip: main's lines and
    # messages are behind it; the branch's, before and after the merge, are not.
    repo = new_repo({"shared.txt": "alpha\n"})
    commit(repo, "feat: first branch work", {"b1.txt": "plain\n"})
    git(repo, "checkout", "-q", "main")
    commit(repo, MAIN_MESSAGE, {"m.txt": "the favourite colour\n"})
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "checkout", "-q", "feat")
    git(repo, "merge", "-q", "--no-ff", "--no-edit", "main")
    commit(repo, "feat: tidy the behaviour", {"b2.txt": "the grey cat\n"})
    return repo


def sc_merges_main(run):
    code, out = run(cached(_build_merges_main))
    got = findings(out)
    return [("branch merges main: the branch's British words fail (exit 1)", code == 1, out),
            ("branch merges main: the branch's added line is flagged", "b2.txt:1: grey -> gray" in got, got),
            ("branch merges main: the branch's commit message is flagged",
             any(re.match(r"commit [0-9a-f]{10}:1: behaviour -> behavior", g) for g in got), got),
            ("branch merges main: main's added lines are not flagged",
             not any(g.startswith("m.txt:") for g in got), got),
            ("branch merges main: main's and the base's commit messages are not flagged",
             not any(w in g for g in got for w in OLD_WORDS), got),
            ("branch merges main: exactly those two findings", len(got) == 2, got)]


IDENT_LINES = ("COLOURS = 1\n", "def colour_for(x): pass\n", "bgColour = 2\n",
               ".my-colour { }\n", "HTMLColour = 3\n", "x1colour2 = 4\n")


def _build_identifiers():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "identifiers", {"ids.py": "".join(IDENT_LINES)})
    return repo


def sc_identifiers(run):
    code, out = run(cached(_build_identifiers))
    got = findings(out)
    want = ["ids.py:1: COLOURS -> COLORS", "ids.py:2: colour -> color", "ids.py:3: Colour -> Color",
            "ids.py:4: colour -> color", "ids.py:5: Colour -> Color", "ids.py:6: colour -> color"]
    rows = [("identifiers: all six shapes fail (exit 1)", code == 1, out)]
    for w in want:
        rows.append(("identifiers: %s" % w, w in got, got))
    return rows


FALSE_POSITIVES = ("promise exercise otherwise precise enterprise surprise advise revise comprise "
                   "expertise rise wise licensed analyses cancellation parameter programmer greyhound "
                   "four hour more there where were tour your colorful behavior gray center "
                   "Promise_Exercise otherwiseMode glamour glamorous colorpick bgcolorx savory "
                   "armory flour detour paramour troubadour honorific odorless analog math")


def _build_false_positives():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "plain American text", {"fp.txt": FALSE_POSITIVES + "\n"})
    return repo


def sc_false_positives(run):
    code, out = run(cached(_build_false_positives))
    return [("words a suffix or substring rule would flag are not flagged (exit 0)",
             code == 0 and not findings(out), out)]


def _build_marker():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "quoted", {"q.py": "x = 'colour'  # spelling: allow\n",
                            "q.md": "He wrote \"colour\". <!-- spelling: allow -->\n"
                                    "Spelling: Allow the verbatim honour quote\n"})
    return repo


def sc_marker(run):
    code, out = run(cached(_build_marker))
    return [("the inline marker skips its line, any syntax, any case (exit 0)",
             code == 0 and not findings(out), out)]


def _build_commit_message():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "fix: normalise the colour handling\n\nBody line with whilst.\n", {"c.txt": "c\n"})
    commit(repo, "docs: quote the old name centre (spelling: allow)", {"d.txt": "d\n"})
    return repo


def sc_commit_message(run):
    code, out = run(cached(_build_commit_message))
    got = findings(out)
    return [("a commit message with British words fails (exit 1)", code == 1, out),
            ("...each named commit <sha>:<line>",
             any(re.match(r"commit [0-9a-f]{10}:1: normalise -> normalize", g) for g in got)
             and any(re.match(r"commit [0-9a-f]{10}:3: whilst -> while", g) for g in got), got),
            ("...and the marker skips a message line", not any("centre" in g for g in got), got)]


COMPOUND_LINES = ("colourpick = 1\n", "bgcolourx = 2\n", "the savoury dish\n",
                  "x = 'colourpick'  # spelling: allow\n", "colorpick glamour savory\n")


def _build_compounds():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "feat: add the colourpicker", {"comp.py": "".join(COMPOUND_LINES)})
    return repo


def sc_compounds(run):
    code, out = run(cached(_build_compounds))
    got = findings(out)
    want = ["comp.py:1: colourpick (contains colour) -> colorpick",
            "comp.py:2: bgcolourx (contains colour) -> bgcolorx",
            "comp.py:3: savoury (contains savour) -> savory"]
    rows = [("compounds: a substring stem inside a compound fails (exit 1)", code == 1, out)]
    for w in want:
        rows.append(("compounds: %s" % w, w in got, got))
    rows.append(("compounds: a commit message compound is flagged",
                 any(re.match(r"commit [0-9a-f]{10}:1: colourpicker \(contains colour\) -> "
                              r"colorpicker$", g) for g in got), got))
    rows.append(("compounds: the marker skips a substring hit, American words are not hit "
                 "(exactly four findings)", len(got) == 4, got))
    return rows


def _build_message_separator():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "docs: plain subject\n\nplain \x1e then the colour\nand whilst\n", {"c.txt": "c\n"})
    commit(repo, "docs: a later one, grey", {"d.txt": "d\n"})
    return repo


def sc_message_separator(run):
    code, out = run(cached(_build_message_separator))
    got = findings(out)
    return [("a 0x1e in a commit message hides nothing after it (exit 1, three findings)",
             code == 1 and len(got) == 3, out),
            ("...each named with its own commit and line",
             any(re.match(r"commit [0-9a-f]{10}:3: colour -> color", g) for g in got)
             and any(re.match(r"commit [0-9a-f]{10}:4: whilst -> while", g) for g in got)
             and any(re.match(r"commit [0-9a-f]{10}:1: grey -> gray", g) for g in got), got)]


def _build_signed_message():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "docs: the colour", {"c.txt": "c\n"})
    # A signed commit without a key: git shows whatever the signature program says. This one
    # is Python, which knows none of gpg's options and says so.
    raw = git(repo, "cat-file", "commit", "HEAD")
    head, _, message = raw.partition("\n\n")
    write(repo, ".git/signed", head + "\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n AAAA\n"
                               " -----END PGP SIGNATURE-----\n\n" + message)
    sha = git(repo, "hash-object", "-t", "commit", "-w", "--no-filters",
              os.path.join(repo, ".git", "signed")).strip()
    git(repo, "update-ref", "refs/heads/feat", sha)
    git(repo, "config", "gpg.program", pathlib.Path(sys.executable).as_posix())
    git(repo, "config", "log.showSignature", "true")
    return repo


def sc_signed_message(run):
    repo = cached(_build_signed_message)
    code, out = run(repo)
    shown = git(repo, "log", "-1", "--format=%H%n%B", "HEAD")
    sha = git(repo, "rev-parse", "HEAD").strip()
    return [("fixture: git does show text of the signature program before the message",
             not shown.startswith(sha) and sha in shown, shown),
            ("log.showSignature: the signature is not read as message text (exit 1, one finding)",
             code == 1 and findings(out) == ["commit %s:1: colour -> color" % sha[:10]], out)]


def _build_message_encoding():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "docs: the colour", {"c.txt": "c\n"})
    git(repo, "config", "i18n.logOutputEncoding", "UTF-16")
    return repo


def sc_message_encoding(run):
    repo = cached(_build_message_encoding)
    code, out = run(repo)
    sha = git(repo, "rev-parse", "HEAD").strip()
    return [("i18n.logOutputEncoding hides no commit message (exit 1)",
             code == 1 and findings(out) == ["commit %s:1: colour -> color" % sha[:10]], out)]


def _build_textconv():
    repo = new_repo({".gitattributes": "*.up diff=hide\n", "a.up": "plain\n"})
    git(repo, "config", "diff.hide.textconv", "echo hidden")
    commit(repo, "edit a filtered file", {"a.up": "plain\nthe colour\n"})
    return repo


def sc_textconv(run):
    code, out = run(cached(_build_textconv))
    return [("a textconv filter does not hide an added line (exit 1)",
             code == 1 and findings(out) == ["a.up:2: colour -> color"], out)]


def _build_space_path():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "a path with a space", {"doc dir/has space.txt": "the colour\n"})
    return repo


def sc_space_path(run):
    code, out = run(cached(_build_space_path))
    return [("a path with a space is named without git's trailing tab (exit 1)",
             code == 1 and findings(out) == ["doc dir/has space.txt:1: colour -> color"], out)]


SCENARIOS = (sc_message_separator, sc_signed_message, sc_message_encoding, sc_textconv, sc_space_path,
             sc_added_flagged, sc_untouched_not_flagged, sc_removed_not_flagged,
             sc_renamed_not_flagged, sc_main_moved, sc_merges_main, sc_identifiers, sc_false_positives,
             sc_marker, sc_commit_message, sc_compounds)


def run_scenarios(run, prefix):
    rows = []
    for sc in SCENARIOS:
        try:
            rows += sc(run)
        except Exception as exc:  # a crashing scenario is a failed row, never a pass
            rows.append(("%s raised %s" % (sc.__name__, type(exc).__name__), False, repr(exc)))
    return [(prefix + label, ok, detail) for label, ok, detail in rows]


def test_real_gate():
    for label, ok, detail in run_scenarios(run_cli, ""):
        check(label, ok, detail)


# ---- the cases that are not scenarios -----------------------------------------

def run_cli_split(repo, *extra, gate=GATE):
    """(exit code, stdout, stderr) of a gate run."""
    args = [sys.executable, gate] + (["--repo", repo] if repo is not None else []) + list(extra)
    p = subprocess.run(args, capture_output=True)
    return p.returncode, p.stdout.decode("utf-8", "replace"), p.stderr.decode("utf-8", "replace")


def allow_file(text):
    """A test-only allow file holding TEXT, outside every fixture repository."""
    folder = tempfile.mkdtemp(prefix="allow-")
    write(folder, "allow.txt", text)
    return os.path.join(folder, "allow.txt")


ACME_ALLOW = ("# the lib's own draw() keyword\n"
              "acme/widgets lib/** colour\n"
              "\n"
              "# another repository's identifier: never applies to acme/widgets\n"
              "other/repo other/** colour\n")


def _build_draw():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "external identifier", {
        "lib/draw.py": "draw(colour=1)\ndraw(colour=2)\n",
        "other/draw.py": "draw(colour=3)\n"})
    return repo


def test_allow_slug():
    repo = cached(_build_draw)
    allow = allow_file(ACME_ALLOW)
    code, out = run_cli(repo, "--allow-file", allow, "--repo-slug", "acme/widgets")
    check("allow: the scanned repo's entry skips its glob's paths, another path is not skipped, and "
          "another repo's entry for that path is ignored (exit 1, one finding)",
          code == 1 and findings(out) == ["other/draw.py:1: colour -> color"], out)
    code, out = run_cli(repo, "--allow-file", allow, "--repo-slug", "ACME/Widgets")
    check("allow: slugs match case-insensitively",
          code == 1 and findings(out) == ["other/draw.py:1: colour -> color"], out)
    code, out = run_cli(repo, "--allow-file", allow, "--repo-slug", "other/repo")
    check("allow: under another slug, only that slug's entries apply",
          code == 1 and findings(out) == ["lib/draw.py:1: colour -> color",
                                          "lib/draw.py:2: colour -> color"], out)
    code, out = run_cli(repo, "--allow-file", allow, "--repo-slug", "nobody/else")
    check("allow: a slug with no entries allows nothing (three findings)",
          code == 1 and len(findings(out)) == 3, out)
    code, out = run_cli(repo, "--repo-slug", "not-a-slug")
    check("--repo-slug that is not owner/repo is exit 2", code == 2 and "not-a-slug" in out, out)


def test_allow_slug_from_remote():
    allow = allow_file(ACME_ALLOW)
    for url in ("https://github.com/acme/widgets.git", "https://github.com/acme/widgets",
                "git@github.com:acme/widgets.git", "ssh://git@github.com/acme/widgets.git",
                "http://127.0.0.1:8080/git/acme/widgets", "gh:acme/widgets",
                "[::1]:acme/widgets.git", "git@[::1]:acme/widgets"):
        repo = _build_draw()
        git(repo, "remote", "add", "origin", url)
        code, out, err = run_cli_split(repo, "--allow-file", allow)
        check("slug derived from the origin remote %s" % url,
              code == 1 and findings(out) == ["other/draw.py:1: colour -> color"]
              and "acme/widgets" in out and "note" not in err, out + err)
    repo = _build_draw()
    git(repo, "remote", "add", "origin", "https://github.com/acme/widgets.git")
    code, out = run_cli(repo, "--allow-file", allow, "--repo-slug", "other/repo")
    check("--repo-slug overrides the slug in the origin remote",
          code == 1 and findings(out) == ["lib/draw.py:1: colour -> color",
                                          "lib/draw.py:2: colour -> color"], out)
    repo = cached(_build_draw)  # no origin remote at all
    code, out, err = run_cli_split(repo, "--allow-file", allow)
    check("no --repo-slug and no origin remote: no entry applies, and stderr says so",
          code == 1 and len(findings(out)) == 3 and "no allow-file entry applies" in err, out + err)
    for url in ("not a url", "/srv/git/acme/widgets", "../acme/widgets", "C:/git/acme/widgets",
                "file:///srv/git/acme/widgets"):
        repo = _build_draw()
        git(repo, "remote", "add", "origin", url)
        code, out, err = run_cli_split(repo, "--allow-file", allow)
        check("an origin remote that names no host (%s) gives no slug: no entry applies, and "
              "stderr says so" % url,
              code == 1 and len(findings(out)) == 3 and "no allow-file entry applies" in err, out + err)


def test_allow_file_errors():
    repo = cached(_build_draw)
    for label, text, needle in (
            ("an entry with no `#` reason above it", "acme/widgets lib/** colour\n", "reason"),
            ("a blank line between the reason and the entry", "# why\n\nacme/widgets lib/** colour\n",
             "reason"),
            ("a word the list does not know", "# why\nacme/widgets lib/** promise\n", "promise"),
            ("a word with `_` in it", "# why\nacme/widgets lib/** my_colour\n", "my_colour"),
            ("a word with `-` in it", "# why\nacme/widgets lib/** my-colour\n", "my-colour"),
            ("a word with a digit in it", "# why\nacme/widgets lib/** colour2\n", "colour2"),
            ("a camelCase word", "# why\nacme/widgets lib/** bgColour\n", "bgColour"),
            ("an upper-case word", "# why\nacme/widgets lib/** COLOUR\n", "COLOUR"),
            ("an entry with no slug", "# why\nlib/** colour\n", "owner/repo"),
            ("an entry with four fields", "# why\nacme/widgets lib/** colour extra\n", "owner/repo"),
            ("a slug that is not owner/repo", "# why\nacme lib/** colour\n", "slug")):
        code, out = run_cli(repo, "--allow-file", allow_file(text), "--repo-slug", "acme/widgets")
        check("allow file: %s is exit 2" % label, code == 2 and needle in out, out)
    code, out = run_cli(repo, "--allow-file", os.path.join(TMP_ROOT, "no-such-allow.txt"))
    check("allow file: a missing file is exit 2, named", code == 2 and "no-such-allow" in out, out)
    # An entry for ANOTHER repository is still validated: a bad line fails every consumer.
    code, out = run_cli(repo, "--allow-file", allow_file("# why\nother/repo ** promise\n"),
                        "--repo-slug", "acme/widgets")
    check("allow file: a bad entry for another repository is still exit 2", code == 2, out)


def test_allow_space_path():
    repo = cached(_build_space_path)
    for glob in ("doc?dir/has?space.txt", "**/*.txt"):
        code, out = run_cli(repo, "--allow-file", allow_file("# why\nacme/w %s colour\n" % glob),
                            "--repo-slug", "acme/w")
        check("allow: the glob %s matches a path with a space (exit 0)" % glob,
              code == 0 and not findings(out), out)


def test_allow_never_in_commit_messages():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "config: keep the colour keyword", {"a.txt": "colour\n"})
    code, out = run_cli(repo, "--allow-file", allow_file("# reason\nacme/widgets ** colour\n"),
                        "--repo-slug", "acme/widgets")
    got = findings(out)
    check("an allow entry skips files but never a commit message",
          code == 1 and len(got) == 1 and re.match(r"commit [0-9a-f]{10}:1: colour -> color", got[0]),
          got)


def test_allow_substring():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "compounds", {"lib/a.py": "colourpick = 1\n", "lib/b.py": "bgcolourx = 2\n",
                               "lib/d.py": "the savoury dish\n", "other/c.py": "colourpick = 3\n",
                               "other/e.py": "colourpick = 4  # spelling: allow\n"})
    allow = allow_file("# the stem\nacme/w lib/a.py colour\n"
                       "# the whole piece\nacme/w lib/b.py bgcolourx\n"
                       "# a stem the whole-word list does not hold\nacme/w lib/d.py savour\n"
                       "# another piece: never applies to colourpick\nacme/w other/** colourwheel\n")
    code, out = run_cli(repo, "--allow-file", allow, "--repo-slug", "acme/w")
    check("allow: an entry naming the stem or the whole piece skips a substring hit; an entry "
          "naming another piece does not, and the marker skips its line (one finding)",
          code == 1 and findings(out) == ["other/c.py:1: colourpick (contains colour) -> colorpick"],
          out)
    code, out = run_cli(repo, "--allow-file", allow, "--repo-slug", "acme/other")
    check("allow: substring entries apply only to their repository (four findings)",
          code == 1 and len(findings(out)) == 4, out)
    code, out = run_cli(repo, "--allow-file", allow_file("# why\nacme/w ** colourwash\n"),
                        "--repo-slug", "acme/w")
    check("allow file: a word containing a stem is a valid entry (exit 1, not 2)", code == 1, out)
    code, out = run_cli(repo, "--allow-file", allow_file("# why\nacme/w ** glamour\n"),
                        "--repo-slug", "acme/w")
    check("allow file: a word neither listed nor containing a stem is exit 2",
          code == 2 and "glamour" in out, out)


def test_bundled_allow():
    gate = load("_spell_bundled")
    words, stems = gate.load_word_file(WORDS)
    entries = gate.load_allow(os.path.join(REPO, "allow.txt"), words, stems)
    ws = set((e[2], e[3]) for e in entries if e[0] == "bilbospocketses/ws-scrcpy-web")
    check("bundled allow.txt parses against words.txt and holds the classified ws-scrcpy-web entries",
          len(entries) == 51 and len(ws) == 30
          and ("src/common/ScanMessage.ts", "cancelled") in ws
          and ("src/server/pairing/qr.ts", "centred") in ws
          and ("src/app/player/h265-utils.ts", "colour") in ws
          and set(e for e in ws if e[0] == "THIRD-PARTY-NOTICES.md")
          == {("THIRD-PARTY-NOTICES.md", w) for w in ("licence", "labelled", "maths")}, sorted(ws))
    aa = set((e[2], e[3]) for e in entries if e[0] == "bilbospocketses/abs-app")
    kt = "android/app/src/main/java/com/audiobookshelf/app/managers/"
    check("bundled allow.txt holds the seventeen abs-app entries",
          aa == {("THIRD-PARTY-NOTICES.md", "licence"), ("THIRD-PARTY-NOTICES.md", "colour"),
                 ("THIRD-PARTY-NOTICES.md", "acknowledgement"), ("THIRD-PARTY-NOTICES.md", "grey"),
                 ("scripts/third-party-parts.json", "licence"),
                 ("scripts/third-party-parts.json", "colour"),
                 ("scripts/third-party-parts.json", "acknowledgement"),
                 ("%sDownloadItemManager.kt" % kt, "cancelled"),
                 ("%sInternalDownloadManager.kt" % kt, "cancelled")}
          | {("strings/fr.json", w) for w in
             ("synchronisation", "initialisation", "initialise", "utiliser", "initialiser", "utilise",
              "utilisation", "synchroniser")}, sorted(aa))
    sf = set((e[2], e[3]) for e in entries if e[0] == "bilbospocketses/streamflex")
    check("bundled allow.txt holds the four streamflex entries",
          sf == {("src/external/nanosvg.h", "grey"),
                 ("design/research/overlay/13-injection-engineering.md", "dialogue"),
                 ("design/research/overlay/21-services-majors-a.md", "dialogue"),
                 ("design/research/overlay/24-linux-full-firefox.md", "endeavouros")}, sorted(sf))
    check("bundled allow.txt names no repository but the public ws-scrcpy-web, streamflex and abs-app",
          set(e[0] for e in entries) == {"bilbospocketses/ws-scrcpy-web",
                                         "bilbospocketses/streamflex",
                                         "bilbospocketses/abs-app"}, entries)
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "scan events", {"src/common/ScanMessage.ts": "type: 'scan.cancelled';\n",
                                 "src/other.ts": "type: 'scan.cancelled';\n"})
    code, out = run_cli(repo, "--repo-slug", "bilbospocketses/ws-scrcpy-web")
    check("the bundled allow.txt is read by default: an entry's path may use its word, "
          "another path may not",
          code == 1 and findings(out) == ["src/other.ts:1: cancelled -> canceled"], out)
    code, out = run_cli(repo, "--repo-slug", "bilbospocketses/other")
    check("...and no other repository may", code == 1 and len(findings(out)) == 2, out)


PRIVATE_ALLOW = "# a private repo's fixed identifier\nacme/secret lib/** colour\n"


def test_private_allow():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "identifiers", {"lib/a.py": "colour = 1\n", "pub/b.py": "grey = 1\n",
                                 "other/c.py": "colour = 2\n"})
    public = allow_file("# a public identifier\nacme/secret pub/** grey\n")
    private = allow_file(PRIVATE_ALLOW)
    code, out = run_cli(repo, "--allow-file", public, "--private-allow", private,
                        "--repo-slug", "acme/secret")
    check("--private-allow: public and private entries both apply (one finding left)",
          code == 1 and findings(out) == ["other/c.py:1: colour -> color"], out)
    code, out = run_cli(repo, "--allow-file", public, "--repo-slug", "acme/secret")
    check("without the private file its entries do not apply",
          code == 1 and sorted(findings(out)) == ["lib/a.py:1: colour -> color",
                                                  "other/c.py:1: colour -> color"], out)
    code, out = run_cli(repo, "--private-allow", private, "--repo-slug", "acme/other")
    check("--private-allow: entries for another slug do not apply",
          code == 1 and len(findings(out)) == 3, out)
    code, out = run_cli(repo, "--private-allow", os.path.join(TMP_ROOT, "no-private.txt"))
    check("--private-allow <missing path> is exit 2, named", code == 2 and "no-private" in out, out)
    code, out = run_cli(repo, "--private-allow", allow_file("acme/secret lib/** colour\n"))
    check("--private-allow: an entry with no reason is exit 2", code == 2 and "reason" in out, out)

    env = dict(os.environ)
    env[PRIVATE_ENV] = private
    code, out = run_cli(repo, "--repo-slug", "acme/secret", env=env)
    check("$%s names the private file when --private-allow is not given" % PRIVATE_ENV,
          code == 1 and sorted(findings(out)) == ["other/c.py:1: colour -> color",
                                                  "pub/b.py:1: grey -> gray"], out)
    env[PRIVATE_ENV] = os.path.join(TMP_ROOT, "no-private.txt")
    code, out = run_cli(repo, "--repo-slug", "acme/secret", env=env)
    check("$%s naming a missing file is exit 2" % PRIVATE_ENV, code == 2 and "no-private" in out, out)
    code, out = run_cli(repo, "--repo-slug", "acme/secret", "--private-allow", private, env=env)
    check("--private-allow wins over $%s" % PRIVATE_ENV, code == 1 and len(findings(out)) == 2, out)
    env[PRIVATE_ENV] = ""
    code, out = run_cli(repo, "--repo-slug", "acme/secret", env=env)
    check("$%s empty: no private file is read" % PRIVATE_ENV, code == 1 and len(findings(out)) == 3, out)
    code, out = run_cli(repo, "--repo-slug", "acme/secret")
    check("$%s unset: no private file is read" % PRIVATE_ENV, code == 1 and len(findings(out)) == 3, out)


def _fake_fetcher(table):
    def fetcher(slug):
        answer = table[slug]
        if isinstance(answer, Exception):
            raise answer
        return answer
    return fetcher


def test_allow_public_check():
    checker = load("_allow_public", os.path.join(REPO, "check-allow-public.py"))
    allow = allow_file("# a\npub/one ** colour\npub/one lib/** grey\n"
                       "# b\npriv/two ** colour\n# c\ngone/three ** colour\n")
    table = {"pub/one": (200, {"private": False}), "priv/two": (200, {"private": True}),
             "gone/three": (404, None)}
    fetcher = _fake_fetcher(table)
    check("public check: a 200 with private false is public",
          checker.verdict("pub/one", fetcher) == "public")
    check("public check: a 200 with private true is not public",
          checker.verdict("priv/two", fetcher) == "not-public")
    check("public check: a 404 (private or missing) is not public",
          checker.verdict("gone/three", fetcher) == "not-public")
    check("public check: a 403 (rate limit) is an error, never a pass",
          checker.verdict("x/y", _fake_fetcher({"x/y": (403, None)})).startswith("error"))
    check("public check: a 200 with no `private` field is an error, never a pass",
          checker.verdict("x/y", _fake_fetcher({"x/y": (200, {})})).startswith("error"))
    check("public check: a network failure is an error",
          checker.verdict("x/y", _fake_fetcher({"x/y": OSError("offline")})).startswith("error"))
    try:
        got = checker.verdict("x/y", _fake_fetcher({"x/y": http.client.IncompleteRead(b"{", 9)}))
    except http.client.HTTPException as exc:  # a traceback is exit 1, the code of a private repo
        got = repr(exc)
    check("public check: an answer cut off in its body is an error", got.startswith("error"), got)
    with open(os.path.join(REPO, "check-allow-public.py"), encoding="utf-8") as fh:
        program = fh.read()
    for label, gate_text in (("missing", None), ("broken", "def (\n")):
        folder = tempfile.mkdtemp(prefix="gate-%s-" % label)
        write(folder, "check-allow-public.py", program)
        if gate_text is not None:
            write(folder, "check-american-spelling.py", gate_text)
        p = subprocess.run([sys.executable, os.path.join(folder, "check-allow-public.py")],
                           capture_output=True)
        said = p.stdout.decode("utf-8", "replace")
        check("public check: a %s gate script is exit 2 with BLOCKED, named" % label,
              p.returncode == 2 and "BLOCKED: " in said and "check-american-spelling.py" in said,
              said + p.stderr.decode("utf-8", "replace"))
    seen = []

    def counting(slug):
        seen.append(slug)
        return table[slug]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = checker.main(["--allow-file", allow], fetcher=counting)
    check("public check: a file naming a private and a missing repo fails (exit 1), each slug "
          "asked once", code == 1 and sorted(seen) == ["gone/three", "priv/two", "pub/one"],
          out.getvalue())
    with contextlib.redirect_stdout(io.StringIO()):
        code = checker.main(["--allow-file", allow_file("# a\npub/one ** colour\n")],
                            fetcher=fetcher)
    check("public check: a file naming only public repos passes (exit 0)", code == 0)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = checker.main(["--allow-file", allow_file("# a\nx/y ** colour\n")],
                            fetcher=_fake_fetcher({"x/y": (500, None)}))
    check("public check: an unconfirmed repo is exit 2 with BLOCKED, never `all public`",
          code == 2 and "BLOCKED: " in out.getvalue() and "all public" not in out.getvalue(),
          out.getvalue())
    table["x/y"] = (500, None)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = checker.main(["--allow-file", allow_file("# a\npriv/two ** colour\nx/y ** colour\n")],
                            fetcher=fetcher)
    check("public check: a private repo beside an unconfirmed one is exit 1, and both are said",
          code == 1 and "FAIL: " in out.getvalue() and "BLOCKED: " in out.getvalue(), out.getvalue())
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = checker.main(["--allow-file", allow, "--words", os.path.join(TMP_ROOT, "no-words.txt")],
                            fetcher=fetcher)
    check("public check: a missing word list is exit 2, and the allow file is not blamed",
          code == 2 and "no-words.txt" in out.getvalue() and allow not in out.getvalue(), out.getvalue())
    folder = tempfile.mkdtemp(prefix="latin-")
    write(folder, "bad.txt", b"# caf\xe9\npub/one ** colour\n")
    bad = os.path.join(folder, "bad.txt")
    for flag, what in (("--words", "word list"), ("--allow-file", "allow file")):
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                code = checker.main([flag, bad], fetcher=fetcher)
        except UnicodeDecodeError as exc:  # a traceback is exit 1, the code of a private repo
            code = repr(exc)
        check("public check: %s with a file that is not UTF-8 is exit 2 with BLOCKED, named" % flag,
              code == 2 and "BLOCKED: %s %s: " % (what, bad) in out.getvalue(),
              "%s %s" % (code, out.getvalue()))
    with contextlib.redirect_stdout(io.StringIO()):
        code = checker.main(["--allow-file", allow_file("pub/one ** colour\n")], fetcher=fetcher)
    check("public check: a malformed allow file is exit 2", code == 2)
    bundled = []
    with contextlib.redirect_stdout(io.StringIO()):
        checker.main([], fetcher=lambda s: bundled.append(s) or (200, {"private": False}))
    check("public check: by default it reads the bundled allow.txt",
          bundled == ["bilbospocketses/abs-app", "bilbospocketses/streamflex",
                      "bilbospocketses/ws-scrcpy-web"], bundled)
    with contextlib.redirect_stdout(io.StringIO()):
        code = checker.main(["--allow-file", allow_file("# a\npub/one ** bgcolourx\n")],
                            fetcher=fetcher)
    check("public check: an entry naming a compound that contains a stem is valid (exit 0)",
          code == 0)


@contextlib.contextmanager
def _api(answers):
    """A stand-in for the GitHub API on the loopback address. ANSWERS maps a slug to (status, headers,
    body bytes, bytes to declare beyond the body). Yields its base URL and the list of
    (slug, Authorization header or None) it was asked."""
    asked = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            slug = self.path[len("/repos/"):]
            asked.append((slug, self.headers.get("Authorization")))
            status, headers, body, missing = answers[slug]
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body) + missing))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield "http://127.0.0.1:%d/repos/" % server.server_address[1], asked
    finally:
        server.shutdown()
        server.server_close()


def _ask(answers, token=None, slug="x/y"):
    """(exit code, output, what the API was asked) of the check of SLUG with GITHUB_TOKEN=TOKEN."""
    checker = load("_allow_public_token", os.path.join(REPO, "check-allow-public.py"))
    out = io.StringIO()
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"
    if token is not None:
        os.environ["GITHUB_TOKEN"] = token
    try:
        with _api(answers) as (checker.API, asked), contextlib.redirect_stdout(out):
            code = checker.main(["--allow-file", allow_file("# a\n%s ** colour\n" % slug)])
    finally:
        os.environ.pop("GITHUB_TOKEN", None)
    return code, out.getvalue(), asked


def test_allow_public_token():
    token = "ghs_NotARealToken0123456789"
    public = {"x/y": (200, {}, b'{"private": false}', 0)}
    code, out, asked = _ask(public, token)
    check("public check: with GITHUB_TOKEN set it asks with the token, once",
          code == 0 and asked == [("x/y", "Bearer " + token)], (code, out, asked))
    for label, value in (("no", None), ("an empty", ""), ("a blank", " \n")):
        code, out, asked = _ask(public, value)
        check("public check: with %s GITHUB_TOKEN it asks without one" % label,
              code == 0 and asked == [("x/y", None)], (code, out, asked))
    code, out, asked = _ask(public, token + "\n")
    check("public check: a line end after the token is not part of it",
          code == 0 and asked == [("x/y", "Bearer " + token)], (code, out, asked))
    code, out, asked = _ask({"x/y": (200, {}, b'{"private": true}', 0)}, token)
    check("public check: a private repository the token can see is still exit 1",
          code == 1 and "x/y: not-public" in out, (code, out))
    code, out, asked = _ask({"x/y": (404, {}, b'{"message": "Not Found"}', 0)}, token)
    check("public check: a 404 to a question with a token is still exit 1",
          code == 1 and "x/y: not-public" in out, (code, out))

    limit = {"X-RateLimit-Limit": "60", "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1798336800",
             "Retry-After": "17", "X-Other": "not named"}
    code, out, asked = _ask({"x/y": (403, limit, b'{"message": "API rate limit exceeded"}', 0)})
    check("public check: a refusal is exit 2 and prints GitHub's message and the limit's headers",
          code == 2 and "x/y: error: HTTP 403: API rate limit exceeded (retry-after: 17, x-ratelimit-limit: 60, "
                        "x-ratelimit-remaining: 0, x-ratelimit-reset: 1798336800)\n" in out, (code, out))
    code, out, asked = _ask({"x/y": (401, {}, b'{"message": "Bad credentials"}', 0)}, token)
    check("public check: a token GitHub does not take is exit 2 with its message, and is not asked again without",
          code == 2 and "x/y: error: HTTP 401: Bad credentials\n" in out and len(asked) == 1, (code, out, asked))
    for label, body, missing in (("that is not JSON", b"<html>no</html>", 0), ("that is a list", b"[1]", 0),
                                 ("whose message is no text", b'{"message": 7}', 0),
                                 ("cut off in its body", b'{"mess', 9), ("with no body", b"", 0)):
        code, out, asked = _ask({"x/y": (503, {}, body, missing)})
        check("public check: a refusal %s still names its status, exit 2" % label,
              code == 2 and "x/y: error: HTTP 503\n" in out, (code, out))
    for status, want in ((403, 2), (404, 1), (200, 2)):
        try:
            code, out, asked = _ask({"x/y": (status, {}, b"[" * 200000, 0)})
        except RecursionError as exc:  # a traceback is exit 1, the code of a private repo
            code, out = repr(exc), ""
        check("public check: a %d whose body is nested too deeply to be read is exit %d" % (status, want),
              code == want and "x/y: " in out, (code, out))
    code, out, asked = _ask({"x/y": (500, {}, b'{"message": "a\\n::error::b\\u001b[31m"}', 0)})
    check("public check: GitHub's message is printed on one line, without control characters",
          code == 2 and "x/y: error: HTTP 500: a ::error::b [31m\n" in out, (code, out))

    echo = json.dumps({"message": "no access for Bearer %s here" % token}).encode()
    code, out, asked = _ask({"x/y": (403, {"X-RateLimit-Resource": token}, echo, 0)}, token)
    check("public check: the token never stands in the output, also when GitHub's message or a header names it",
          code == 2 and "HTTP 403: no access for Bearer *** here (x-ratelimit-resource: ***)" in out
          and token not in out, (code, out))
    for label, bad in (("line end", "ghs_First\nghs_Second"), ("letter no header can carry", "ghs_First\u20acghs_Second")):
        code, out, asked = _ask(public, bad)
        check("public check: a token with a %s in it is exit 2, names the variable, and no part is printed or sent" % label,
              code == 2 and "GITHUB_TOKEN" in out and "ghs_" not in out and asked == [], (code, out, asked))
    with _api(public) as (other, asked_there):
        code, out, asked = _ask({"x/y": (301, {"Location": other + "x/y"}, b"", 0)}, token)
        check("public check: the token is not handed on when GitHub sends the question elsewhere",
              code == 0 and asked == [("x/y", "Bearer " + token)] and asked_there == [("x/y", None)],
              (code, out, asked, asked_there))

    with open(os.path.join(REPO, ".github", "workflows", "ci.yml"), encoding="utf-8") as fh:
        workflow = fh.read()
    step = re.search(r"(?m)^        run: .* python check-allow-public\.py\n        env:\n"
                     r"          GITHUB_TOKEN: \$\{\{ github\.token \}\}\n", workflow)
    check("ci.yml names the token in the allow-public step only",
          step and len(re.findall(r"github\.token|secrets\.", workflow)) == 1)
    check("ci.yml: the workflow may only read, and no job has permissions of its own",
          workflow.count("permissions:") == 1
          and re.findall(r"(?m)^ *permissions:\n(?: +.*\n)+", workflow) == ["permissions:\n  contents: read\n"])


def test_words_file():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "words", {"w.txt": "the zorp and the colour\n"})
    wdir = tempfile.mkdtemp(prefix="words-")

    def words_run(text, *extra):
        name = "w%d.txt" % len(os.listdir(wdir))
        write(wdir, name, text)
        path = os.path.join(wdir, name)
        if "--allow-file" not in extra:
            # The bundled allow.txt names words a custom list does not hold, which is exit 2.
            extra = extra + ("--allow-file", allow_file("# no entries\n"))
        return run_cli(repo, "--words", path, *extra)

    code, out = words_run("# a comment\n\nzorp zap\n")
    check("--words: a word the custom list holds is found, a word it does not hold is not",
          code == 1 and findings(out) == ["w.txt:1: zorp -> zap"], out)
    check("--words: the run reports the custom list's size", "1 British word(s) in the list" in out, out)
    code, out = run_cli(repo)
    check("default list: the bundled words.txt is used (colour found, zorp not)",
          code == 1 and findings(out) == ["w.txt:1: colour -> color"], out)
    for label, text in (("a line with three words", "zorp zap zip\n"),
                        ("a line with one word", "zorp\n"),
                        ("a word listed twice", "zorp zap\nzorp zip\n"),
                        ("a word mapped to itself", "zorp zorp\n"),
                        ("an upper-case word", "Zorp zap\n"),
                        ("a word with a digit", "zorp2 zap\n"),
                        ("a list with no words at all", "# only a comment\n")):
        code, out = words_run(text)
        check("--words: %s is exit 2" % label, code == 2 and "word list" in out, out)
    code, out = run_cli(repo, "--words", os.path.join(wdir, "missing.txt"))
    check("--words <missing path> is exit 2", code == 2 and "missing.txt" in out, out)
    for label, text in (("a substring line with one word", "zorp zap\nsubstring zor\n"),
                        ("a substring line with three words", "zorp zap\nsubstring zor za zi\n"),
                        ("a substring stem mapped to itself", "zorp zap\nsubstring zor zor\n"),
                        ("a substring stem listed twice", "zorp zap\nsubstring zor za\nsubstring zor zi\n"),
                        ("a substring stem inside an American spelling", "zorp zapzap\nsubstring apz x\n"),
                        ("only substring lines", "substring zor za\n")):
        code, out = words_run(text)
        check("--words: %s is exit 2" % label, code == 2 and "word list" in out, out)
    code, out = words_run("zorp zap\nsubstring olou olo\n")
    check("--words: a custom list's substring stem is found inside a piece, and a list with no "
          "substring lines has none (zorp only above)",
          code == 1 and findings(out) == ["w.txt:1: zorp -> zap",
                                          "w.txt:1: colour (contains olou) -> color"], out)
    allow = allow_file("# reason\nacme/widgets ** zorp\n")
    code, out = words_run("zorp zap\n", "--allow-file", allow, "--repo-slug", "acme/widgets")
    check("--words + allow file: an allow entry is checked against the CUSTOM list and applies",
          code == 0 and not findings(out), out)
    code, out = run_cli(repo, "--allow-file", allow, "--repo-slug", "acme/widgets")
    check("an allow entry naming a word only a custom list knows is exit 2 under the default list",
          code == 2 and "zorp" in out, out)


def _gate_repo_fixture():
    """A repository laid out like the gate's own: the script, words.txt and allow.txt at its root."""
    repo = new_repo({"README.md": "readme\n"})
    for name in ("check-american-spelling.py", "words.txt", "allow.txt"):
        with open(os.path.join(REPO, name), encoding="utf-8") as fh:
            write(repo, name, fh.read())
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "add the gate")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    return repo


def test_self_skip():
    # A CONSUMER repository whose files share the gate's names: all scanned.
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "files named like the gate's own", {
        "check-american-spelling.py": "BRITISH = {'colour': 'color'}\n",
        "words.txt": "colour color\n",
        "allow.txt": "# why\nacme/widgets ** colour\n",
        "tests/run_tests.py": "FIXTURE = 'behaviour'\n"})
    code, out = run_cli(repo)
    check("in a consumer repo, files named like the gate's own are scanned (four findings)",
          code == 1 and sorted(findings(out)) == ["allow.txt:2: colour -> color",
                                                  "check-american-spelling.py:1: colour -> color",
                                                  "tests/run_tests.py:1: behaviour -> behavior",
                                                  "words.txt:1: colour -> color"], out)

    # The gate's OWN repository: the script, words.txt, allow.txt and the suite are skipped,
    # and the word list and allow file read are the ones beside the script.
    repo = _gate_repo_fixture()
    gate_copy = os.path.join(repo, "check-american-spelling.py")
    write(repo, "words.txt", "tumour tumor\n", mode="a")
    write(repo, "allow.txt", "\n# a fixture identifier, with a British reason: honour\n"
                             "acme/gate docs2.md honour\n", mode="a")
    with open(gate_copy, encoding="utf-8") as fh:
        gate_text = fh.read()
    commit(repo, "the gate's own files", {
        "check-american-spelling.py": gate_text + "# colour\n",
        "tests/run_tests.py": "FIXTURE = 'behaviour'\n",
        "tests/other.py": "FIXTURE = 'behaviour'\n",
        "docs.md": "a tumour\n",
        "docs2.md": "the honour\n"})
    want = ["docs.md:1: tumour -> tumor", "tests/other.py:1: behaviour -> behavior"]
    code, out = run_cli(repo, "--repo-slug", "acme/gate", gate=gate_copy)
    check("in the gate's own repo, the script, words.txt, allow.txt and tests/run_tests.py are "
          "skipped; any other file is not; the words.txt and allow.txt beside the script are read",
          code == 1 and sorted(findings(out)) == want, out)
    code, out = run_cli(repo, "--all", "--repo-slug", "acme/gate", gate=gate_copy)
    check("--all in the gate's own repo skips the same four files",
          code == 0 and sorted(findings(out)) == want, out)


def test_repo_option():
    repo = cached(_build_added)
    code, out = run_cli(None, cwd=repo)
    check("--repo defaults to the current directory", code == 1
          and "a.txt:2: colour -> color" in findings(out), out)
    code, out = run_cli(os.path.join(repo, "docs-x"))
    check("--repo <subdirectory> checks the whole repository, paths repo-relative",
          code == 1 and "a.txt:2: colour -> color" in findings(out)
          and "docs-x/new.md:3: favourite -> favorite" in findings(out), out)


def test_cli_basics():
    code, out = run_cli(None, "--version")
    check("--version prints the version and exits 0",
          code == 0 and out.strip() == "american-spelling 1.1.2", out)
    code, out = run_cli(None, "--no-such-flag")
    check("an unknown flag is exit 2", code == 2, out)
    code, out = run_cli(None, "--help")
    check("--help exits 0 and names every flag",
          code == 0 and all(f in out for f in ("--repo", "--base", "--words", "--all",
                                               "--version")), out)


def test_binary_and_deleted():
    repo = new_repo({"old.txt": "the colour\n"})
    commit(repo, "binary in, text out", {"img.bin": b"\x00\x01colour\x00\n"}, remove=("old.txt",))
    code, out = run_cli(repo)
    check("a binary file and a deleted file carry no added lines (exit 0)",
          code == 0 and not findings(out), out)


def test_missing_base():
    repo = new_repo({"z.txt": "z\n"})
    code, out = run_cli(repo, "--base", "origin/no-such-branch")
    check("a base ref that does not resolve is exit 2, named", code == 2 and "no-such-branch" in out, out)
    code, out = run_cli(tempfile.mkdtemp(prefix="not-a-repo-"))
    check("a directory that is not a git work tree is exit 2", code == 2, out)


def test_marked_binary():
    repo = new_repo({".gitattributes": "*.lock -diff\n*.dat binary\n"})
    commit(repo, "marked files", {"a.lock": "the colour\n", "b.dat": "the colour\n"})
    code, out = run_cli(repo)
    check("a text file that .gitattributes marks as binary is not read, as the README says (exit 0)",
          code == 0 and not findings(out), out)


def test_blocked_not_a_finding():
    repo = cached(_build_added)
    env = dict(os.environ)
    env["PATH"] = tempfile.mkdtemp(prefix="no-git-")
    code, out = run_cli(repo, env=env)
    check("no git on the PATH is exit 2 with BLOCKED, and names git",
          code == 2 and "BLOCKED: cannot run git" in out and "Traceback" not in out, out)
    folder = tempfile.mkdtemp(prefix="latin-")
    write(folder, "bad.txt", b"# caf\xe9\nacme/widgets lib/** colour\n")
    bad = os.path.join(folder, "bad.txt")
    for flag, what in (("--words", "word list"), ("--allow-file", "allow file"),
                       ("--private-allow", "allow file")):
        code, out = run_cli(repo, flag, bad)
        check("%s with a file that is not UTF-8 is exit 2 with BLOCKED, named" % flag,
              code == 2 and "BLOCKED: %s" % what in out and "bad.txt" in out
              and "Traceback" not in out, out)


def test_shallow_clone():
    up = new_repo({"z.txt": "z\n"})
    commit(up, "feat work", {"f.txt": "f\n"})
    git(up, "checkout", "-q", "main")
    commit(up, "main moves on", {"m.txt": "m\n"})
    git(up, "checkout", "-q", "feat")
    parent = tempfile.mkdtemp(prefix="shallow-")
    url = pathlib.Path(up).as_uri()
    subprocess.run(["git", "-C", parent, "-c", "core.hooksPath=" + os.devnull, "clone", "-q",
                    "--depth", "1", "--branch", "feat", url, "ws"], check=True, capture_output=True)
    ws = os.path.join(parent, "ws")
    git(ws, "fetch", "-q", "--no-tags", "--depth=1", "origin",
        "+refs/heads/main:refs/remotes/origin/main")
    code, out = run_cli(ws)
    check("a shallow clone with no merge-base is exit 2, and says shallow",
          code == 2 and "SHALLOW" in out, out)

    # A shallow clone of a branch that MERGED main, deep enough that the merge-base (main's
    # tip) is present but its parents are cut off. The merge-base EXISTS, so a gate that only
    # looks at shallowness when the merge-base fails would scan on and, on a real history,
    # read every commit message down to the cut.
    up = new_repo({"z.txt": "z\n"})
    commit(up, "feat work", {"f.txt": "f\n"})
    git(up, "checkout", "-q", "main")
    commit(up, MAIN_MESSAGE, {"m.txt": "m\n"})
    commit(up, "main moves again", {"m2.txt": "m2\n"})
    git(up, "checkout", "-q", "feat")
    git(up, "merge", "-q", "--no-ff", "--no-edit", "main")
    commit(up, "feat after the merge", {"g.txt": "g\n"})
    parent = tempfile.mkdtemp(prefix="shallow-merged-")
    subprocess.run(["git", "-C", parent, "-c", "core.hooksPath=" + os.devnull, "clone", "-q",
                    "--depth", "3", "--branch", "feat", pathlib.Path(up).as_uri(), "ws"],
                   check=True, capture_output=True)
    ws = os.path.join(parent, "ws")
    git(ws, "fetch", "-q", "--no-tags", "--depth=1", "origin",
        "+refs/heads/main:refs/remotes/origin/main")
    fixture_ok = (git(ws, "rev-parse", "--is-shallow-repository").strip() == "true"
                  and bool(git(ws, "merge-base", "origin/main", "HEAD").strip()))
    check("fixture: the merged-main clone is shallow AND has a merge-base", fixture_ok)
    code, out = run_cli(ws)
    check("a shallow clone of a branch that merged main (merge-base present) is exit 2, says shallow",
          code == 2 and "SHALLOW" in out, out)

    # Unshallowed, the same clone is accepted: the refusal is about depth, not about clones.
    git(ws, "fetch", "-q", "--unshallow", "origin")
    git(ws, "fetch", "-q", "--no-tags", "origin", "+refs/heads/main:refs/remotes/origin/main")
    code, out = run_cli(ws)
    check("the same clone after `git fetch --unshallow` is checked normally (exit 0)",
          code == 0 and not findings(out), out)


def test_all_mode():
    repo = new_repo({"old.txt": "the colour\nthe grey cat\n", "img.bin": b"\x00colour\x00"})
    commit(repo, "plain", {"new.txt": "the behaviour\n"})
    code, out = run_cli(repo, "--all")
    got = findings(out)
    check("--all: exit 0 even with findings (report only)", code == 0, out)
    check("--all: old text, new text, no binary",
          sorted(got) == ["new.txt:1: behaviour -> behavior", "old.txt:1: colour -> color",
                          "old.txt:2: grey -> gray"], got)
    check("--all: a summary with the count and the top words",
          "3 British word(s) in 2 file(s)" in out and "top: " in out, out)
    code, out = run_cli(repo, "--all", "--words", os.path.join(TMP_ROOT, "no-words.txt"))
    check("--all: what stops the gate from starting is still exit 2", code == 2, out)


def test_unencodable_path():
    name = "\u65e5\u672c.txt"
    shown = "\\u65e5\\u672c.txt"
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "plain", {name: "the colour\n"})
    code, out = run_cli(repo, "--all", env=env)
    check("--all: a path the output cannot encode is printed escaped, still exit 0",
          code == 0 and findings(out) == [shown + ":1: colour -> color"], out)
    code, out = run_cli(repo, env=env)
    check("a finding in a path the output cannot encode is printed escaped (exit 1)",
          code == 1 and findings(out) == [shown + ":1: colour -> color"], out)
    code, out = run_cli(repo, "--words", os.path.join(TMP_ROOT, name), env=env)
    check("a missing word list whose name the output cannot encode is exit 2 with BLOCKED",
          code == 2 and "BLOCKED: word list" in out and shown in out and "Traceback" not in out, out)
    p = subprocess.run([sys.executable, os.path.join(REPO, "check-allow-public.py"),
                        "--words", os.path.join(TMP_ROOT, name)], capture_output=True, env=env)
    out = p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")
    check("public check: the same, exit 2 with BLOCKED",
          p.returncode == 2 and "BLOCKED: word list" in out and shown in out, out)


# Python sets sys.stdout to None when it starts with a closed standard output.
NO_STDOUT = ("import runpy, sys; sys.stdout = None; sys.argv = sys.argv[1:]; "
             "runpy.run_path(sys.argv[0], run_name='__main__')")


def test_no_stdout():
    repo = new_repo({"z.txt": "z\n"})
    commit(repo, "plain", {"a.txt": "the color\n"})
    p = subprocess.run([sys.executable, "-c", NO_STDOUT, GATE, "--repo", repo], capture_output=True)
    check("no standard output: a clean branch is still exit 0",
          p.returncode == 0, p.stderr.decode("utf-8", "replace"))
    p = subprocess.run([sys.executable, "-c", NO_STDOUT, os.path.join(REPO, "check-allow-public.py"),
                        "--words", os.path.join(TMP_ROOT, "no-words.txt")], capture_output=True)
    check("public check: no standard output and a missing word list is still exit 2",
          p.returncode == 2, p.stderr.decode("utf-8", "replace"))


def test_units():
    gate = load("_spell_units")
    words = gate.load_words(WORDS)
    check("pieces: camel, snake, kebab, digits and acronyms are cut",
          list(gate.pieces("HTMLColour bgColour colour_for my-colour x1colour2 COLOURS"))
          == ["HTML", "Colour", "bg", "Colour", "colour", "for", "my", "colour", "x", "colour", "COLOURS"],
          list(gate.pieces("HTMLColour bgColour colour_for my-colour x1colour2 COLOURS")))
    check("match_case keeps lower, Title and UPPER",
          [gate.match_case(w, "color") for w in ("colour", "Colour", "COLOUR")] == ["color", "Color", "COLOR"])
    check("words.txt maps every required stem",
          all(words.get(w) == a for w, a in (
              ("colour", "color"), ("behavioural", "behavioral"), ("favourites", "favorites"),
              ("organisation", "organization"), ("analysing", "analyzing"), ("centred", "centered"),
              ("greyed", "grayed"), ("cancelled", "canceled"), ("marshalling", "marshaling"),
              ("dialogue", "dialog"), ("licence", "license"), ("judgement", "judgment"),
              ("fulfilment", "fulfillment"), ("enrol", "enroll"), ("whilst", "while"),
              ("amongst", "among"), ("practised", "practiced"), ("speciality", "specialty"))))
    check("words.txt maps the 1.0.1 additions",
          all(words.get(w) == a for w, a in (
              ("maths", "math"), ("analogue", "analog"), ("analogues", "analogs"),
              ("rasterisation", "rasterization"), ("rasterisations", "rasterizations"),
              ("parallelising", "parallelizing"), ("parallelisation", "parallelization"),
              ("localisations", "localizations"), ("virtualised", "virtualized"),
              ("virtualisation", "virtualization"), ("generalises", "generalizes"),
              ("generalisation", "generalization"), ("recolour", "recolor"),
              ("recoloured", "recolored"), ("recolouring", "recoloring"), ("recolours", "recolors"))))
    _w, stems = gate.load_word_file(WORDS)
    check("words.txt: the substring stems are exactly the curated -our set, glamour excluded",
          sorted(stems) == sorted(("colour behaviour favour honour neighbour flavour harbour humour "
                                   "rumour labour vapour savour odour armour clamour endeavour").split())
          and "glamour" not in stems and stems["colour"] == "color" and stems["savour"] == "savor",
          sorted(stems.items()))
    check("stem_hits: a compound is reported with its stem and the American piece, in its case",
          gate.stem_hits("BGCOLOURX", stems) == [("BGCOLOURX", "BGCOLORX", "colour")]
          and gate.stem_hits("Colourpick", stems) == [("Colourpick", "Colorpick", "colour")]
          and gate.stem_hits("savour", stems) == [("savour", "savor", None)]
          and gate.stem_hits("glamour", stems) == [], gate.stem_hits("BGCOLOURX", stems))
    check("words.txt holds no word that is also American",
          not set(words) & {"analyses", "cancellation", "licensed", "controlled", "promise",
                            "programmer", "parameter", "practice"})
    check("words.txt: no British word is also an American spelling in the list",
          not set(words) & set(words.values()), sorted(set(words) & set(words.values())))
    with open(GATE, encoding="utf-8") as fh:
        code_lines = fh.read().split('"""', 2)[2].splitlines()  # everything after the docstring
    in_code = [(n, hit) for n, ln in enumerate(code_lines, 1)
               for hit in gate.scan_line(ln, words, stems)]
    check("the gate's code (outside its docstring) spells no listed word: the list is data only",
          not in_code, in_code)
    check("diff header: git's tab after a name with a space goes, also after a quoted name",
          [gate._diff_path(h) for h in ("+++ b/a b.txt\t", '+++ "b/a \\"q\\" b.txt"\t', "+++ b/a.txt",
                                        '+++ "b/tab\\t"', "+++ /dev/null")]
          == ["a b.txt", 'a "q" b.txt', "a.txt", "tab\t", None])
    check("diff header: a quoted name keeps its letters, raw or as octal escapes",
          [gate._diff_path(h) for h in ('+++ "b/\u65e5 \\"q\\" \u00e9.txt"\t',
                                        '+++ "b/\\346\\227\\245 \\\\ x"\t')]
          == ['\u65e5 "q" \u00e9.txt', "\u65e5 \\ x"])
    rx = gate.glob_to_regex("lib/**/*.py")
    check("glob: **/ spans zero or more directories, * stays in one",
          bool(rx.match("lib/a.py")) and bool(rx.match("lib/x/y/a.py")) and not rx.match("lib/a.txt")
          and not gate.glob_to_regex("lib/*.py").match("lib/x/a.py"))
    for path in (GATE, WORDS, os.path.abspath(__file__)):
        with open(path, "rb") as fh:
            data = fh.read()
        check("%s is ASCII with LF line endings" % os.path.basename(path),
              all(b < 128 for b in data) and b"\r" not in data)


# ---- mutants -------------------------------------------------------------------

def mutant_runner(patch):
    def run(repo, *extra):
        mod = load("_spell_mutant")
        patch(mod)
        return run_mod(mod, repo, *extra)
    return run


def _no_camel(mod):
    mod.CAMEL = re.compile(r"[A-Za-z]+")


def _kept_inside(chars):
    """A tokenizer that keeps CHARS inside a word. Both regexes change together: the
    camelCase cut skips every non-letter on its own, so widening only the letter
    run would be an EQUIVALENT mutant that proves nothing."""
    def patch(mod):
        mod.LETTER_RUN = re.compile(r"[A-Za-z%s]+" % chars)
        mod.CAMEL = re.compile(r"[A-Z{c}]+(?=[A-Z][a-z])|[A-Z{c}]?[a-z{c}]+|[A-Z{c}]+".format(c=chars))
    return patch


def _substring(mod):
    def scan_line(text, words, stems=None):
        if mod.MARKER in text.lower():
            return []
        low = text.lower()
        return [(w, a, None) for w, a in sorted(words.items()) if w in low]
    mod.scan_line = scan_line


def _no_stems(mod):
    mod.stem_hits = lambda piece, stems: []


def _diff_rewrite(prefix_to_plus, unified):
    """Count diff lines starting with PREFIX_TO_PLUS as added, at --unified=UNIFIED."""
    def patch(mod):
        real = mod.git

        def git(repo, args):
            if args[:1] != ["diff"]:
                return real(repo, args)
            args = ["--unified=%d" % unified if a == "--unified=0" else a for a in args]
            rc, out, err = real(repo, args)
            fixed = []
            for ln in out.split("\n"):
                if ln.startswith(prefix_to_plus) and not ln.startswith("---"):
                    ln = "+" + ln[1:]
                fixed.append(ln)
            return rc, "\n".join(fixed), err
        mod.git = git
    return patch


def _git_arg(old, new, command="diff"):
    def patch(mod):
        real = mod.git

        def git(repo, args):
            if args[:1] == [command]:
                args = [new if a == old else a for a in args]
            return real(repo, args)
        mod.git = git
    return patch


def _messages_all_history(mod):
    real = mod.git

    def git(repo, args):
        if args[:1] == ["log"]:
            args = args[:-1] + ["HEAD"]
        return real(repo, args)
    mod.git = git


def _diff_from_tip(mod):
    real = mod.git

    def git(repo, args):
        if args[:1] == ["diff"]:
            args = args[:-2] + ["origin/main", "HEAD"]
        return real(repo, args)
    mod.git = git


def _messages_cut_at_1e(mod):
    real = mod.commit_messages

    def commit_messages(repo, rev_range):
        for sha, body in real(repo, rev_range):
            yield sha, body.split("\x1e")[0]
    mod.commit_messages = commit_messages


def _tab_kept(mod):
    mod._diff_path = lambda header: header[6:]


def _no_marker(mod):
    mod.MARKER = "\x00never on a line\x00"


# (name, patch, the row it must turn red)
MUTANTS = (
    ("no camelCase cut", _no_camel, "identifiers: ids.py:3: Colour -> Color"),
    ("`_` kept inside a word", _kept_inside("_"), "identifiers: ids.py:2: colour -> color"),
    ("`-` kept inside a word", _kept_inside("-"), "identifiers: ids.py:4: colour -> color"),
    ("digits kept inside a word", _kept_inside("0-9"), "identifiers: ids.py:6: colour -> color"),
    ("substring match instead of whole words", _substring, "words a suffix or substring rule"),
    ("the substring stems ignored", _no_stems, "compounds: comp.py:1: colourpick (contains colour)"),
    ("context lines counted as added", _diff_rewrite(" ", 3), "an untouched British line"),
    ("removed lines counted as added", _diff_rewrite("-", 0), "a British line the branch REMOVES"),
    ("rename detection off", _git_arg("--find-renames", "--no-renames"), "a file the branch only RENAMES"),
    ("diff taken from main's tip, not the merge-base", _diff_from_tip, "a line main deleted"),
    ("commit messages read over all history", _messages_all_history,
     "branch merges main: main's and the base's commit messages"),
    ("a commit message cut at a 0x1e", _messages_cut_at_1e, "a 0x1e in a commit message"),
    ("signatures shown with the messages", _git_arg("--no-show-signature", "--show-signature", "log"),
     "log.showSignature: the signature"),
    ("messages in the encoding of the git settings", _git_arg("--encoding=UTF-8", "--encoding=UTF-16", "log"),
     "i18n.logOutputEncoding hides no commit message"),
    ("textconv filters on", _git_arg("--no-textconv", "--textconv"), "a textconv filter does not hide"),
    ("git's tab after a path with a space kept", _tab_kept, "a path with a space is named"),
    ("the inline marker ignored", _no_marker, "the inline marker skips its line"),
)


def test_mutants():
    # The unmutated module, in process, must pass every scenario first: a red row
    # under a mutant is only evidence if the same row is green without it.
    control = run_scenarios(mutant_runner(lambda m: None), "")
    check("in-process control: every scenario passes against the unmutated gate",
          all(ok for _l, ok, _d in control), [l for l, ok, _d in control if not ok])
    for name, patch, row in MUTANTS:
        rows = run_scenarios(mutant_runner(patch), "")
        red = [l for l, ok, _d in rows if not ok]
        killed = any(l.startswith(row) for l in red)
        print("mutant %-48s %s (%d row(s) red)" % (name, "KILLED" if killed else "SURVIVED", len(red)))
        check("mutant killed: %s -- turns red: %r" % (name, row), killed, red)


def main():
    for t in (test_units, test_cli_basics, test_real_gate, test_allow_slug,
              test_allow_slug_from_remote, test_allow_file_errors, test_unencodable_path, test_no_stdout,
              test_allow_space_path, test_allow_never_in_commit_messages, test_allow_substring, test_bundled_allow,
              test_private_allow,
              test_allow_public_check, test_allow_public_token, test_words_file,
              test_self_skip, test_repo_option, test_binary_and_deleted, test_marked_binary,
              test_blocked_not_a_finding, test_missing_base,
              test_shallow_clone, test_all_mode, test_mutants):
        try:
            t()
        except Exception as exc:  # a crashing test is a failed row, never a pass
            check("%s raised %s" % (t.__name__, type(exc).__name__), False, repr(exc))
    failed = [r for r in RESULTS if not r[1]]
    for name, _ok, detail in failed:
        print("FAIL  %s\n      %s" % (name, str(detail)[:1500]))
    print("american-spelling: %d/%d passed" % (len(RESULTS) - len(failed), len(RESULTS)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
