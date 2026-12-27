#!/usr/bin/env python3
"""GATE: every repository named in allow.txt is PUBLIC.

allow.txt ships in a public repository, so a private repository's name must
never appear in it. For every distinct `owner/repo` in the file this asks the
GitHub API for https://api.github.com/repos/<owner/repo> and fails unless the
answer is HTTP 200 with `"private": false`. A 404 fails too: to a caller who may
not see it, a private repository looks like a missing one, and neither belongs
in the file.

With a token in the environment variable GITHUB_TOKEN it asks with that token,
as CI does: GitHub counts those questions by themselves, while anonymous ones
share a small limit with every caller at the same address. The token never makes
a repository pass that is not public, since the answer's own `private` field
decides, and it is never printed.

The file is parsed with the gate's own parser against words.txt, so a
malformed allow.txt fails here as well.

Stdlib only, Python 3. ASCII only.

Run:  python check-allow-public.py [--allow-file <path>] [--words <path>]
Exit: 0 every repository is public, 1 any repository is private or missing,
      2 none is, but one could not be asked about (a network error, the API
      rate limit or a token GitHub does not take; its reason is printed), or
      a usage, allow-file, word-list or gate-script error.
"""
import argparse
import http.client
import importlib.util
import json
import os
import re
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
API = "https://api.github.com/repos/"


def _gate():
    spec = importlib.util.spec_from_file_location(
        "_american_spelling_gate", os.path.join(HERE, "check-american-spelling.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _token():
    return os.environ.get("GITHUB_TOKEN", "").strip()


def _hide(text):
    """TEXT without the token, whoever put it there."""
    return text.replace(_token(), "***") if _token() else text


def _reason(exc):
    """What GitHub says about a refusal: its message and the rate-limit headers, on one line."""
    try:
        message = json.loads(exc.read().decode("utf-8"))["message"]
    except (OSError, ValueError, LookupError, TypeError, RecursionError, http.client.HTTPException):
        message = None  # no body, a cut-off one, or none of GitHub's: the status still stands
    limits = ["%s: %s" % (name.lower(), value) for name, value in sorted(exc.headers.items())
              if name.lower() == "retry-after" or name.lower().startswith("x-ratelimit-")]
    said = [message if isinstance(message, str) else "", "(%s)" % ", ".join(limits) if limits else ""]
    return " ".join("".join(ch if ch.isprintable() else " " for ch in " ".join(said)).split())


def fetch(slug):
    """(HTTP status, parsed JSON body) for the repository SLUG, or (HTTP status, GitHub's reason) for
    a refusal. Raises OSError or http.client.HTTPException on a network failure, and ValueError for a
    token that no header can carry."""
    req = urllib.request.Request(API + slug, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "american-spelling-allow-check"})
    token = _token()
    if token:
        if not re.fullmatch("[!-~]+", token):  # http.client would name the whole header in its error
            raise ValueError("GITHUB_TOKEN holds a character that a token cannot have")
        req.add_unredirected_header("Authorization", "Bearer " + token)  # never handed on to another address
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        with exc:
            return exc.code, _reason(exc)


def verdict(slug, fetcher=fetch):
    """'public', 'not-public' (private or missing) or 'error: <why>' for SLUG."""
    try:
        status, body = fetcher(slug)
    except (OSError, ValueError, RecursionError, http.client.HTTPException) as exc:
        return "error: %s" % exc
    if status == 200 and isinstance(body, dict) and body.get("private") is False:
        return "public"
    if status == 200 and isinstance(body, dict) and body.get("private") is True:
        return "not-public"
    if status == 404:
        return "not-public"
    return "error: HTTP %s%s" % (status, ": " + body if isinstance(body, str) and body else "")


class Blocked(Exception):
    pass


def slugs_in(allow_path, words_path):
    try:
        gate = _gate()
    except Exception as exc:  # missing, or not a program Python can load
        raise Blocked("gate script check-american-spelling.py: %s" % exc)
    try:
        words, stems = gate.load_word_file(words_path)
    except Exception as exc:  # the gate's WordsError, OSError or UnicodeDecodeError
        raise Blocked("word list %s: %s" % (words_path, exc))
    try:
        entries = gate.load_allow(allow_path, words, stems)
    except Exception as exc:  # the gate's AllowError, OSError or UnicodeDecodeError
        raise Blocked("allow file %s: %s" % (allow_path, exc))
    return sorted(set(e[0] for e in entries))


def main(argv=None, fetcher=fetch):
    ap = argparse.ArgumentParser(prog="check-allow-public.py",
                                 description="Fail unless every repository named in allow.txt "
                                             "is public.")
    ap.add_argument("--allow-file", default=os.path.join(HERE, "allow.txt"))
    ap.add_argument("--words", default=os.path.join(HERE, "words.txt"))
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        slugs = slugs_in(args.allow_file, args.words)
    except Blocked as exc:
        print("allow-public: BLOCKED: %s" % exc)
        return 2
    private = unknown = False
    for slug in slugs:
        v = verdict(slug, fetcher)
        print(_hide("%s: %s" % (slug, v)))
        private = private or v == "not-public"
        unknown = unknown or v not in ("public", "not-public")
    if private:
        print("FAIL: allow.txt names a repository that is not public. Private repositories "
              "belong in the private allow file, never here.")
    if unknown:
        print("BLOCKED: could not confirm every repository is public.")
    if not private and not unknown:
        print("allow-public: %d repository(ies), all public" % len(slugs))
    return 1 if private else 2 if unknown else 0


if __name__ == "__main__":
    # A path the output's encoding cannot hold is printed escaped, never a traceback.
    if sys.stdout is not None:  # None when started with a closed standard output
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
