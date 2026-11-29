"""Acquire bounded, revision-pinned Git blobs for a read-only source watch on Linux."""
import os
import re
import resource
import shutil
import subprocess
import tempfile
from pathlib import Path

from controls import candidate_path, inspect_source
from inventory import collect_components, manifest_path

MAX_BLOB = 1024 * 1024
MAX_MANIFEST = 2 * 1024 * 1024
MAX_TEXT = 24 * 1024 * 1024
MAX_FILES = 1200
MAX_TREE = 4 * 1024 * 1024
MAX_OBJECT_FILE = 160 * 1024 * 1024
GIT_OPTIONS = (
    "-c", "core.hooksPath=/dev/null", "-c", "credential.helper=",
    "-c", "protocol.allow=never", "-c", "protocol.https.allow=always",
    "-c", "http.followRedirects=false", "-c", "gc.auto=0", "-c", "maintenance.auto=false",
)
REPO = re.compile(r"nimeshbuilds/([a-z0-9._-]{1,100})", re.I | re.ASCII)
SHA = re.compile(r"[0-9a-f]{40}")


class SourceFailure(Exception):
    """Only fixed reason codes escape into the report."""


def _cap_files():
    _, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    limit = MAX_OBJECT_FILE if hard == resource.RLIM_INFINITY else min(hard, MAX_OBJECT_FILE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (limit, hard))
    os.umask(0o077)


def _git(git, args, directory, env, output_limit=1024, stdin=b"", timeout=25):
    # A temporary output file avoids deadlocks and unbounded stdout memory consumption.
    with tempfile.TemporaryFile() as stdout:
        result = subprocess.run(
            [git, *GIT_OPTIONS, *args], cwd=directory, env=env, input=stdin,
            stdout=stdout, stderr=subprocess.DEVNULL, timeout=timeout, preexec_fn=_cap_files,
        )
        if result.returncode:
            raise SourceFailure("git_command_failed")
        stdout.seek(0)
        data = stdout.read(output_limit + 1)
        return data[:output_limit], len(data) > output_limit


def _environment(home):
    # Allowlist variables. Ignore Git config injected via env as well as all tokens/askpass helpers.
    env = {
        "PATH": os.defpath, "HOME": str(home), "XDG_CONFIG_HOME": str(home),
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "/bin/false",
        "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1", "LC_ALL": "C",
    }
    # The runner may require a managed transport proxy. Its settings never enter reports.
    for name, value in os.environ.items():
        if name.lower() in {"http_proxy", "https_proxy", "all_proxy", "no_proxy"}:
            env[name] = value
    return env


def _git_supported(git, directory, env):
    output, _ = _git(git, ["--version"], directory, env)
    version = re.search(rb"git version (\d+)\.(\d+)", output)
    return bool(version and tuple(map(int, version.groups())) >= (2, 49))


def _tree_candidates(tree, counts):
    entries = []
    for record in tree.split(b"\0")[:-1]:
        counts["tree_entries"] += 1
        attrs, _, raw_path = record.partition(b"\t")
        fields = attrs.split()
        if len(fields) != 3:
            raise SourceFailure("invalid_tree_metadata")
        mode, kind, oid_bytes = fields
        if mode not in (b"100644", b"100755") or kind != b"blob":
            counts["nonregular"] += 1
            continue
        try:
            path, oid = raw_path.decode("utf-8"), oid_bytes.decode("ascii")
        except UnicodeError:
            counts["unsupported_path"] += 1
            continue
        if not path.isprintable() or len(path) > 1024:
            counts["unsupported_path"] += 1
            continue
        if not SHA.fullmatch(oid):
            raise SourceFailure("invalid_tree_metadata")
        control, manifest = candidate_path(path), manifest_path(path)
        if not control and not manifest:
            counts["outside_rules"] += 1
            continue
        counts["control_candidates"] += int(control)
        counts["manifest_candidates"] += int(manifest)
        entries.append((path, oid))
    # Preserve workflow and agent configuration coverage when a repository reaches the file limit.
    entries.sort(key=lambda entry: (not (entry[0].startswith(".github/workflows/") or
                                         entry[0].endswith(".json") or manifest_path(entry[0])), entry[0]))
    counts["candidates"] = len(entries)
    counts["file_budget"] = max(0, len(entries) - MAX_FILES)
    return entries[:MAX_FILES]


def _object_request(entries):
    return b"".join(oid.encode("ascii") + b"\n" for _, oid in entries)


def _size_filter(git, entries, directory, env, counts):
    if not entries:
        return []
    metadata, limited = _git(git, ["cat-file", "--batch-check"], directory, env,
                             96 * len(entries), _object_request(entries))
    rows = metadata.splitlines()
    if limited or len(rows) != len(entries):
        raise SourceFailure("invalid_object_metadata")
    selected = []
    total = 0
    for (path, wanted), row in zip(entries, rows):
        fields = row.split()
        if fields == [wanted.encode(), b"missing"]:
            counts["missing_or_filtered"] += 1
            continue
        if len(fields) != 3 or fields[:2] != [wanted.encode(), b"blob"] or not fields[2].isdigit():
            raise SourceFailure("invalid_object_metadata")
        size = int(fields[2])
        limit = MAX_MANIFEST if manifest_path(path) else MAX_BLOB
        if size > limit:
            counts["oversize"] += 1
        elif total + size > MAX_TEXT:
            counts["byte_budget"] += 1
        else:
            selected.append((path, wanted, size))
            total += size
    return selected


