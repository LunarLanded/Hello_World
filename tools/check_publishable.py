#!/usr/bin/env python3
"""Check the repo for things that must not be published.

    python tools/check_publishable.py              # every push (CI)
    python tools/check_publishable.py --go-public  # the gate before going public

The repo is private. Before it is made public, everything in it, *including
its git history*, becomes readable by anyone. This script looks for:

  1. credential files (.env, private keys) that should never be committed;
  2. text that looks like a password, API key or token;
  3. API keys leaked into archived request URLs in data/raw/*.meta.json;
  4. files too large for GitHub;
  5. email addresses outside an allowlist (personal information);
  6. archived data whose source has no redistribution decision recorded in
     data/reference/redistribution.yml.

The default mode fails only on things that are wrong even in a private repo,
which includes committing data from a `restricted` source at all.

--go-public adds the checks that only matter at publication, and is expected
to fail until each finding is dealt with:

  7. any file, now or in history, from a source marked `restricted` or
     `check` in redistribution.yml;
  8. secrets anywhere in git history (a deleted file is still published);
  9. commit author/committer emails that are not GitHub noreply addresses;
 10. warnings for draft material: readings marked draft, the placeholder
     SECURITY.md, internal working notes.

A failure exits 1. Findings print as plain sentences, one per line.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
REDIST = ROOT / "data/reference/redistribution.yml"

FAIL_MB = 50      # GitHub warns at 50 MB and refuses at 100 MB
WARN_MB = 10

BINARY_EXT = {".gz", ".zip", ".xls", ".xlsx", ".pdf", ".png", ".jpg", ".RData", ".bz2"}

FORBIDDEN_NAMES = [
    re.compile(r"(^|/)\.env$"),
    re.compile(r"(^|/)\.env\.(?!example$)[^/]+$"),
    re.compile(r"\.(pem|key|p12|pfx|keystore|jks)$", re.I),
    re.compile(r"(^|/)id_(rsa|dsa|ecdsa|ed25519)(\.pub)?$"),
    re.compile(r"(^|/)(credentials|service[-_]account|client_secret)[^/]*\.json$", re.I),
    re.compile(r"(^|/)\.netrc$"),
    re.compile(r"(^|/)\.npmrc$"),
]

# Patterns with a distinctive prefix: safe to run on every file, data included.
SPECIFIC_SECRETS = {
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "AWS access key": re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\b(ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{36}\b|\bgithub_pat_[A-Za-z0-9_]{60,}"),
    "Anthropic API key": re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}"),
    "OpenAI-style API key": re.compile(r"\bsk-(proj-)?[A-Za-z0-9]{32,}\b"),
    "Slack token": re.compile(r"\bxox[abposr]-[A-Za-z0-9\-]{10,}"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    "Hugging Face token": re.compile(r"\bhf_[A-Za-z0-9]{30,}\b"),
    "auth header value": re.compile(r"Authorization[\"']?\s*[:=]\s*[\"']?(Token|APIKey|Bearer)\s+[A-Za-z0-9._\-]{16,}", re.I),
}

# Looser pattern, run only outside data/ (archived API responses are full of
# fields called "token" that are not credentials).
GENERIC_SECRET = re.compile(
    r"\b(api[_-]?key|apikey|secret|password|passwd|access[_-]?token|auth[_-]?token)\b"
    r"\s*[:=]\s*[\"']?([A-Za-z0-9/+_\-.]{16,})",
    re.I,
)
GENERIC_OK_VALUES = re.compile(r"^(os\.environ|environ|getenv|None|null|example|your|xxx|\$\{|<)", re.I)

URL_KEY = re.compile(
    r"[?&](api[_-]?key|apikey|key|token|access_token|subscription-key|registrationkey|password)=([^&\"\s]+)",
    re.I,
)

EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
# Public, institutional addresses quoted in the docs as places to ask for
# access. A new address anywhere outside data/ fails until it is added here
# deliberately.
EMAIL_ALLOW = {
    "noreply@anthropic.com",
    "noreply@github.com",
    "access@acleddata.com",
    "licensing@acleddata.com",
}
EMAIL_ALLOW_DOMAINS = ("example.com", "example.org", "users.noreply.github.com")


class Report:
    def __init__(self) -> None:
        self.failures: list[str] = []
        self.warnings: list[str] = []

    def fail(self, msg: str) -> None:
        self.failures.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    ).stdout


def tracked_files() -> list[str]:
    return [p for p in git("ls-files", "-z").split("\0") if p]


def is_binary(path: str) -> bool:
    return Path(path).suffix in BINARY_EXT


def read_text(path: str) -> str | None:
    p = ROOT / path
    if is_binary(path) or not p.is_file():
        return None
    try:
        return p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None


def source_id_for(path: str) -> str | None:
    """Which source a path under data/raw/ belongs to, or None if not data."""
    parts = path.split("/")
    if len(parts) < 3 or parts[0] != "data" or parts[1] != "raw":
        return None
    if parts[-1] == "README.md":
        return None
    if parts[2] == "gta-history":
        return "gta"
    name = parts[-1]
    if name.startswith("_run"):
        return "_run"
    return name.split(".")[0]


def series_source_ids() -> dict[str, str]:
    """data/history/series/*.json -> its declared source_id."""
    import json
    out = {}
    for p in sorted((ROOT / "data/history/series").glob("*.json")):
        try:
            sid = json.loads(p.read_text()).get("source_id")
        except Exception:
            continue
        if sid:
            out[str(p.relative_to(ROOT))] = sid
    return out


def load_redistribution() -> dict:
    return yaml.safe_load(REDIST.read_text())["sources"]


# ---------------------------------------------------------------- checks

def check_forbidden_names(files: list[str], r: Report, where: str = "is tracked") -> None:
    for f in files:
        if any(p.search(f) for p in FORBIDDEN_NAMES):
            r.fail(f"Credential-type file {where}: {f}")


def check_sizes(files: list[str], r: Report) -> None:
    for f in files:
        p = ROOT / f
        if not p.is_file():
            continue
        mb = p.stat().st_size / 1e6
        if mb > FAIL_MB:
            r.fail(f"File too large for GitHub ({mb:.0f} MB, limit {FAIL_MB}): {f}")
        elif mb > WARN_MB:
            r.warn(f"Large file ({mb:.0f} MB): {f}")


def scan_text_for_secrets(path: str, text: str, r: Report, prefix: str = "") -> None:
    for label, pat in SPECIFIC_SECRETS.items():
        for m in pat.finditer(text):
            line = text.count("\n", 0, m.start()) + 1
            r.fail(f"{prefix}Looks like a {label} in {path}:{line}")
    if not path.startswith("data/"):
        for m in GENERIC_SECRET.finditer(text):
            if GENERIC_OK_VALUES.match(m.group(2)):
                continue
            line = text.count("\n", 0, m.start()) + 1
            r.fail(f"{prefix}Possible hard-coded {m.group(1)} in {path}:{line}")
    if path.startswith("data/raw/") and path.endswith(".meta.json"):
        for m in URL_KEY.finditer(text):
            r.fail(f"{prefix}API key or token in an archived URL ({m.group(1)}=) in {path}")


def check_env_example(r: Report) -> None:
    p = ROOT / ".env.example"
    if not p.exists():
        return
    for n, line in enumerate(p.read_text().splitlines(), 1):
        s = line.strip()
        if s and not s.startswith("#") and "=" in s and s.split("=", 1)[1].strip():
            r.fail(f".env.example line {n} has a value filled in; it should be blank")


def check_emails(path: str, text: str, r: Report) -> None:
    if path.startswith("data/"):
        return  # archived sources quote public figures' addresses; not ours
    for m in EMAIL.finditer(text):
        e = m.group(0).lower().rstrip(".")
        if e in EMAIL_ALLOW or e.endswith(EMAIL_ALLOW_DOMAINS):
            continue
        line = text.count("\n", 0, m.start()) + 1
        r.fail(f"Email address not on the allowlist in {path}:{line} ({e}). "
               "If it is meant to be public, add it to EMAIL_ALLOW in tools/check_publishable.py")


def check_redistribution_coverage(files: list[str], redist: dict, r: Report) -> dict[str, list[str]]:
    """Every archived source must have a decision. Returns source -> paths."""
    by_source: dict[str, list[str]] = defaultdict(list)
    for f in files:
        sid = source_id_for(f)
        if sid:
            by_source[sid].append(f)
    for path, sid in series_source_ids().items():
        by_source[sid].append(path)
    for sid in sorted(by_source):
        if sid not in redist:
            r.fail(f"Source '{sid}' has archived data but no entry in "
                   f"data/reference/redistribution.yml (e.g. {by_source[sid][0]})")
        elif redist[sid].get("status") not in {"public_domain", "open", "check", "restricted", "own"}:
            r.fail(f"Source '{sid}' has an unknown status in redistribution.yml")
    return by_source


def check_frozen_sources(by_source: dict[str, list[str]], redist: dict, r: Report) -> None:
    """A source with `frozen_at` may keep what it had at that commit, unchanged."""
    for sid, entry in sorted(redist.items()):
        commit = (entry or {}).get("frozen_at")
        if not commit or not by_source.get(sid):
            continue
        try:
            listing = git("ls-tree", "-r", commit)
        except subprocess.CalledProcessError:
            r.fail(f"Source '{sid}' is frozen at commit {commit[:12]}, which this checkout "
                   "does not have (CI needs fetch-depth: 0)")
            continue
        then = {}
        for line in listing.splitlines():
            meta, path = line.split("\t", 1)
            then[path] = meta.split()[2]
        now = {}
        for line in git("ls-files", "-s").splitlines():
            meta, path = line.split("\t", 1)
            now[path] = meta.split()[1]
        for path in sorted(by_source[sid]):
            if path not in then:
                r.fail(f"New '{sid}' data committed: {path}. This source's data is not to be "
                       "committed after its freeze; keep it local (see redistribution.yml)")
            elif now.get(path) != then[path]:
                r.fail(f"Frozen '{sid}' file changed: {path}. Restore it with "
                       f"git checkout {commit[:12]} -- {path} and keep the new version local")


def check_restricted_absent(by_source: dict[str, list[str]], redist: dict, r: Report) -> None:
    """A `restricted` source without `frozen_at` may have nothing committed at all."""
    for sid, entry in sorted(redist.items()):
        entry = entry or {}
        if entry.get("status") != "restricted" or entry.get("frozen_at"):
            continue
        for path in sorted(by_source.get(sid, [])):
            r.fail(f"'{sid}' data committed: {path}. This source's terms forbid "
                   "redistribution, so its files stay local (see redistribution.yml)")


# ------------------------------------------------------- go-public checks

def history_paths() -> set[str]:
    out = git("log", "--all", "--name-only", "--format=", "--diff-filter=ACMR")
    return {line for line in out.splitlines() if line}


def check_blocked_sources(by_source: dict[str, list[str]], redist: dict, r: Report) -> None:
    current = {p for ps in by_source.values() for p in ps}
    removed: dict[str, list[str]] = defaultdict(list)
    for p in history_paths() - current:
        sid = source_id_for(p)
        if sid:
            removed[sid].append(p)

    for sid in sorted(set(by_source) | set(removed)):
        status = redist.get(sid, {}).get("status")
        if status not in {"restricted", "check"}:
            continue
        if redist[sid].get("decision"):
            why = "the owner decided to keep it out of any public copy"
        elif status == "restricted":
            why = "its terms forbid redistribution"
        else:
            why = "nobody has confirmed its licence allows redistribution"
        if by_source.get(sid):
            r.fail(f"{len(by_source[sid])} file(s) from '{sid}' are in the repo and {why} "
                   f"(e.g. {sorted(by_source[sid])[0]})")
        if removed.get(sid):
            r.fail(f"{len(removed[sid])} deleted file(s) from '{sid}' are still in git history and {why} "
                   f"(e.g. {sorted(removed[sid])[0]})")


def check_history_secrets(r: Report) -> None:
    """Specific-pattern scan of every version of every text file ever committed."""
    seen: set[tuple[str, str]] = set()
    revs = git("rev-list", "--all").split()
    blobs: dict[str, str] = {}
    for rev in revs:
        for line in git("ls-tree", "-r", rev).splitlines():
            meta, path = line.split("\t", 1)
            _, kind, sha = meta.split()
            if kind == "blob" and sha not in blobs and not is_binary(path):
                blobs[sha] = path
    for sha, path in blobs.items():
        try:
            text = git("cat-file", "-p", sha)
        except subprocess.CalledProcessError:
            continue
        sub = Report()
        scan_text_for_secrets(path, text, sub, prefix="In git history: ")
        for msg in sub.failures:
            if (msg, sha) not in seen:
                seen.add((msg, sha))
                r.fail(msg)
    check_forbidden_names(sorted(history_paths()), r, where="is in git history")


def check_commit_identities(r: Report) -> None:
    out = git("log", "--all", "--format=%ae%n%ce")
    emails = defaultdict(int)
    for e in out.splitlines():
        emails[e.lower()] += 1
    for e, n in sorted(emails.items()):
        if e.endswith("users.noreply.github.com") or e in {"noreply@github.com", "noreply@anthropic.com"}:
            continue
        local, _, domain = e.partition("@")
        shown = f"{local[:1]}***@{domain}"
        r.fail(f"Commit metadata shows the email {shown} ({n} author/committer entries); "
               "it becomes public with the history")


def check_draft_material(r: Report) -> None:
    for p in sorted((ROOT / "data/indicators").glob("*.yml")):
        if re.search(r"^draft:\s*true\b", p.read_text(), re.M):
            r.warn(f"Reading marked draft: {p.relative_to(ROOT)}")
    sec = ROOT / "SECURITY.md"
    if sec.exists() and "Use this section to tell people" in sec.read_text():
        r.warn("SECURITY.md is still GitHub's placeholder template")
    for name in ("CLAUDE.md", "plan"):
        if (ROOT / name).exists():
            r.warn(f"{name} holds internal working notes; decide whether it should be public")


# ------------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--go-public", action="store_true",
                    help="also run the checks that only matter before making the repo public")
    args = ap.parse_args()

    r = Report()
    files = tracked_files()
    redist = load_redistribution()

    check_forbidden_names(files, r)
    check_sizes(files, r)
    check_env_example(r)
    for f in files:
        text = read_text(f)
        if text is None:
            continue
        scan_text_for_secrets(f, text, r)
        check_emails(f, text, r)
    by_source = check_redistribution_coverage(files, redist, r)
    check_frozen_sources(by_source, redist, r)
    check_restricted_absent(by_source, redist, r)

    if args.go_public:
        check_blocked_sources(by_source, redist, r)
        check_history_secrets(r)
        check_commit_identities(r)
        check_draft_material(r)

    mode = "go-public gate" if args.go_public else "standing checks"
    for w in r.warnings:
        print(f"WARN  {w}")
    for f in r.failures:
        print(f"FAIL  {f}")
    if r.failures:
        print(f"\n{mode}: {len(r.failures)} problem(s), {len(r.warnings)} warning(s)")
        sys.exit(1)
    print(f"{mode}: ok ({len(files)} tracked files, {len(by_source)} sources, "
          f"{len(r.warnings)} warning(s))")


if __name__ == "__main__":
    main()