def _read_text(git, selection, directory, env, counts):
    if not selection:
        return {}
    request = _object_request([(path, oid) for path, oid, _ in selection])
    cap = sum(size + 80 for _, _, size in selection)
    data, limited = _git(git, ["cat-file", "--batch"], directory, env, cap, request)
    if limited:
        raise SourceFailure("object_output_limit")
    files = {}
    pos = 0
    for path, oid, size in selection:
        header = f"{oid} blob {size}\n".encode()
        if not data.startswith(header, pos):
            raise SourceFailure("object_metadata_mismatch")
        pos += len(header)
        end = pos + size
        if data[end:end + 1] != b"\n":
            raise SourceFailure("object_output_incomplete")
        blob = data[pos:end]
        pos = end + 1
        if b"\0" in blob:
            counts["binary_or_non_utf8"] += 1
            continue
        try:
            files[path] = blob.decode("utf-8-sig")
        except UnicodeError:
            counts["binary_or_non_utf8"] += 1
    counts["files_inspected"] = len(files)
    counts["control_files_inspected"] = sum(candidate_path(path) for path in files)
    counts["manifest_files_inspected"] = sum(manifest_path(path) for path in files)
    return files


def collect_source(repo, sha, local_git=None):
    """Read public approved GitHub scope, or an explicitly trusted local Git repository."""
    match = REPO.fullmatch(repo) if isinstance(repo, str) else None
    if not match or match[1] in (".", "..") or not isinstance(sha, str) or not SHA.fullmatch(sha):
        raise ValueError("expected NimeshBuilds repository and full lowercase commit SHA")
    keys = ("tree_entries outside_rules nonregular unsupported_path candidates control_candidates "
            "manifest_candidates file_budget missing_or_filtered oversize byte_budget binary_or_non_utf8 "
            "files_inspected control_files_inspected manifest_files_inspected")
    counts = dict.fromkeys(keys.split(), 0)
    result = {"status": "unavailable", "counts": counts, "signals": [], "reasons": [],
              "components": [], "component_coverage": {}}
    git = shutil.which("git")
    if not git:
        result["reasons"].append("git_unavailable")
        return result
    try:
        with tempfile.TemporaryDirectory(prefix="soc-source-") as tmp:
            home = Path(tmp)
            env = _environment(home)
            if not _git_supported(git, home, env):
                raise SourceFailure("git_version_below_2_49")
            if local_git is None:
                directory = home / "objects.git"
                _git(git, ["init", "--bare", "--template=", str(directory)], home, env)
                url = f"https://github.com/nimeshbuilds/{match[1]}.git"
                _git(git, ["fetch", "--no-tags", "--no-recurse-submodules", "--depth=1",
                           f"--filter=blob:limit={max(MAX_BLOB, MAX_MANIFEST) + 1}", url, sha],
                     directory, env, timeout=80)
            else:
                directory = Path(local_git).resolve(strict=True)
            actual, _ = _git(git, ["rev-parse", "--verify", sha + "^{commit}"], directory, env)
            if actual.strip() != sha.encode():
                raise SourceFailure("revision_mismatch")
            tree, limited = _git(git, ["ls-tree", "-rz", sha], directory, env, MAX_TREE)
            if limited:
                result["reasons"].append("tree_output_limit")
            entries = _tree_candidates(tree, counts)
            selection = _size_filter(git, entries, directory, env, counts)
            files = _read_text(git, selection, directory, env, counts)
            result["signals"] = inspect_source(repo, sha, files)
            inventory = collect_components({path: content for path, content in files.items() if manifest_path(path)})
            result["components"] = inventory["components"]
            result["component_coverage"] = inventory["coverage"]
            if inventory["coverage"]["files_unparsed"]:
                result["reasons"].append("unparsed_manifests")
            if inventory["coverage"]["truncated"]:
                result["reasons"].append("component_budget")
        for reason in ("unsupported_path", "file_budget", "missing_or_filtered",
                       "oversize", "byte_budget", "binary_or_non_utf8"):
            if counts[reason]:
                result["reasons"].append(reason)
        if result["reasons"]:
            result["status"] = "partial"
        elif counts["candidates"] == 0:
            result["status"] = "not_observed"
            result["reasons"].append("no_candidate_files")
        else:
            result["status"] = "ok"
    except subprocess.TimeoutExpired:
        result["reasons"].append("git_timeout")
    except SourceFailure as exc:
        result["reasons"].append(str(exc))
    except (OSError, subprocess.SubprocessError):
        result["reasons"].append("source_read_failed")
    return result
