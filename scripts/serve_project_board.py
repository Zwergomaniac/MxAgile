"""Serve the read-only local MxAgile project board on loopback."""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import posixpath
import re
import subprocess
import struct
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, quote, unquote, urlsplit

try:
    import yaml
except ModuleNotFoundError as exc:
    if exc.name != "yaml":
        raise
    print(
        "DevBoard dependency PyYAML is missing. Install with the selected Python: "
        "python -m pip install -r .mxagile/tools/requirements.txt",
        file=sys.stderr,
    )
    raise SystemExit(2) from exc

from build_project_status import ProjectUiConfigError, build_health, build_status, build_status_summary, resolve_project_ui_settings
from project_compatibility import is_standalone_interaction_artifact, safe_file
from reconcile_external_changes import build_report

_event_module_dir = Path(__file__).resolve().parent / "control-plane"
if _event_module_dir.is_dir():
    sys.path.insert(0, str(_event_module_dir))
import run_events  # noqa: E402

MAX_SOURCE_BYTES = 32 * 1024 * 1024
UI_FILES = {"/": "index.html", "/index.html": "index.html", "/styles.css": "styles.css", "/board.js": "board.js"}
STATUS_FILES = (
    "mxagile-project.yaml", ".mxagile/config.yaml", ".mxagile/version.yaml",
    "planning/lifecycle/process-state.yaml", "planning/lifecycle/context-epoch.yaml",
    "planning/mission/mission-state.yaml", ".concord/context-epoch.yaml",
)
STATUS_ROOTS = (
    "requirements", "specs", "scripts", "planning", "input-resources/ui-ux", "mprcontents",
    ".mxagile/schemas", ".mxagile/tools", ".mxagile/state", ".mxagile/migration",
)
SKIP_STATUS_DIRS = {".git", ".concord", ".mxcli", "__pycache__", "node_modules", "deployment"}
PREVIEW_EXTENSIONS = {".html", ".htm", ".css", ".js", ".mjs", ".json", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".woff", ".woff2", ".ttf"}


def _metadata_record(root: Path, path: Path) -> tuple | None:
    relative = path.relative_to(root).as_posix()
    try:
        stat_result = path.lstat()
    except FileNotFoundError:
        return (relative, "MISSING")
    required = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns", "st_mode")
    if any(not hasattr(stat_result, name) for name in required) or not stat_result.st_ino:
        return None
    entry = (
        relative, stat_result.st_dev, stat_result.st_ino, stat_result.st_mode,
        stat_result.st_size, stat_result.st_mtime_ns, stat_result.st_ctime_ns,
        getattr(stat_result, "st_birthtime_ns", None), getattr(stat_result, "st_file_attributes", None),
    )
    if os.name == "nt":
        change_time = _windows_change_time(path)
        if change_time is None:
            return None
        entry += (change_time,)
    if path.is_symlink():
        try:
            return entry + ("SYMLINK", os.readlink(path))
        except OSError:
            return None
    return entry


def _windows_change_time(path: Path) -> int | None:
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class FileBasicInfo(ctypes.Structure):
        _fields_ = [
            ("CreationTime", ctypes.c_longlong),
            ("LastAccessTime", ctypes.c_longlong),
            ("LastWriteTime", ctypes.c_longlong),
            ("ChangeTime", ctypes.c_longlong),
            ("FileAttributes", wintypes.DWORD),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = kernel.CreateFileW
    create_file.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create_file.restype = wintypes.HANDLE
    get_info = kernel.GetFileInformationByHandleEx
    get_info.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    get_info.restype = wintypes.BOOL
    close_handle = kernel.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    flags = 0x02000000 | (0x00200000 if path.is_symlink() else 0)
    handle = create_file(str(path), 0x80, 0x1 | 0x2 | 0x4, None, 3, flags, None)
    if handle == wintypes.HANDLE(-1).value:
        return None
    try:
        info = FileBasicInfo()
        if not get_info(handle, 0, ctypes.byref(info), ctypes.sizeof(info)):
            return None
        return int(info.ChangeTime)
    finally:
        close_handle(handle)


def git_head_and_branch(project_root: Path) -> tuple[str | None, str | None]:
    """Cheap observed HEAD and branch (one git process); never a reconciliation claim."""
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(project_root), "rev-parse", "HEAD",
             "--symbolic-full-name", "HEAD"],
            capture_output=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None, None
    if result.returncode:
        return None, None
    lines = result.stdout.decode("utf-8", errors="replace").split()
    head = lines[0] if lines and re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", lines[0]) else None
    branch = lines[1] if len(lines) > 1 and lines[1].startswith("refs/heads/") else None
    return head, branch


def select_latest_run(runs: list[dict]) -> dict | None:
    """Single latest-run rule: current runs win over historical ones; newest capture wins."""
    current = [run for run in runs if not run.get("historical")]
    candidates = current or runs
    if not candidates:
        return None
    return max(
        candidates,
        key=lambda run: (
            max((capture.get("captured_at") or "" for capture in run.get("captures", [])), default=""),
            str(run.get("entry_id") or ""),
            str(run.get("run_id") or ""),
        ),
    )


def run_key(run: dict) -> dict:
    return {"entry_id": run.get("entry_id"), "run_id": run.get("run_id"), "manifest_path": run.get("manifest_path")}


def _emit_board_timing(event: str, **fields: object) -> None:
    if os.environ.get("MXAGILE_BOARD_PROFILE") != "1":
        return
    payload = {"event": event, **fields}
    sys.stderr.write("BOARD_TIMING " + json.dumps(payload, ensure_ascii=True, sort_keys=True) + "\n")


VALIDATION_WINDOW_SECONDS = 5.0
BACKGROUND_REFRESH_SECONDS = 2.0
SOURCE_CHURN_BACKOFF_SECONDS = (0.5, 1.0, 2.0)
LAST_GOOD_FORMAT = 1
MODEL_ROOT = "mprcontents"


def legacy_cache_mode() -> bool:
    """One-release rollback switch to the pre-CS-2 per-request full signature behaviour."""
    return os.environ.get("MXAGILE_BOARD_LEGACY_CACHE") == "1"


def board_cache_dir(project_root: Path) -> Path | None:
    """Disposable projection cache location; never inside the project tree."""
    override = os.environ.get("MXAGILE_BOARD_CACHE_DIR")
    if override:
        base = Path(override)
    elif os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData/Local")) / "mxagile" / "board-cache"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache")) / "mxagile" / "board-cache"
    root = project_root.resolve()
    try:
        base.resolve().relative_to(root)
        return None  # a cache inside the project would violate the read-only contract
    except (OSError, ValueError):
        pass
    identity = str(root).casefold() if os.name == "nt" else str(root)
    _, branch = git_head_and_branch(root)
    project_key = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]
    branch_key = hashlib.sha256((branch or "NO_BRANCH").encode("utf-8")).hexdigest()[:16]
    return base / project_key / branch_key


def source_metadata_signature(project_root: Path) -> str | None:
    started = time.perf_counter()
    result = _source_metadata_signature(project_root, include_model_walk=legacy_cache_mode())
    _emit_board_timing("source_signature", seconds=round(time.perf_counter() - started, 4), available=result is not None)
    return result


def _source_metadata_signature(project_root: Path, *, include_model_walk: bool = False) -> str | None:
    """Cheap invalidation hint; metadata is never emitted as project authority.

    In a Git work tree the Mendix model folder is covered by `git status --untracked-files=all`
    plus HEAD, so it is not walked file by file (2k+ files in real projects). Without Git, or in
    legacy mode, the full walk is kept.
    """
    root = project_root.resolve()
    records: dict[str, tuple] = {}
    try:
        root_record = _metadata_record(root, root)
        if root_record is None:
            return None
        records["."] = root_record

        in_git = False
        revision = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(root), "rev-parse", "HEAD", "--symbolic-full-name", "HEAD",
             "--git-path", "index"],
            capture_output=True,
            check=False,
        )
        if revision.returncode == 0:
            lines = revision.stdout.decode("utf-8", errors="replace").splitlines()
            if len(lines) < 3:
                return None
            head = lines[0].strip()
            branch_ref = lines[1].strip() if lines[1].strip() != "HEAD" else "DETACHED"
            index_path = Path(lines[2].strip())
            if not index_path.is_absolute():
                index_path = root / index_path
            index_record = _metadata_record(root, index_path) if index_path.exists() else (index_path.as_posix(), "MISSING")
            if index_record is None:
                return None
            git_status = subprocess.run(
                ["git", "--no-optional-locks", "-C", str(root), "status", "--porcelain=v1", "-z", "--untracked-files=all"],
                capture_output=True,
                check=False,
            )
            if git_status.returncode:
                return None
            records["!git"] = (head, branch_ref, index_record, hashlib.sha256(git_status.stdout).hexdigest())
            in_git = True
        elif (root / ".git").exists():
            return None
        else:
            records["!git"] = ("NO_GIT",)

        for mpr_path in sorted(root.glob("*.mpr")):
            record = _metadata_record(root, mpr_path)
            if record is None:
                return None
            records[mpr_path.relative_to(root).as_posix()] = record
        for relative in STATUS_FILES:
            path = root / relative
            record = _metadata_record(root, path)
            if record is None:
                return None
            records[relative] = record

        for relative in STATUS_ROOTS:
            base = root / relative
            base_record = _metadata_record(root, base)
            if base_record is None:
                return None
            records[relative] = base_record
            if not base.is_dir() or base.is_symlink():
                continue
            if relative == MODEL_ROOT and in_git and not include_model_walk:
                continue

            def onerror(error: OSError) -> None:
                raise error

            for directory, dirnames, filenames in os.walk(base, topdown=True, followlinks=False, onerror=onerror):
                current = Path(directory)
                current_record = _metadata_record(root, current)
                if current_record is None:
                    return None
                records[current.relative_to(root).as_posix()] = current_record
                retained = []
                for name in sorted(dirnames):
                    child = current / name
                    if name in SKIP_STATUS_DIRS:
                        continue
                    child_record = _metadata_record(root, child)
                    if child_record is None:
                        return None
                    records[child.relative_to(root).as_posix()] = child_record
                    if not child.is_symlink():
                        retained.append(name)
                dirnames[:] = retained
                for name in sorted(filenames):
                    child = current / name
                    child_record = _metadata_record(root, child)
                    if child_record is None:
                        return None
                    records[child.relative_to(root).as_posix()] = child_record
    except (OSError, UnicodeError, ValueError, subprocess.SubprocessError):
        return None
    payload = json.dumps([records[key] for key in sorted(records)], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _atomic_write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False,
    )
    temporary = Path(handle.name)
    try:
        with handle:
            json.dump(value, handle, ensure_ascii=False, sort_keys=True)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


class ProjectStatusCache:
    """Disposable, reconstructable projection cache.

    Direct callers get strictly validated results (signature check per call). Server requests use
    a bounded validation window (`request_window`): a snapshot validated within the window is
    served without re-scanning, and while a rebuild is running the last projection is served
    with an explicit STALE/BUILDING projection state instead of blocking or failing.
    """

    def __init__(self, project_root: Path, *, persist: bool = False, cache_dir: Path | None = None):
        self.project_root = project_root.resolve()
        self._condition = threading.Condition()
        self._building = False
        self._reconciliation_building = False
        self._signature: str | None = None
        self._status: dict | None = None
        self._full_status: dict | None = None
        self._gallery_cache: dict[str, dict] = {}
        self._gallery_building: set[str] = set()
        self._failure_generation = 0
        self._last_failure: Exception | None = None
        self.build_count = 0
        self.request_window = 0.0
        self._validated_at: float | None = None
        self._built_at: float | None = None
        self._built_wall: float | None = None
        self._built_head: str | None = None
        self._stale_reason: str | None = None
        self.persist = persist and not legacy_cache_mode()
        self.cache_dir = cache_dir if cache_dir is not None else None
        self._cache_dir_resolved = cache_dir is not None
        self._last_good_checked = False
        self._background_build: threading.Thread | None = None

    # -- projection state -------------------------------------------------
    def _last_good_path(self) -> Path | None:
        if not self.persist:
            return None
        if not self._cache_dir_resolved:
            self.cache_dir = board_cache_dir(self.project_root)
            self._cache_dir_resolved = True
        return self.cache_dir / "last-good-summary.json" if self.cache_dir is not None else None

    def projection_info(self) -> dict:
        with self._condition:
            now = time.monotonic()
            if self._status is None:
                state = "PROJECTION_ERROR" if self._last_failure is not None and not self._building else "BUILDING"
            elif self._stale_reason is not None:
                state = "STALE"
            else:
                state = "FRESH"
            if self._built_at is not None:
                age = round(now - self._built_at, 3)
            elif self._built_wall is not None:
                age = round(max(0.0, time.time() - self._built_wall), 3)
            else:
                age = None
            return {
                "state": state,
                "age_seconds": age,
                "validated_age_seconds": round(now - self._validated_at, 3) if self._validated_at is not None else None,
                "reason": self._stale_reason,
                "built_at_head": self._built_head,
                "rebuilding": self._building,
            }

    def _load_last_good_locked(self) -> dict | None:
        if self._last_good_checked:
            return None
        self._last_good_checked = True
        path = self._last_good_path()
        if path is None or not path.is_file():
            return None
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        status = stored.get("status") if isinstance(stored, dict) else None
        if (
            stored.get("format") != LAST_GOOD_FORMAT
            or stored.get("project_root") != str(self.project_root)
            or not isinstance(status, dict)
            or status.get("schema_version") not in (2, 3)  # v2 last-good is served STALE; the Board feature-detects health
        ):
            return None
        self._status = status
        self._signature = None  # never trusted as current: the next validation rebuilds
        self._stale_reason = "STARTUP_LAST_GOOD"
        self._built_wall = stored.get("built_wall") if isinstance(stored.get("built_wall"), (int, float)) else None
        self._built_head = stored.get("head") if isinstance(stored.get("head"), str) else None
        self._built_at = None
        self._validated_at = None
        return status

    def _persist_last_good(self, status: dict, signature: str) -> None:
        path = self._last_good_path()
        if path is None:
            return
        try:
            _atomic_write_json(path, {
                "format": LAST_GOOD_FORMAT, "project_root": str(self.project_root), "signature": signature,
                "built_wall": self._built_wall, "head": self._built_head, "status": status,
            })
        except OSError:
            # A failed cache write never degrades the fresh in-memory projection.
            _emit_board_timing("last_good_write_failed")

    def _start_background_build_locked(self) -> None:
        if self._building or (self._background_build is not None and self._background_build.is_alive()):
            return

        def rebuild() -> None:
            try:
                self._get_summary_validated()
            except Exception as exc:  # visible through projection_info / next request
                _emit_board_timing("background_build_failed", reason=type(exc).__name__)

        self._background_build = threading.Thread(target=rebuild, name="mxagile-board-rebuild", daemon=True)
        self._background_build.start()

    # -- summary ------------------------------------------------------------
    def get_summary(self, *, max_validation_age: float | None = None) -> dict:
        window = self.request_window if max_validation_age is None else max_validation_age
        if window > 0:
            with self._condition:
                now = time.monotonic()
                if self._status is not None and (
                    self._building
                    or (self._validated_at is not None and now - self._validated_at <= window)
                ):
                    _emit_board_timing("status_window_hit", rebuilding=self._building)
                    return self._status
                if self._status is None and self.persist:
                    last_good = self._load_last_good_locked()
                    if last_good is not None:
                        self._start_background_build_locked()
                        _emit_board_timing("status_last_good_served")
                        return last_good
        return self._get_summary_validated()

    def revalidate(self) -> None:
        """Background check: refresh the validation timestamp or rebuild after a source change."""
        with self._condition:
            if self._status is None or self._building:
                return
            current = self._signature
        signature = source_metadata_signature(self.project_root)
        with self._condition:
            if signature is not None and signature == current and self._signature == current and self._stale_reason is None:
                self._validated_at = time.monotonic()
                return
        self._get_summary_validated()

    def _get_summary_validated(self) -> dict:
        request_started = time.perf_counter()
        signature_started = time.perf_counter()
        signature = source_metadata_signature(self.project_root)
        signature_seconds = time.perf_counter() - signature_started
        observed_failure_generation = self._failure_generation
        with self._condition:
            while self._building:
                self._condition.wait()
                if self._failure_generation > observed_failure_generation and self._last_failure is not None:
                    raise RuntimeError(f"PROJECT_STATUS_BUILD_FAILED:{type(self._last_failure).__name__}") from self._last_failure
                signature_started = time.perf_counter()
                signature = source_metadata_signature(self.project_root)
                signature_seconds += time.perf_counter() - signature_started
                if signature is not None and signature == self._signature and self._status is not None:
                    self._validated_at = time.monotonic()
                    _emit_board_timing("status_cache_hit", seconds=round(time.perf_counter() - request_started, 4),
                                       signature_seconds=round(signature_seconds, 4))
                    return self._status
            if signature is not None and signature == self._signature and self._status is not None:
                self._validated_at = time.monotonic()
                _emit_board_timing("status_cache_hit", seconds=round(time.perf_counter() - request_started, 4),
                                   signature_seconds=round(signature_seconds, 4))
                return self._status
            self._building = True
            self.build_count += 1
        try:
            attempt = 0
            while True:
                build_started = time.perf_counter()
                status = build_status_summary(self.project_root)
                build_seconds = time.perf_counter() - build_started
                after_started = time.perf_counter()
                after = source_metadata_signature(self.project_root)
                after_seconds = time.perf_counter() - after_started
                if signature is None or after == signature:
                    break
                # Sources changed while building (e.g. a parallel agent session): retry with
                # bounded backoff instead of failing the request (BRD-F-11).
                if attempt >= len(SOURCE_CHURN_BACKOFF_SECONDS):
                    with self._condition:
                        if self._status is not None:
                            self._stale_reason = "SOURCES_CHURNING"
                            self._validated_at = time.monotonic()
                            _emit_board_timing("status_churn_served_stale", attempts=attempt + 1)
                            return self._status
                    raise RuntimeError("PROJECT_STATUS_SOURCES_CHANGED_DURING_BUILD")
                time.sleep(SOURCE_CHURN_BACKOFF_SECONDS[attempt])
                attempt += 1
                signature = source_metadata_signature(self.project_root)
                with self._condition:
                    self.build_count += 1
            head = git_head_and_branch(self.project_root)[0] if self.persist else None
            with self._condition:
                if signature is not None and after == signature:
                    self._signature = signature
                    self._status = status
                    self._full_status = None
                    self._gallery_cache.clear()
                    self._validated_at = time.monotonic()
                    self._built_at = self._validated_at
                    self._built_wall = time.time()
                    self._built_head = head
                    self._stale_reason = None
                else:
                    self._signature = None
                    self._status = None
                    self._full_status = None
                    self._gallery_cache.clear()
            if signature is not None and after == signature:
                self._persist_last_good(status, signature)
            _emit_board_timing(
                "status_cache_miss", seconds=round(time.perf_counter() - request_started, 4),
                signature_before_seconds=round(signature_seconds, 4), build_project_status_seconds=round(build_seconds, 4),
                signature_after_seconds=round(after_seconds, 4), retries=attempt,
            )
            return status
        except Exception as exc:
            with self._condition:
                self._failure_generation += 1
                self._last_failure = exc
            raise
        finally:
            with self._condition:
                self._building = False
                self._condition.notify_all()

    def get(self) -> dict:
        status = self.get_summary()
        with self._condition:
            while self._reconciliation_building:
                self._condition.wait()
            if self._full_status is not None and self._full_status.get("source_fingerprint") == status.get("source_fingerprint"):
                return self._full_status
            self._reconciliation_building = True
            expected_signature = self._signature
        started = time.perf_counter()
        try:
            reconciliation = build_report(self.project_root, project_status=status)
            result = dict(status)
            result["reconciliation"] = {
                "status": reconciliation.get("status", "UNKNOWN"),
                "read_only": True,
                "commit_range": reconciliation.get("commit_range", {"status": "UNKNOWN", "commits": [], "spans": []}),
                "watermark_gate": reconciliation.get("watermark_gate", {"can_advance": False, "blockers": ["REPORT_UNAVAILABLE"]}),
                "finding_impacts": reconciliation.get("finding_impacts", []),
                "model_semantic_review": reconciliation.get("model_semantic_review", {"status": "NOT_APPLICABLE", "model_paths": [], "capabilities": []}),
                "external_reference_candidates": reconciliation.get("external_reference_candidates", []),
                "impact_resolution": reconciliation.get("impact_resolution", {"status": "UNKNOWN", "candidates": []}),
            }
            after_started = time.perf_counter()
            after = source_metadata_signature(self.project_root)
            after_seconds = time.perf_counter() - after_started
            if expected_signature is not None and after != expected_signature:
                with self._condition:
                    self._validated_at = None  # force revalidation; keep serving the summary meanwhile
                raise RuntimeError("PROJECT_STATUS_SOURCES_CHANGED_DURING_RECONCILIATION")
            with self._condition:
                if expected_signature is not None and after == expected_signature:
                    self._full_status = result
            _emit_board_timing("full_projection_complete", reconciliation_seconds=round(time.perf_counter() - started, 4),
                               validation_signature_seconds=round(after_seconds, 4))
            return result
        except Exception as exc:
            with self._condition:
                self._failure_generation += 1
                self._last_failure = exc
            raise
        finally:
            with self._condition:
                self._reconciliation_building = False
                self._condition.notify_all()

    def get_gallery(self, screen_id: str | None = None) -> dict:
        self.get_summary()
        cache_key = screen_id or "*"
        with self._condition:
            while cache_key in self._gallery_building:
                self._condition.wait()
                cached = self._gallery_cache.get(cache_key)
                if cached is not None:
                    return cached
            cached = self._gallery_cache.get(cache_key)
            if cached is not None:
                return cached
            self._gallery_building.add(cache_key)
            expected_signature = self._signature
        started = time.perf_counter()
        try:
            status = build_status(self.project_root, include_gallery=True, gallery_screen_id=screen_id)
            after_started = time.perf_counter()
            after = source_metadata_signature(self.project_root)
            after_seconds = time.perf_counter() - after_started
            if expected_signature is not None and after != expected_signature:
                with self._condition:
                    self._validated_at = None
                    self._gallery_cache.clear()
                raise RuntimeError("PROJECT_STATUS_SOURCES_CHANGED_DURING_GALLERY_BUILD")
            items = status.get("verification", {}).get("gallery", [])
            latest_runs = {}
            for page_id in sorted({run.get("screen_id") for run in items if isinstance(run.get("screen_id"), str)}):
                page_runs = [run for run in items if run.get("screen_id") == page_id]
                latest = select_latest_run(page_runs)
                if latest is not None:
                    latest_runs[page_id] = {
                        **run_key(latest),
                        "stale": not any(not run.get("historical") for run in page_runs),
                    }
            result = {
                "source_fingerprint": status.get("source_fingerprint"),
                "gallery_state": status.get("verification", {}).get("gallery_state", "available"),
                "screen_id": screen_id,
                "items": items,
                # Server-side latest-run decision; the client must not re-derive it (BRD-F-08).
                "latest_runs": latest_runs,
            }
            with self._condition:
                if expected_signature is not None and after == expected_signature:
                    self._gallery_cache[cache_key] = result
            _emit_board_timing("gallery_projection_complete", seconds=round(time.perf_counter() - started, 4),
                               validation_signature_seconds=round(after_seconds, 4),
                               screen_id=screen_id, runs=len(result["items"]))
            return result
        except Exception as exc:
            with self._condition:
                self._failure_generation += 1
                self._last_failure = exc
            raise
        finally:
            with self._condition:
                self._gallery_building.discard(cache_key)
                self._condition.notify_all()


def canonical_url_path(value: str) -> str | None:
    if not value or value.startswith("/") or "\\" in value or "%" in value:
        return None
    path = PurePosixPath(value)
    if (
        not path.parts
        or path.is_absolute()
        or path.as_posix() != value
        or any(part in ("", ".", "..") for part in value.split("/"))
        or ":" in path.parts[0]
    ):
        return None
    return value


def _no_symlink_components(root: Path, relative_path: str) -> Path | None:
    candidate = root.joinpath(*PurePosixPath(relative_path).parts)
    current = root
    for part in PurePosixPath(relative_path).parts:
        current = current / part
        if current.is_symlink():
            return None
    try:
        candidate.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return None
    return candidate


def resolve_reference_file(project_root: Path, status: dict, requested_path: str) -> Path | None:
    """Resolve active or manifest-bound historical references without filesystem browsing."""
    canonical = canonical_url_path(requested_path)
    if canonical is None or any(part.startswith('.') for part in PurePosixPath(canonical).parts):
        return None
    targets = list(status.get("project", {}).get("active_targets", {}).get("items", []))
    for run in status.get('verification', {}).get('gallery', []):
        reference = run['reference_path']
        revision_root = reference.split('/_history/', 1)[0] + '/_history/' + run['revision'] if '/_history/' in reference else None
        if revision_root and PurePosixPath(canonical).suffix.lower() in ('.html', '.css', '.js', '.mjs', '.png', '.jpg', '.jpeg', '.webp', '.svg', '.woff', '.woff2', '.ttf', '.ico'):
            targets.append({'availability': 'available', 'canonical_path': reference, 'reference_root': revision_root, 'reference_type': 'spa_bundle_entrypoint'})
        elif not revision_root and canonical == reference and PurePosixPath(canonical).suffix.lower() in ('.html', '.htm'):
            targets.append({'availability': 'available', 'canonical_path': reference, 'reference_root': str(PurePosixPath(reference).parent), 'reference_type': 'single_file_mockup'})
    for target in targets:
        if target.get("availability") != "available":
            continue
        target_path = target.get("canonical_path")
        reference_root = target.get("reference_root")
        if not isinstance(target_path, str) or not isinstance(reference_root, str):
            continue
        if target.get("reference_type") == "single_file_mockup":
            if canonical != target_path:
                continue
        elif target.get("reference_type") == "spa_bundle_entrypoint":
            if canonical != reference_root and not canonical.startswith(reference_root + "/"):
                continue
            if PurePosixPath(canonical).name.lower() == "revision.yaml":
                continue
        else:
            continue
        candidate = _no_symlink_components(project_root, canonical)
        if candidate is not None and candidate.is_file():
            return candidate
    return None


def resolve_source_file(project_root: Path, status: dict, requested_path: str) -> Path | None:
    canonical = canonical_url_path(requested_path)
    if canonical is None:
        return None
    references = status.get("source_references", {}).get("items", [])
    if not any(item.get("availability") == "available" and item.get("canonical_path") == canonical for item in references):
        return None
    candidate = _no_symlink_components(project_root, canonical)
    if candidate is not None and candidate.is_file():
        return candidate
    return None


def load_page_inventory(project_root: Path, page_id: str) -> dict | None:
    if not isinstance(page_id, str) or not re.fullmatch(r"PAGE-[A-Z0-9][A-Z0-9_-]*", page_id):
        return None
    records, model = observed_page_records(project_root)
    matches = [page for page in records if page["page_id"] == page_id]
    if len(matches) != 1:
        return None
    page = matches[0]
    if not page.get("html_source"):
        discovery = implementation_discovery(project_root, page, model)
        sources = [item["html_source"] for item in discovery["paths"] if item["availability"] == "available"]
        if sources:
            page = {**page, "html_source": sources[0]}
    return page


def _html_source_location(project_root: Path, page: dict) -> tuple[str, str] | None:
    source = page.get("html_source")
    canonical = canonical_url_path(source) if isinstance(source, str) else None
    if canonical is None:
        return None
    parts = PurePosixPath(canonical).parts
    if len(parts) < 5 or parts[0] != "themesource" or parts[2] != "public":
        return None
    if PurePosixPath(canonical).suffix.lower() not in (".html", ".htm"):
        return None
    if any(part.startswith(".") for part in parts):
        return None
    return canonical, PurePosixPath(*parts[:4]).as_posix()


class _PreviewDependencyParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.dependencies: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = {key.lower(): value for key, value in attrs}
        if tag.lower() == "script" and attributes.get("src"):
            self.dependencies.append(("javascript", str(attributes["src"])))
        elif tag.lower() == "link" and "stylesheet" in (attributes.get("rel") or "").lower().split() and attributes.get("href"):
            self.dependencies.append(("stylesheet", str(attributes["href"])))


def _preview_dependencies(project_root: Path, page: dict) -> list[dict[str, str | None]]:
    location = _html_source_location(project_root, page)
    source_file = _design_preview_file_for(project_root, page)
    if location is None or source_file is None:
        return []
    try:
        source_text = source_file.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return []
    parser = _PreviewDependencyParser()
    try:
        parser.feed(source_text)
        parser.close()
    except Exception:
        return []

    source_path, feature_root = location
    source_parent = PurePosixPath(source_path).parent
    dependencies: dict[tuple[str, str], dict[str, str | None]] = {}
    for kind, reference in parser.dependencies[:24]:
        parsed = urlsplit(reference.strip())
        canonical_path = None
        availability = "invalid_path"
        if parsed.scheme or parsed.netloc or parsed.path.startswith("/"):
            availability = "external_not_loaded"
        elif parsed.path and "\\" not in parsed.path and "%" not in parsed.path:
            candidate = posixpath.normpath(f"{source_parent.as_posix()}/{parsed.path}")
            if candidate.startswith(feature_root.rstrip("/") + "/") and ".." not in PurePosixPath(candidate).parts:
                canonical_path = candidate
                asset = _no_symlink_components(project_root, canonical_path)
                availability = "available" if asset is not None and asset.is_file() else "missing"
        dependencies[(kind, reference)] = {
            "kind": kind,
            "reference": reference,
            "canonical_path": canonical_path,
            "availability": availability,
            "preview_behavior": "blocked" if kind == "javascript" else "loaded_if_available",
        }
    return list(dependencies.values())


def resolve_design_preview_file(project_root: Path, page_id: str, resource_path: str = "") -> Path | None:
    page = load_page_inventory(project_root, page_id)
    if page is None:
        return None
    location = _html_source_location(project_root, page)
    if location is None:
        return None
    source, feature_root = location
    relative = source
    if resource_path:
        canonical_resource = canonical_url_path(resource_path)
        if canonical_resource is None or any(part.startswith(".") for part in PurePosixPath(canonical_resource).parts):
            return None
        relative = f"{feature_root}/{canonical_resource}"
    if PurePosixPath(relative).suffix.lower() not in PREVIEW_EXTENSIONS:
        return None
    candidate = _no_symlink_components(project_root, relative)
    if candidate is None or not candidate.is_file():
        return None
    try:
        if candidate.stat().st_size > MAX_SOURCE_BYTES:
            return None
    except OSError:
        return None
    return candidate


def _design_preview_file_for(project_root: Path, page: dict) -> Path | None:
    """Same checks as resolve_design_preview_file, but for an inventory record that is already loaded."""
    location = _html_source_location(project_root, page)
    if location is None:
        return None
    candidate = _no_symlink_components(project_root, location[0])
    try:
        if candidate is None or not candidate.is_file() or candidate.stat().st_size > MAX_SOURCE_BYTES:
            return None
    except OSError:
        return None
    return candidate if PurePosixPath(location[0]).suffix.lower() in PREVIEW_EXTENSIONS else None


_MODEL_DISCOVERY_CACHE: dict[str, tuple[tuple, dict]] = {}
_BRIDGE_ASSET_CACHE: dict[str, tuple[tuple, list[str], list[dict]]] = {}


def _asset_signature(project_root: Path, paths: list[str]) -> tuple:
    result = []
    for relative in paths:
        file = _no_symlink_components(project_root, relative)
        try:
            stat = file.stat() if file else None
            result.append((relative, stat.st_size, stat.st_mtime_ns) if stat else (relative, None))
        except OSError:
            result.append((relative, None))
    return tuple(result)


def _bson_plain(node):
    if node[0] == "doc":
        return {key: _bson_plain(value) for key, value in node[1]}
    if node[0] == "arr":
        return [_bson_plain(value) for value in node[1]]
    return node[1] if len(node) > 1 else None


def _walk_model(value, pointer=""):
    if isinstance(value, dict):
        yield pointer, value
        for key, child in value.items():
            yield from _walk_model(child, f"{pointer}/{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from _walk_model(child, f"{pointer}/{index}")


def discover_page_implementations(project_root: Path) -> dict:
    """Observed model identities and explicit call edges only; never title/file similarity.

    Exported BSON units can be incomplete. Unique exact local names resolve qualified calls;
    ambiguous names and unresolved edges remain gaps, never evidence of native implementation.
    No mxcli invocation, project write, JS execution or inferred lifecycle promotion occurs here.
    """
    from mendix_merge_preflight import peek, parse_unit

    folder = _no_symlink_components(project_root, "mprcontents")
    if folder is None or not folder.is_dir():
        return {"availability": "unavailable", "documents": [], "limitations": ["Kein exportiertes Mendix-Modell (mprcontents)."]}
    files = []
    for directory, subdirectories, filenames in os.walk(folder, followlinks=False):
        subdirectories[:] = [name for name in subdirectories if not (Path(directory) / name).is_symlink() and not getattr(Path(directory) / name, "is_junction", lambda: False)()]
        for name in filenames:
            path = Path(directory) / name
            if name.endswith(".mxunit") and not path.is_symlink():
                files.append(path)
    signature = tuple((str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in sorted(files))
    key = str(project_root.resolve())
    cached = _MODEL_DISCOVERY_CACHE.get(key)
    if cached and cached[0] == signature:
        return cached[1]
    documents, limitations = [], []
    for path in files:
        try:
            if path.stat().st_size > MAX_SOURCE_BYTES:
                raise ValueError("unit too large")
            raw = path.read_bytes()
            identity = peek(raw)
            kind = identity.get("$Type", "")
            if kind not in ("Forms$Page", "Pages$Page", "Forms$Layout", "Pages$Layout", "Forms$Snippet", "Pages$Snippet", "Microflows$Nanoflow", "Microflows$Microflow", "JavaScriptActions$JavaScriptAction"):
                continue
            # Server microflows cannot execute JavaScript Actions. Their identity is sufficient
            # for this client-render graph; decoding all server activities dominates large exports.
            record = _bson_plain(parse_unit(raw)) if kind.startswith(("Forms$", "Pages$")) or kind == "Microflows$Nanoflow" else {"$Type": kind, "Name": identity.get("Name")}
            if not isinstance(record.get("Name"), str) or not record["Name"]:
                raise ValueError("missing model identity")
            documents.append({"name": record.get("Name"), "kind": kind.split("$")[-1], "path": path.relative_to(project_root).as_posix(), "record": record, "edges": []})
        except (OSError, ValueError, IndexError, RecursionError, struct.error) as exc:
            limitations.append(f"{path.relative_to(project_root).as_posix()}: {type(exc).__name__}")
    names: dict[str, list[dict]] = {}
    for document in documents:
        if isinstance(document["name"], str):
            names.setdefault(document["name"], []).append(document)
    reference_keys = {"Nanoflow": "nanoflow", "Microflow": "microflow", "JavaScriptAction": "render_bridge"}
    for document in documents:
        for pointer, element in _walk_model(document["record"]):
            kind = element.get("$Type", "")
            references = dict(reference_keys)
            if kind.endswith("LayoutCall"):
                references["Form"] = "layout"
                references["Layout"] = "layout"
            elif kind.endswith("SnippetCall"):
                references["Form"] = "snippet"
                references["Snippet"] = "snippet"
            for field, relation in references.items():
                ref = element.get(field)
                if not isinstance(ref, str) or not ref:
                    continue
                matches = names.get(ref.rsplit(".", 1)[-1], [])
                target = matches[0] if len(matches) == 1 else None
                edge = {"relation": relation, "reference": ref, "source_path": document["path"], "pointer": f"{pointer}/{field}", "target": target}
                if not any(existing["reference"] == ref and existing["relation"] == relation for existing in document["edges"]):
                    document["edges"].append(edge)
                if target:
                    target.setdefault("qualified_names", set()).add(ref)
    for document in documents:
        document["qualified_names"] = sorted(document.get("qualified_names", set()))
    result = {"availability": "partial" if limitations else "available", "documents": documents, "limitations": limitations}
    _MODEL_DISCOVERY_CACHE[key] = (signature, result)
    return result


def _literal_ui_manifest(text: str) -> dict | None:
    """Read data literals only, excluding declarations inside comments/strings; never execute JS."""
    import ast
    token = re.compile(r'''(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|(?P<comment>//[^\n]*|/\*.*?\*/)|(?P<declaration>\b(?:const|let|var)\s+UI\s*=\s*\{)|(?P<brace>[{}])''', re.S)
    declaration = next((match for match in token.finditer(text) if match.lastgroup == "declaration" and not text[text.rfind("\n", 0, match.start()) + 1:match.start()].strip()), None)
    if declaration is None:
        return None
    depth, end = 1, None
    for match in token.finditer(text, declaration.end()):
        if match.lastgroup == "brace":
            depth += 1 if match.group() == "{" else -1
            if depth == 0:
                end = match.end()
                break
    if end is None or end - declaration.end() > 128 * 1024:
        return None
    body = text[declaration.end() - 1:end]
    literals = re.compile(r'''("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`)|(//[^\n]*|/\*.*?\*/)|(\b[A-Za-z_]\w*\b(?=\s*:))|(\b(?:true|false|null)\b)''', re.S)
    def normalize(match):
        if match.group(1):
            return match.group(1)
        if match.group(2):
            return " "
        if match.group(3):
            return repr(match.group(3))
        return {"true": "True", "false": "False", "null": "None"}[match.group(4)]
    try:
        value = ast.literal_eval(literals.sub(normalize, body))
    except (ValueError, SyntaxError, TypeError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _bridge_assets(project_root: Path, qualified_name: str) -> list[dict]:
    """Recognize a literal asset manifest, not comments, filenames or arbitrary JS evaluation."""
    if not re.fullmatch(r"[A-Za-z_][\w]*\.[A-Za-z_][\w]*", qualified_name):
        return []
    module, action = qualified_name.split(".")
    relative = f"javascriptsource/{module.lower()}/actions/{action}.js"
    source = _no_symlink_components(project_root, relative)
    if source is None or not source.is_file() or source.stat().st_size > MAX_SOURCE_BYTES:
        return []
    cache_key = str(source)
    cached = _BRIDGE_ASSET_CACHE.get(cache_key)
    if cached and cached[0] == _asset_signature(project_root, cached[1]):
        return cached[2]
    observed_paths = [relative]
    text = source.read_text(encoding="utf-8", errors="replace")
    manifest = _literal_ui_manifest(text)
    if manifest is None or not isinstance(manifest.get("roots"), list) or not isinstance(manifest.get("html"), str):
        return []
    if not all(isinstance(root, str) for root in manifest["roots"]):
        return []
    result = []
    for root in manifest["roots"]:
        prefix = f"/{module.lower()}/"
        local = root[len(prefix):] if root.startswith(prefix) else root.lstrip("/")
        feature = f"themesource/{module.lower()}/public/{local.rstrip('/')}"
        canonical = canonical_url_path(feature + "/" + manifest["html"])
        if canonical is None:
            continue
        observed_paths.append(canonical)
        asset = _no_symlink_components(project_root, canonical)
        if asset is None or not asset.is_file():
            continue
        deps = []
        css, scripts = manifest.get("css"), manifest.get("scripts")
        declared_dependencies = [("stylesheet", css)] if isinstance(css, str) else []
        if isinstance(scripts, list):
            declared_dependencies.extend(("javascript", name) for name in scripts if isinstance(name, str))
        for kind, filename in declared_dependencies:
            candidate = canonical_url_path(feature + "/" + filename)
            if candidate:
                observed_paths.append(candidate)
            file = _no_symlink_components(project_root, candidate) if candidate else None
            deps.append({"kind": kind, "reference": filename, "canonical_path": candidate, "availability": "available" if file and file.is_file() else "missing", "preview_behavior": "blocked" if kind == "javascript" else "loaded_if_available", "source": relative})
        host = re.fullmatch(r"\.([\w-]+)", manifest["host"]) if isinstance(manifest.get("host"), str) else None
        if not any(item["html_source"] == canonical for item in result):
            result.append({"html_source": canonical, "bridge_source": relative, "dependencies": deps, "host_class": host.group(1) if host else None})
    _BRIDGE_ASSET_CACHE[cache_key] = (_asset_signature(project_root, observed_paths), observed_paths, result)
    return result


def implementation_discovery(project_root: Path, page: dict, model: dict, asset_cache: dict | None = None) -> dict:
    asset_cache = {} if asset_cache is None else asset_cache
    documents = model["documents"]
    identity = page.get("mendix_page") or page.get("page_name")
    matches = [doc for doc in documents if doc["path"] == page.get("_model_path")] if page.get("_model_path") else [doc for doc in documents if identity in [doc["name"], *doc.get("qualified_names", [])]]
    resolved = matches[0] if len(matches) == 1 else None
    layout = page.get("layout_reference")
    layout_matches = [doc for doc in documents if layout and doc["kind"] == "Layout" and layout in [doc["name"], *doc.get("qualified_names", [])]]
    roots = [(resolved, [])] if resolved else []
    if not resolved and len(layout_matches) == 1:
        roots.append((layout_matches[0], [{"relation": "inventory_layout", "reference": layout, "source_path": page.get("_inventory_path"), "pointer": "/layout_reference"}]))
    paths, gaps = [], []
    direct = page.get("html_source")
    if direct:
        file = _no_symlink_components(project_root, direct) if canonical_url_path(direct) else None
        paths.append({"html_source": direct, "availability": "available" if file and file.is_file() else "missing", "steps": [{"relation": "inventory_html", "reference": direct, "source_path": page.get("_inventory_path"), "pointer": "/html_source"}], "dependencies": []})
    visited = set()
    def follow(document, steps, seen):
        if document["path"] in seen or document["path"] in visited:
            return
        visited.add(document["path"])
        if len(seen) >= 24:
            gaps.append("Discovery-Tiefe begrenzt; Ergebnis unvollständig.")
            return
        seen = seen | {document["path"]}
        for edge in document["edges"]:
            step = {key: edge[key] for key in ("relation", "reference", "source_path", "pointer")}
            chain = steps + [step]
            if edge["relation"] == "render_bridge":
                if edge["reference"] not in asset_cache:
                    asset_cache[edge["reference"]] = _bridge_assets(project_root, edge["reference"])
                assets = asset_cache[edge["reference"]]
                for asset in assets:
                    paths.append({**asset, "availability": "available", "steps": chain + [{"relation": "asset_manifest", "reference": asset["html_source"], "source_path": asset["bridge_source"], "pointer": "UI.roots + UI.html"}]})
                if not assets:
                    gaps.append(f"Render-Bridge {edge['reference']}: kein unterstütztes, auflösbares Asset-Manifest.")
            elif edge["target"]:
                follow(edge["target"], chain, seen)
            else:
                gaps.append(f"Nicht eindeutig auflösbare Modellreferenz: {edge['reference']}")
    for document, steps in roots:
        follow(document, steps, set())
    native_types = ("TextBox", "TextArea", "ComboBox", "DatePicker", "CheckBox", "ReferenceSelector", "ReferenceSetSelector", "DataGrid", "ListView", "DynamicText", "ActionButton")
    native = bool(resolved and any(element.get("$Type", "").split("$")[-1] in native_types or element.get("WidgetId", "").endswith(".Combobox") for _, element in _walk_model(resolved["record"])))
    paths.sort(key=lambda path: (any(step["relation"] in ("layout", "inventory_layout") for step in path["steps"]), len(path["steps"]), path["html_source"]))
    available = [path for path in paths if path["availability"] == "available"]
    if available:
        if native:
            classification = "HTML_FIRST_HYBRID"
        elif any(step["relation"] == "snippet" for path in available for step in path["steps"]):
            classification = "HTML_FIRST_VIA_SNIPPET"
        elif any(step["relation"] in ("layout", "inventory_layout") for path in available for step in path["steps"]):
            classification = "HTML_FIRST_VIA_LAYOUT"
        elif any(step["relation"] == "render_bridge" for path in available for step in path["steps"]):
            classification = "HTML_FIRST_VIA_RENDER_BRIDGE"
        else:
            classification = "HTML_FIRST_DIRECT"
    elif resolved and not gaps and model["availability"] == "available":
        classification = "MENDIX_NATIVE"
    else:
        classification = "UNKNOWN"
    if len(matches) > 1:
        classification = "CONFLICTING_METADATA"
        gaps.append("Mehrdeutige Modellidentität; keine automatische Zuordnung.")
    if not resolved:
        gaps.append("Inventar-Identität nicht im Modell auflösbar; Layout-Bezug ist kein Page-/Snippet-Mapping.")
    record = resolved["record"] if resolved else {}
    status = str(page.get("lifecycle_status") or page.get("artifact_status") or "").upper()
    lifecycle = status if status in ("KANONISCHE_PRODUKTIVE_PAGE", "BACKUP", "SUPERSEDED", "SCAFFOLD", "UNREACHABLE") else "UNREACHABLE" if record.get("Excluded") is True else "UNKNOWN"
    if not resolved and model["availability"] != "unavailable":
        lifecycle = "INVENTORY_ONLY"
    if page.get("_discovered"):
        lifecycle = "MISSING_IN_INVENTORY" if lifecycle == "UNKNOWN" else lifecycle
    return {"classification": classification, "confidence": "STATIC_EXPLICIT_PATH" if available else "MODEL_INSPECTION" if resolved else "INSUFFICIENT", "model_identity": {"requested": identity, "resolved": resolved["name"] if resolved else None, "kind": resolved["kind"] if resolved else None, "source_path": resolved["path"] if resolved else None}, "paths": paths, "gaps": sorted(set(gaps)), "lifecycle": lifecycle, "inventory_state": "MISSING_IN_INVENTORY" if page.get("_discovered") else "REGISTERED", "native_controls": native}


def _revision_record(project_root: Path, item: dict) -> dict:
    path = item.get("canonical_path")
    if not isinstance(path, str) or not path.startswith("planning/revisions/") or canonical_url_path(path) is None:
        return {}
    text = _read_small_text(project_root, path)
    try:
        record = yaml.safe_load(text) if text else {}
    except yaml.YAMLError:
        return {}
    return record if isinstance(record, dict) else {}


def build_authority_projection(project_root: Path, status: dict) -> dict:
    authority = product_authority(status, project_root)
    ledger = status.get("project", {}).get("revision_ledger", {}).get("items", [])
    revision_records = {item["revision_id"]: _revision_record(project_root, item) for item in ledger}
    superseded = {revision_id for revision_id, record in revision_records.items() if record.get("lifecycle_status") == "SUPERSEDED_TARGET"}
    for record in revision_records.values():
        values = record.get("supersedes", [])
        superseded.update([values] if isinstance(values, str) else [value for value in values if isinstance(value, str)] if isinstance(values, list) else [])
        previous = record.get("previous_revision")
        if isinstance(previous, int) and record.get("mockup_id"):
            superseded.update(revision_id for revision_id, other in revision_records.items() if other.get("mockup_id") == record["mockup_id"] and other.get("revision") == previous)
    active = authority["items"][0] if len(authority["items"]) == 1 else None
    active_revision = active.get("revision_id") if active else None
    references = []
    for target in status.get("project", {}).get("active_targets", {}).get("items", []):
        revision = target.get("revision_id")
        if not revision:
            matches = []
            for item in ledger:
                record = revision_records[item["revision_id"]]
                digest = record.get("artifact_hash")
                if item.get("artifact_path") == target.get("canonical_path") or (isinstance(digest, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", digest) and digest == target.get("content_hash")):
                    matches.append(item["revision_id"])
            revision = matches[0] if len(matches) == 1 else None
        if not revision and target.get("canonical_path"):
            text = _read_small_text(project_root, target["canonical_path"])
            match = re.search(r'<script\b(?=[^>]*\bid=[\"\']mocketeer-spec[\"\'])[^>]*>(.*?)</script>', text or "", re.S | re.I)
            try:
                declared = json.loads(match.group(1)).get("mockup", {}) if match else {}
            except (ValueError, AttributeError):
                declared = {}
            declared = declared if isinstance(declared, dict) else {}
            matches = [revision_id for revision_id, record in revision_records.items() if record.get("mockup_id") == declared.get("id") and record.get("revision") == declared.get("revision") and isinstance(declared.get("revision"), int)]
            revision = matches[0] if len(matches) == 1 else None
        digest = revision_records.get(revision, {}).get("artifact_hash")
        hash_state = "MATCH" if digest and digest == target.get("content_hash") else "MISMATCH" if digest and target.get("content_hash") else "NOT_RECORDED"
        current = revision == active_revision and active_revision is not None
        reference_class = "PAGE_REFERENCE" if current else "SUPERSEDED_TARGET" if revision in superseded else "HISTORICAL_REFERENCE"
        references.append({**target, "identity_hash_state": hash_state, "revision_id": revision, "authority_role": reference_class, "binding_semantics": "LEGACY_PAGE_REFERENCE" if any(source.get("source_type") == "ui_inventory" for source in target.get("authority_sources", [])) else "CURRENT_REVISION_BINDING" if current else "STALE_BINDING", "page_reference_count": len(target.get("screen_ids", []))})
    inventory = _no_symlink_components(project_root, "planning/ui-inventory")
    bindings = []
    for path in sorted(inventory.glob("*.yaml")) if inventory and inventory.is_dir() else []:
        if path.is_symlink() or is_standalone_interaction_artifact(path.relative_to(project_root).as_posix()):
            continue
        text = _read_small_text(project_root, path.relative_to(project_root).as_posix())
        try:
            page = yaml.safe_load(text) if text else None
        except yaml.YAMLError:
            continue
        if not isinstance(page, dict) or not isinstance(page.get("page_id"), str):
            continue
        reference = page.get("target_mockup") or page.get("source_mockup")
        reference_hash_state = next((item["identity_hash_state"] for item in references if item.get("canonical_path") == reference), "NOT_RECORDED")
        explicit_current = bool(active_revision and page.get("target_revision") == active_revision and reference == (active.get("artifact_path") or active.get("canonical_path")) and reference_hash_state != "MISMATCH")
        gate = active.get("binding_gate") if active else None
        binding_state = "BINDING_BLOCKED_BY_CONTRACT_GAP" if gate == "BINDING_BLOCKED_BY_CONTRACT_GAP" else "CURRENT_REVISION_BINDING" if explicit_current else "STALE_BINDING" if active and reference != (active.get("artifact_path") or active.get("canonical_path")) else "LEGACY_PAGE_REFERENCE"
        bindings.append({"page_id": page["page_id"], "page_reference": reference, "target_revision": page.get("target_revision"), "current_binding": binding_state, "reference_binding": "CURRENT_REVISION_BINDING" if explicit_current else "LEGACY_PAGE_REFERENCE", "stale_reference": bool(active and reference != (active.get("artifact_path") or active.get("canonical_path")))})
    coverage = {"inventory_records": len(bindings), "current_revision_binding": sum(item["current_binding"] == "CURRENT_REVISION_BINDING" for item in bindings), "legacy_page_reference": sum(item["reference_binding"] == "LEGACY_PAGE_REFERENCE" for item in bindings), "stale_binding": sum(item["stale_reference"] for item in bindings), "blocked_binding": sum(item["current_binding"] == "BINDING_BLOCKED_BY_CONTRACT_GAP" for item in bindings)}
    return {"current_product_authority": authority, "binding_coverage": coverage, "page_bindings": bindings, "references": references, "binding_gaps": [{"page_id": item["page_id"], "state": item["current_binding"]} for item in bindings if item["current_binding"] != "CURRENT_REVISION_BINDING"], "semantics": "Page-Referenzen belegen keinen aktuellen Sollzustand. Binding-Coverage ist Inventar-Metadaten-Coverage, kein Runtime-/Visual-PASS."}


def product_authority(status: dict, project_root: Path | None = None) -> dict:
    ledger = status.get("project", {}).get("revision_ledger", {}).get("items", [])
    active = [dict(item) for item in ledger if item.get("active_target") is True]
    for item in active:
        record = _revision_record(project_root, item) if project_root else {}
        intake = record.get("intake") if isinstance(record.get("intake"), dict) else {}
        readiness = record.get("consumer_readiness") if isinstance(record.get("consumer_readiness"), dict) else {}
        item.update({"authority_role": "ACTIVE_PRODUCT_AUTHORITY", "contract_readiness": {"refinement_status": record.get("refinement_status"), "intake_result": intake.get("result"), "upstream_status": readiness.get("upstream_status"), "partial_reason": intake.get("partial_reason")}, "binding_gate": "BINDING_BLOCKED_BY_CONTRACT_GAP" if intake.get("result") in ("PARTIAL", "FAIL", "BLOCKED") else "UNKNOWN", "runtime_evidence": "NOT_VERIFIED" if readiness.get("runtime_verified") is False else "NOT_LOADED", "visual_evidence": "NOT_LOADED"})
    if active:
        return {"state": "ACTIVE_TARGET" if len(active) == 1 else "CONFLICTING_METADATA", "role": "ACTIVE_PRODUCT_AUTHORITY" if len(active) == 1 else "CONFLICTING_METADATA", "items": active, "source": "revision_ledger"}
    targets = status.get("project", {}).get("active_targets", {}).get("items", [])
    explicit = [item for item in targets if any(source.get("source_type") != "ui_inventory" for source in item.get("authority_sources", []))]
    return {"state": "ACTIVE_TARGET" if len(explicit) == 1 else "CONFLICTING_METADATA" if explicit else "UNKNOWN", "role": "ACTIVE_PRODUCT_AUTHORITY" if len(explicit) == 1 else "CONFLICTING_METADATA" if explicit else "UNKNOWN", "items": explicit, "source": "active_revision"}


def build_page_previews(project_root: Path, status: dict, only_page_id: str | None = None) -> dict:
    records, model = observed_page_records(project_root)
    authority_details = build_authority_projection(project_root, status)
    authority = authority_details["current_product_authority"]
    references_by_path = {item.get("canonical_path"): item for item in authority_details["references"]}
    bindings_by_page = {item["page_id"]: item["current_binding"] for item in authority_details["page_bindings"]}
    gallery = status.get("verification", {}).get("gallery", [])
    gallery_loaded = status.get("verification", {}).get("gallery_state") != "not_loaded"
    finding_projection = status.get("findings", {})
    finding_state = finding_projection.get("availability")
    findings = finding_projection.get("items", [])
    targets = status.get("project", {}).get("active_targets", {}).get("items", [])
    readiness = status.get("runtime", {}).get("recorded_readiness")
    runtime_state = "NOT_RECORDED"
    if isinstance(readiness, dict):
        runtime_state = readiness.get("state") or readiness.get("status") or "RECORDED"
    pages = []

    asset_cache = {}
    for page in records:
        page_id = page["page_id"]
        if only_page_id is not None and page_id != only_page_id:
            continue
        discovery = implementation_discovery(project_root, page, model, asset_cache)
        available_paths = [item for item in discovery["paths"] if item["availability"] == "available"]
        if not page.get("html_source") and available_paths:
            page = {**page, "html_source": available_paths[0]["html_source"]}
        if not re.fullmatch(r"PAGE-[A-Z0-9][A-Z0-9_-]*", page_id):
            continue

        try:
            settings = resolve_project_ui_settings(project_root, page_id)["settings"]
            settings_available = True
        except ProjectUiConfigError:
            settings = {}
            settings_available = False
        html_setting = settings.get("html_first", {})
        mockup_setting = settings.get("mockup_driven", {})

        mockup_name = page.get("mockup_name")
        target = next((item for item in targets if isinstance(mockup_name, str) and item.get("mockup_name") == mockup_name), None)
        if target is None:
            target = next((item for item in targets if page_id in item.get("screen_ids", [])), None)
        if isinstance(mockup_name, str):
            reference_path = target.get("canonical_path") if target and target.get("availability") == "available" else None
        else:
            reference_path = page.get("target_mockup") or page.get("source_mockup")
        reference_available = bool(
            isinstance(reference_path, str) and resolve_reference_file(project_root, status, reference_path)
        )
        inventory_revision = page.get("target_revision") if isinstance(page.get("target_revision"), str) else references_by_path.get(reference_path, {}).get("revision_id")
        active_revision = target.get("revision_id") if isinstance(target, dict) and isinstance(target.get("revision_id"), str) else None
        inventory_drift = (target.get("inventory_drift") or {}).get("state", "unknown") if isinstance(target, dict) else "not_observable"

        authority_paths = {item.get("artifact_path") or item.get("canonical_path") for item in authority["items"]}
        page_runs = [{**run, "historical": bool(run.get("historical") or (authority_paths and run.get("reference_path") not in authority_paths))} for run in gallery if run.get("screen_id") == page_id]
        current_runs = [run for run in page_runs if not run.get("historical")]
        latest_run = select_latest_run(page_runs)
        parity_status = latest_run.get("parity_result", "NOT_VERIFIED") if latest_run else ("NOT_VERIFIED" if gallery_loaded else "NOT_LOADED")
        if page_runs and not current_runs:
            parity_status = "STALE"
        captures = latest_run.get("captures", []) if latest_run else []
        last_evidence = None
        if latest_run:
            last_evidence = {
                "entry_id": latest_run.get("entry_id"),
                "run_id": latest_run.get("run_id"),
                "parity_status": latest_run.get("parity_result", "NOT_VERIFIED"),
                "captured_at": max((item.get("captured_at", "") for item in captures), default=None),
                "capture_count": len(captures),
                "historical": bool(latest_run.get("historical")),
                "runtime_url": next((item.get("runtime_url") for item in captures if item.get("runtime_url")), None),
            }
        elif not gallery_loaded:
            last_evidence = {"status": "NOT_LOADED"}

        inventory_path = page.get("_inventory_path") or f"planning/ui-inventory/{page_id}.yaml"
        conflicts = []
        page_bound_findings = []
        for finding in findings:
            disposition = finding.get("authority_disposition") or {}
            if inventory_path in finding.get("source_artifact_paths", []):
                page_bound_findings.append(finding)
            if inventory_path in finding.get("source_artifact_paths", []) and disposition.get("classification") == "AUTHORITY_CONFLICT":
                conflicts.append({"id": finding.get("id"), "title": finding.get("title"), "status": disposition.get("status")})

        source_location = _html_source_location(project_root, page)
        html_source = page.get("html_source") if source_location else None
        source_exists = bool(source_location and _design_preview_file_for(project_root, page))
        intent_mode = (
            "HTML_FIRST" if html_setting.get("effective") is True else
            "MENDIX_NATIVE" if html_setting.get("effective") is False else "UNKNOWN"
        )
        fact_state = "available" if source_exists else ("missing" if html_source else "not_configured")
        # Intent (settings) and fact (resolvable HTML source) are shown separately; only a contradiction is flagged (FR-067).
        implementation = {
            **discovery,
            "intent": {"mode": intent_mode, "scope": html_setting.get("scope")},
            "fact": {"html_source_path": html_source, "html_source_availability": fact_state},
            "mismatch": True if intent_mode == "HTML_FIRST" and fact_state != "available" else (None if intent_mode == "UNKNOWN" else False),
            "mismatch_reason": "HTML_FIRST is configured but no resolvable HTML source exists." if intent_mode == "HTML_FIRST" and fact_state != "available" else None,
        }
        dependencies = _preview_dependencies(project_root, page) if source_exists else []
        for discovered_path in available_paths:
            if discovered_path["html_source"] == html_source:
                dependencies.extend(discovered_path.get("dependencies", []))
        dependencies = list({(item["kind"], item.get("canonical_path") or item["reference"]): item for item in dependencies}.values())
        composed = any(item["kind"] == "stylesheet" and item["availability"] == "available" and item.get("source") for item in dependencies)
        authority_paths = [item.get("artifact_path") or item.get("canonical_path") for item in authority["items"]]
        stale_reference = bool(authority_paths and reference_path not in authority_paths)
        page_reports = _page_reports(status, page_id)
        page_entries = [entry for entry in status.get("verification", {}).get("evidence", {}).get("entries", []) if entry.get("screen_id") == page_id]
        verified_dimensions = {name: None if not gallery_loaded and page_entries else False for name in ("static", "runtime", "visual", "behavior", "security")}
        for run in current_runs:
            resolution = run.get("parity_resolution") or {}
            if resolution.get("status") != "RESOLVED" or resolution.get("target_freshness") != "CURRENT":
                continue
            dimensions = run.get("dimensions") or {}
            verified_dimensions["static"] |= dimensions.get("model_parity") == "PASS"
            verified_dimensions["runtime"] |= dimensions.get("structural_dom_parity") == "PASS"
            verified_dimensions["visual"] |= dimensions.get("visual_whole_screen_parity") == "PASS"
            verified_dimensions["behavior"] |= dimensions.get("behavioral_parity") == "PASS"
            verified_dimensions["security"] |= dimensions.get("role_parity") == "PASS"
        pages.append({
            "page_id": page_id,
            "artifact_kind": discovery["model_identity"].get("kind") or "Inventory record",
            "lifecycle": discovery["lifecycle"],
            "inventory_state": discovery["inventory_state"],
            "current_authority": authority,
            "current_binding": bindings_by_page.get(page_id, "NOT_RECORDED"),
            "evidence_status": {"dimensions": verified_dimensions, "state": "NOT_LOADED" if not gallery_loaded and page_entries else "BOUND_CURRENT" if current_runs else "HISTORICAL" if page_runs else "REPORTED_UNBOUND" if page_reports else "NOT_RECORDED"},
            "has_defect": any(item.get("lifecycle_status") not in ("RESOLVED", "CLOSED", "SUPERSEDED") for item in page_bound_findings),
            "title": page.get("title") if isinstance(page.get("title"), str) else None,
            "page_name": page.get("page_name") or page.get("title") or page_id,
            "implementation_mode": (
                "HTML_FIRST" if html_setting.get("effective") is True else
                "MENDIX_NATIVE" if html_setting.get("effective") is False else "UNKNOWN"
            ),
            "html_first": html_setting,
            "mockup_driven": mockup_setting,
            "implementation": implementation,
            "reference": {
                "path": reference_path,
                "availability": "available" if reference_available else "unknown",
                "url": f"/reference/{reference_path}" if reference_available else None,
                "active_revision": active_revision,
                "inventory_revision": inventory_revision,
                "inventory_drift": inventory_drift,
                "stale": stale_reference,
                "authority_role": "PAGE_REFERENCE",
            },
            "parity_status": parity_status,
            "authority_conflicts": {
                "availability": (
                    "unavailable" if finding_state not in ("available", "partial") else
                    "available" if page_bound_findings else "not_observable"
                ),
                "items": conflicts,
            },
            "html_source": {
                "path": html_source,
                "availability": "available" if source_exists else ("missing" if html_source else "not_configured"),
                "preview_url": f"/design-preview/{page_id}/" if source_exists else None,
                "source_url": f"/design-preview-source/{page_id}/?view=source" if source_exists else None,
                "dependencies": dependencies,
                "limitations": ["Keine Mendix-Runtime-Evidence; fachliche Scripts, Dateninjektion und Mutation deaktiviert."] + (["Bridge-CSS geladen; native Page-Header, Theme-Kompilation und Widget-/Runtime-Kontext nicht rekonstruiert."] if composed else ["Kein expliziter Bridge-CSS-/Host-Kontext verfügbar; nur Raw-Quellvorschau."]),
                "host_class": next((item.get("host_class") for item in available_paths if item.get("host_class") and item["html_source"] == html_source), None),
                "preview_class": (
                    "COMPOSED_DESIGN_PREVIEW" if composed else
                    "RAW_FRAGMENT_PREVIEW" if source_exists and _is_html_fragment(project_root, {"path": html_source, "availability": "available"})
                    else "HTML_DOCUMENT_SOURCE_PREVIEW" if source_exists
                    else "UNAVAILABLE"
                ),
            },
            "runtime_status": {"state": runtime_state, "source": "recorded_readiness"},
            "last_verification_evidence": last_evidence,
        })
    return {"availability": "available" if records else "unavailable", "items": pages, "discovery": {"model_state": model["availability"], "limitations": model["limitations"], "model_artifacts": sum(doc["kind"] in ("Page", "Snippet", "Layout") for doc in model["documents"]), "inventory_records": sum(not page.get("_discovered") for page in records)}, "current_authority": authority}


def observed_page_records(project_root: Path) -> tuple[list[dict], dict]:
    model = discover_page_implementations(project_root)
    records = []
    inventory = _no_symlink_components(project_root, "planning/ui-inventory")
    for path in sorted(inventory.glob("*.yaml")) if inventory and inventory.is_dir() else []:
        if path.is_symlink() or is_standalone_interaction_artifact(path.relative_to(project_root).as_posix()):
            continue
        try:
            page = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(page, dict) and isinstance(page.get("page_id"), str) and PAGE_ID_PATTERN.fullmatch(page["page_id"]):
            records.append({**page, "_inventory_path": path.relative_to(project_root).as_posix()})
    registered = list(records)
    for document in model["documents"]:
        if document["kind"] not in ("Page", "Snippet", "Layout"):
            continue
        identities = [document["name"], *document.get("qualified_names", [])]
        matches = [doc for doc in model["documents"] if doc["name"] == document["name"]]
        if len(matches) == 1 and any(page.get("page_name") in identities or page.get("mendix_page") in identities for page in registered):
            continue
        synthetic = {"page_id": "PAGE-MODEL-" + hashlib.sha256(document["path"].encode()).hexdigest()[:16].upper(), "page_name": document["name"], "_model_path": document["path"], "_discovered": True}
        records.append(synthetic)
    return records, model


class _SafePreviewMarkup(HTMLParser):
    """Remove executable/navigating markup; assets stay inside the declared feature folder."""
    def __init__(self, page_id: str, source_relative: str):
        super().__init__(convert_charrefs=False)
        self.page_id = page_id
        self.source_parent = PurePosixPath(source_relative).parent.as_posix()
        self.output = []
        self.blocked = None

    def handle_starttag(self, tag, attrs):
        from html import escape
        if self.blocked:
            return
        if tag in ("script", "iframe", "object"):
            self.blocked = tag
            return
        if tag in ("meta", "base", "embed"):
            return
        safe_attrs = []
        for key, value in attrs:
            if key.lower().startswith("on") or key in ("srcdoc", "action", "formaction", "target"):
                continue
            if key in ("src", "href") and value:
                parsed = urlsplit(value)
                if value.startswith("#"):
                    pass
                elif parsed.scheme or parsed.netloc or parsed.path.startswith("/") or "\\" in parsed.path:
                    continue
                else:
                    relative = posixpath.normpath(f"{self.source_parent}/{parsed.path}")
                    if relative.startswith("../") or relative == "..":
                        continue
                    value = f"/design-preview-source/{quote(self.page_id)}/{quote(relative)}"
            safe_attrs.append(key if value is None else f'{key}="{escape(value, quote=True)}"')
        self.output.append("<" + tag + (" " + " ".join(safe_attrs) if safe_attrs else "") + ">")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if self.blocked:
            if tag == self.blocked:
                self.blocked = None
            return
        if tag not in ("meta", "base", "embed", "script", "iframe", "object"):
            self.output.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.blocked:
            self.output.append(data)

    def handle_entityref(self, name):
        if not self.blocked:
            self.output.append(f"&{name};")

    def handle_charref(self, name):
        if not self.blocked:
            self.output.append(f"&#{name};")


def safe_preview_markup(text: str, page_id: str, source_relative: str) -> str:
    parser = _SafePreviewMarkup(page_id, source_relative)
    parser.feed(text)
    parser.close()
    return "".join(parser.output)


def composed_preview_document(project_root: Path, page_id: str, preview: dict) -> bytes | None:
    from html import escape
    page = load_page_inventory(project_root, page_id)
    source = _design_preview_file_for(project_root, page) if page else None
    location = _html_source_location(project_root, page) if page else None
    if source is None or location is None:
        return None
    links = []
    for dependency in preview.get("dependencies", []):
        if dependency["kind"] != "stylesheet" or dependency["availability"] != "available":
            continue
        path = dependency.get("canonical_path") or ""
        try:
            relative = PurePosixPath(path).relative_to(PurePosixPath(location[1])).as_posix()
        except ValueError:
            continue
        links.append(f'<link rel="stylesheet" href="/design-preview-source/{quote(page_id)}/{quote(relative)}">')
    host = escape(preview.get("host_class") or "preview-context", quote=True)
    # No fabricated data/header and no runtime JS: the remaining omissions are part of the preview contract.
    document = '<!doctype html><html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' + ''.join(links)
    document += '<style>body{margin:0;padding:24px;font:14px system-ui}fieldset{border:0;margin:0;padding:0;min-width:0}.preview-note{font:14px system-ui;padding:12px;border:1px solid #808080;margin-bottom:16px}</style></head><body>'
    document += '<aside class="preview-note">COMPOSED DESIGN PREVIEW · Explizites Bridge-CSS und Host, neutraler Systemfont-Fallback statt rekonstruiertem Mendix-Theme. Keine Runtime-Daten, JS-Inhalte, native Kopfzeile oder fachliche Mutation. Nicht als visuelle Parity-Evidence verwenden.</aside>'
    source_relative = PurePosixPath(location[0]).relative_to(PurePosixPath(location[1])).as_posix()
    markup = safe_preview_markup(source.read_text(encoding="utf-8"), page_id, source_relative)
    document += f'<fieldset disabled><div class="{host}">' + markup + '</div></fieldset></body></html>'
    return document.encode("utf-8")


def _design_preview_shell(page_id: str, preview_label: str, source_relative_path: str, *, composed: bool = False) -> bytes:
    safe_id = page_id.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    safe_label = preview_label.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    encoded_source_path = "/".join(quote(part) for part in PurePosixPath(source_relative_path).parts)
    frame_url = f"/design-preview-composed/{safe_id}/" if composed else f"/design-preview-source/{safe_id}/{encoded_source_path}"
    document = (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        "<title>Design Preview</title><style>html,body{margin:0;min-height:100%;font:13px 'Segoe UI',sans-serif;background:#f1f3f1;color:#18211d}"
        "header{padding:9px 14px;background:#1d2925;color:#fff;font:11px Consolas,monospace;letter-spacing:.04em}"
        "iframe{display:block;width:100%;height:calc(100vh - 35px);border:0;background:#fff}</style></head><body>"
        f"<header>{safe_label} · {safe_id} · SCRIPTS DISABLED · NOT MENDIX RUNTIME EVIDENCE</header>"
        f"<iframe title=\"{safe_label} {safe_id}\" sandbox src=\"{frame_url}\"></iframe>"
        "</body></html>"
    )
    return document.encode("utf-8")


def resolve_builder_kit_status(project_root: Path) -> dict:
    started = time.perf_counter()
    home = Path.home()
    manifest_paths = (
        (project_root / ".mendix-page-designer-html-mode" / "manifest.json", "project"),
        (home / ".mendix-page-designer-html-mode" / "manifest.json", "global"),
    )
    manifest_state = "missing"
    manifest_version = None
    manifest_source = None
    for path, source in manifest_paths:
        if not path.is_file() or path.is_symlink():
            continue
        try:
            manifest = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            manifest_state = "invalid"
            continue
        if manifest.get("kit") != "mendix-ui-builder-kit" or manifest.get("agent") != "mendix-page-designer-html-mode":
            continue
        manifest_state = "valid"
        manifest_version = manifest.get("version") if isinstance(manifest.get("version"), str) else None
        manifest_source = source
        break

    agent_files = {
        "vscode_copilot": (
            project_root / ".github/agents/mendix-page-designer-html-mode.agent.md",
            home / ".copilot/agents/mendix-page-designer-html-mode.agent.md",
        ),
        "claude_code": (
            project_root / ".claude/agents/mendix-page-designer-html-mode.md",
            home / ".claude/agents/mendix-page-designer-html-mode.md",
        ),
        "opencode": (
            project_root / ".opencode/agents/mendix-page-designer-html-mode.md",
            home / ".config/opencode/agents/mendix-page-designer-html-mode.md",
        ),
    }
    available_agents = {
        harness: any(path.is_file() and not path.is_symlink() for path in paths)
        for harness, paths in agent_files.items()
    }
    result = {
        "availability": "available",
        "kit": "mendix-ui-builder-kit",
        "installed": manifest_state == "valid",
        "installation_state": manifest_state,
        "version": manifest_version,
        "manifest_source": manifest_source,
        "current_harness": "unknown",
        "agent": "mendix-page-designer-html-mode",
        "agent_files_available": available_agents,
        "agent_available_for_harness": None,
        "agent_delegable": None,
        "agent_observed": False,
        "delegation_reason": "The Board has no current-session harness or named-agent observation.",
        "note": "Builder Kit installation is independent from ui.implementation.html_first.",
    }
    _emit_board_timing("builder_kit_capability", seconds=round(time.perf_counter() - started, 4))
    return result


def resolve_capture_file(project_root: Path, status: dict, requested_path: str) -> Path | None:
    canonical = canonical_url_path(requested_path)
    if canonical is None:
        return None
    allowed = {capture['screenshot_path'] for run in status.get('verification', {}).get('gallery', []) for capture in run['captures']}
    return safe_file(project_root, canonical) if canonical in allowed else None


class ProjectBoardHandler(BaseHTTPRequestHandler):
    server_version = "MxAgileBoard/1"
    sys_version = ""

    @property
    def project_root(self) -> Path:
        return self.server.project_root  # type: ignore[attr-defined]

    @property
    def ui_root(self) -> Path:
        return self.server.ui_root  # type: ignore[attr-defined]

    def _send(self, status_code: int, body: bytes, content_type: str, *, is_reference: bool = False, is_preview: bool = False) -> None:
        if len(body) > MAX_SOURCE_BYTES:
            self.send_error(413)
            return
        self.send_response(status_code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        if is_preview:
            self.send_header("X-MxAgile-Evidence-Class", "DESIGN_PREVIEW")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self' data: blob:; script-src 'none'; "
                "style-src 'self' 'unsafe-inline'; connect-src 'none'; form-action 'none'; img-src 'self' data: blob:; "
                "font-src 'self' data:; frame-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'",
            )
        elif is_reference:
            # Security decision BRD-F-68 (docs/board-security-decisions.md): only the Board's own origin may frame a
            # reference. Never widen frame-ancestors beyond 'self' (no wildcard, scheme or host sources).
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self' data: blob:; script-src 'self' 'unsafe-inline'; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                "font-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'self'",
            )
        else:
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            )
        self.end_headers()
        try:
            self.wfile.write(body)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            self.log_message("CLIENT_DISCONNECT")
        finally:
            request_started = getattr(self, "_request_started_at", None)
            if request_started is not None:
                _emit_board_timing(
                    "http_response", path=urlsplit(self.path).path, status=status_code,
                    seconds=round(time.perf_counter() - request_started, 4),
                    server_age_seconds=round(time.perf_counter() - self.server.created_at, 4),
                    response_bytes=len(body),
                )

    def _read_file(self, path: Path) -> bytes | None:
        try:
            if path.stat().st_size > MAX_SOURCE_BYTES:
                return None
            return path.read_bytes()
        except OSError:
            return None

    def _status(self, *, include_git_head: bool = False) -> dict:
        status = dict(self.server.status_cache.get_summary())  # type: ignore[attr-defined]
        try:
            status["ui_settings"] = {
                "availability": "available",
                **resolve_project_ui_settings(self.project_root),
            }
        except ProjectUiConfigError:
            status["ui_settings"] = {"availability": "invalid", "page_id": None, "settings": {}}
        status["reconciliation"] = {
            "availability": "not_loaded",
            "status": "NOT_LOADED",
            "read_only": True,
            "commit_range": {"status": "NOT_LOADED", "commits": [], "spans": []},
            "watermark_gate": {"can_advance": False, "blockers": ["RECONCILIATION_NOT_LOADED"]},
            "finding_impacts": [],
            "model_semantic_review": {"status": "NOT_LOADED", "model_paths": [], "capabilities": []},
            "external_reference_candidates": [],
            "impact_resolution": {"status": "NOT_LOADED", "candidates": []},
        }
        if include_git_head:
            # Observed repository facts are cheap and known before reconciliation loads (BRD-F-01).
            head, branch = git_head_and_branch(self.project_root)
            status["reconciliation"]["commit_range"].update({"to_commit": head, "branch_ref": branch})
        return status

    def do_GET(self) -> None:
        self._request_started_at = time.perf_counter()
        parsed = urlsplit(self.path)
        if parsed.query and parsed.path not in ("/api/gallery", "/api/timeline", "/api/run-activity", "/api/page-previews") and not parsed.path.startswith(("/reference/", "/source/", "/design-preview-source/")):
            self.send_error(400)
            return
        if parsed.path == "/api/status":
            try:
                status = self._status(include_git_head=True)
                # Projection state is explicit: a stale or rebuilding projection never looks current.
                status["projection_state"] = self.server.status_cache.projection_info()  # type: ignore[attr-defined]
                payload = json.dumps(status, ensure_ascii=False, sort_keys=True).encode("utf-8")
            except Exception as exc:
                self.log_error("STATUS_BUILD_FAILED: %s", type(exc).__name__)
                payload = json.dumps({"error": "status_unavailable", "reason": type(exc).__name__}).encode("utf-8")
                self._send(503, payload, "application/json; charset=utf-8")
                return
            self._send(200, payload, "application/json; charset=utf-8")
            return

        if parsed.path == "/api/revision":
            try:
                status = self.server.status_cache.get_summary()  # type: ignore[attr-defined]
                payload = json.dumps({
                    "source_fingerprint": status.get("source_fingerprint"),
                    "run_event_revision": run_events.revision(self.project_root),
                    "projection_state": self.server.status_cache.projection_info(),  # type: ignore[attr-defined]
                }, ensure_ascii=False, sort_keys=True).encode("utf-8")
            except Exception as exc:
                self.log_error("REVISION_BUILD_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "revision_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                return
            self._send(200, payload, "application/json; charset=utf-8")
            return

        if parsed.path == "/api/run-activity":
            query = parse_qs(parsed.query, keep_blank_values=True)
            if set(query) - {"category", "limit"} or any(len(values) != 1 for values in query.values()):
                self.send_error(400)
                return
            category = query.get("category", ["all"])[0]
            raw_limit = query.get("limit", ["150"])[0]
            if category not in RunActivityService.CATEGORIES or not re.fullmatch(r"\d{1,3}", raw_limit):
                self.send_error(400)
                return
            try:
                payload = self.server.run_activity.response(category, int(raw_limit))  # type: ignore[attr-defined]
            except Exception as exc:
                self.log_error("RUN_ACTIVITY_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "run_activity_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                return
            self._send(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            return

        if parsed.path == "/api/timeline":
            filters = self.server.timeline.valid_filters(parse_qs(parsed.query, keep_blank_values=True))  # type: ignore[attr-defined]
            if filters is None:
                self.send_error(400)
                return
            try:
                code, body = self.server.timeline.response(filters)  # type: ignore[attr-defined]
            except Exception as exc:
                self.log_error("TIMELINE_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "timeline_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                return
            self._send(code, json.dumps(body, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            return

        if parsed.path.startswith("/api/page/"):
            page_id = unquote(parsed.path[len("/api/page/"):], errors="replace")
            if not PAGE_ID_PATTERN.fullmatch(page_id):
                self.send_error(404)
                return
            try:
                status = self._status()
                bound_runs = []
                if any(entry.get("screen_id") == page_id for entry in status.get("verification", {}).get("evidence", {}).get("entries", [])):
                    try:
                        bound_runs = self.server.status_cache.get_gallery(page_id).get("items", [])  # type: ignore[attr-defined]
                    except Exception:
                        bound_runs = []
                hub = build_page_hub(self.project_root, status, page_id, bound_runs=bound_runs,
                                     timeline_events=self.server.timeline.events())  # type: ignore[attr-defined]
            except Exception as exc:
                self.log_error("PAGE_HUB_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "page_hub_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                return
            if hub is None:
                self.send_error(404)
                return
            self._send(200, json.dumps(hub, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            return

        if parsed.path.startswith("/api/requirement/"):
            requirement_id = unquote(parsed.path[len("/api/requirement/"):], errors="replace")
            if not REQUIREMENT_ID_PATTERN.fullmatch(requirement_id):
                self.send_error(404)
                return
            try:
                result = build_requirement_slice(self._status(), requirement_id)
            except Exception as exc:
                self.log_error("REQUIREMENT_SLICE_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "requirement_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                return
            if result is None:
                self.send_error(404)
                return
            self._send(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            return

        if parsed.path.startswith("/page-artifact/"):
            remainder = parsed.path[len("/page-artifact/"):]
            page_id, _, raw_path = remainder.partition("/")
            try:
                requested = unquote(raw_path, errors="strict")
            except UnicodeError:
                self.send_error(404)
                return
            try:
                status = self._status()
            except Exception as exc:
                self.log_error("STATUS_BUILD_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "status_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                return
            file_path = resolve_page_artifact(self.project_root, status, page_id, requested)
            body = self._read_file(file_path) if file_path else None
            if body is None:
                self.send_error(404)
                return
            kind = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
            self._send(200, body, kind if kind.startswith("image/") else "text/plain; charset=utf-8")
            return

        if parsed.path == "/api/health":
            # CS-3: health is a view of the same snapshot; no extra scan, no project writes.
            try:
                status = self._status(include_git_head=True)
                health = build_health(status, include_diagnostics=True)
                payload = json.dumps({
                    "projection": self.server.status_cache.projection_info(),  # type: ignore[attr-defined]
                    "level": health["level"],
                    "observation_states": health["observation_states"],
                    "diagnostics_by_group": health["diagnostics"],
                    "counts": health["diagnostics_by_group"],
                    "blocking_diagnostics": health["blocking_diagnostics"],
                    "framework": health["framework"],
                }, ensure_ascii=False, sort_keys=True).encode("utf-8")
            except Exception as exc:
                self.log_error("HEALTH_BUILD_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "health_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                return
            self._send(200, payload, "application/json; charset=utf-8")
            return

        if parsed.path == "/api/gallery":
            query = parse_qs(parsed.query, keep_blank_values=True)
            if set(query) - {"screen_id"} or any(len(values) != 1 for values in query.values()):
                self.send_error(400)
                return
            screen_id = query.get("screen_id", [None])[0]
            if screen_id is not None and not re.fullmatch(r"PAGE-[A-Z0-9][A-Z0-9_-]*", screen_id):
                self.send_error(400)
                return
            try:
                payload = json.dumps(
                    self.server.status_cache.get_gallery(screen_id),  # type: ignore[attr-defined]
                    ensure_ascii=False,
                    sort_keys=True,
                ).encode("utf-8")
            except Exception as exc:
                self.log_error("GALLERY_BUILD_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "gallery_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                return
            self._send(200, payload, "application/json; charset=utf-8")
            return

        if parsed.path == "/api/reconciliation":
            try:
                started = time.perf_counter()
                full_status = self.server.status_cache.get()  # type: ignore[attr-defined]
                payload = json.dumps({
                    "source_fingerprint": full_status.get("source_fingerprint"),
                    "reconciliation": full_status.get("reconciliation"),
                }, ensure_ascii=False, sort_keys=True).encode("utf-8")
                _emit_board_timing("reconciliation_json", seconds=round(time.perf_counter() - started, 4), bytes=len(payload))
            except Exception as exc:
                self.log_error("RECONCILIATION_BUILD_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "reconciliation_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                return
            self._send(200, payload, "application/json; charset=utf-8")
            return

        if parsed.path == "/api/authority":
            try:
                projection = build_authority_projection(self.project_root, self._status())
                self._send(200, json.dumps(projection, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
            except Exception as exc:
                self.log_error("AUTHORITY_PROJECTION_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "authority_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
            return

        if parsed.path == "/api/page-previews":
            query = parse_qs(parsed.query, keep_blank_values=True)
            if query not in ({}, {"evidence": ["1"]}):
                self.send_error(400)
                return
            try:
                started = time.perf_counter()
                status = self._status()
                if query:
                    gallery = self.server.status_cache.get_gallery().get("items", [])  # type: ignore[attr-defined]
                    status = {**status, "verification": {**status.get("verification", {}), "gallery": gallery, "gallery_state": "available"}}
                projection = build_page_previews(self.project_root, status)
                payload = json.dumps({
                    **projection,
                    "availability": projection["availability"],
                    "project_settings": status["ui_settings"],
                    "builder_kit": resolve_builder_kit_status(self.project_root),
                    "items": projection["items"],
                }, ensure_ascii=False, sort_keys=True).encode("utf-8")
                _emit_board_timing("page_preview_metadata", seconds=round(time.perf_counter() - started, 4),
                                   page_count=len(projection["items"]), bytes=len(payload))
            except Exception as exc:
                self.log_error("PAGE_PREVIEW_METADATA_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "page_preview_metadata_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                return
            self._send(200, payload, "application/json; charset=utf-8")
            return

        if parsed.path.startswith("/design-preview-composed/"):
            page_id = unquote(parsed.path[len("/design-preview-composed/"):].strip("/"))
            if not PAGE_ID_PATTERN.fullmatch(page_id):
                self.send_error(404)
                return
            previews = build_page_previews(self.project_root, {}, only_page_id=page_id)["items"]
            body = composed_preview_document(self.project_root, page_id, previews[0]["html_source"]) if previews else None
            if body is None:
                self.send_error(404)
                return
            self._send(200, body, "text/html; charset=utf-8", is_preview=True)
            return

        if parsed.path.startswith("/design-preview/"):
            encoded_id = parsed.path[len("/design-preview/"):].strip("/")
            try:
                page_id = unquote(encoded_id, errors="strict")
            except UnicodeError:
                self.send_error(404)
                return
            if "/" in page_id or resolve_design_preview_file(self.project_root, page_id) is None:
                self.send_error(404)
                return
            page = load_page_inventory(self.project_root, page_id)
            location = _html_source_location(self.project_root, page) if isinstance(page, dict) else None
            fragment = _is_html_fragment(self.project_root, {
                "path": page.get("html_source") if isinstance(page, dict) else None,
                "availability": "available",
            })
            previews = build_page_previews(self.project_root, {}, only_page_id=page_id)["items"]
            composed = bool(previews and previews[0]["html_source"]["preview_class"] == "COMPOSED_DESIGN_PREVIEW")
            preview_label = "COMPOSED DESIGN PREVIEW" if composed else "RAW HTML FRAGMENT PREVIEW" if fragment else "HTML DOCUMENT SOURCE PREVIEW"
            source_relative_path = PurePosixPath(location[0]).relative_to(PurePosixPath(location[1])).as_posix() if location else ""
            self._send(200, _design_preview_shell(page_id, preview_label, source_relative_path, composed=composed), "text/html; charset=utf-8", is_preview=True)
            return

        if parsed.path.startswith("/design-preview-source/"):
            raw = parsed.path[len("/design-preview-source/"):]
            encoded_id, separator, encoded_resource = raw.partition("/")
            try:
                page_id = unquote(encoded_id, errors="strict")
                resource = unquote(encoded_resource, errors="strict") if separator else ""
            except UnicodeError:
                self.send_error(404)
                return
            query = parse_qs(parsed.query, keep_blank_values=True)
            if query not in ({}, {"view": ["source"]}) or "/" in page_id:
                self.send_error(400)
                return
            file_path = resolve_design_preview_file(self.project_root, page_id, resource)
            body = self._read_file(file_path) if file_path else None
            if body is None:
                self.send_error(404)
                return
            if query.get("view") == ["source"]:
                self._send(200, body, "text/plain; charset=utf-8")
                return
            content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
            if file_path.suffix.lower() in (".html", ".htm"):
                page = load_page_inventory(self.project_root, page_id)
                location = _html_source_location(self.project_root, page) if page else None
                if location:
                    relative = PurePosixPath(file_path.relative_to(self.project_root).as_posix()).relative_to(PurePosixPath(location[1])).as_posix()
                    body = safe_preview_markup(body.decode("utf-8"), page_id, relative).encode("utf-8")
            self._send(200, body, content_type, is_preview=True)
            return

        if parsed.path.startswith("/diagnostic-source/"):
            try:
                requested = unquote(parsed.path[len("/diagnostic-source/"):], errors="strict")
            except UnicodeError:
                self.send_error(404)
                return
            if canonical_url_path(requested) is None or safe_file(self.project_root, requested) is None:
                self.send_error(404)
                return
            try:
                status = self._status()
            except Exception as exc:
                self.log_error("STATUS_BUILD_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "status_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                return
            diagnostics = [item for item in status.get("compatibility", {}).get("diagnostics", []) if item["source_path"] == requested]
            if not diagnostics:
                self.send_error(404)
                return
            body = json.dumps({"source_path": requested, "source_content": "REDACTED", "diagnostics": diagnostics}, sort_keys=True, indent=2).encode("utf-8")
            self._send(200, body, "text/plain; charset=utf-8")
            return

        ui_name = UI_FILES.get(parsed.path)
        if ui_name:
            path = self.ui_root / ui_name
            if not path.is_file() or path.is_symlink():
                self.send_error(404)
                return
            body = self._read_file(path)
            if body is None:
                self.send_error(404)
                return
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self._send(200, body, f"{content_type}; charset=utf-8")
            return

        if parsed.path.startswith("/capture/"):
            try:
                requested = unquote(parsed.path[len('/capture/'):], errors='strict')
            except UnicodeError:
                self.send_error(404)
                return
            try:
                status = self._status()
            except Exception as exc:
                self.log_error("STATUS_BUILD_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "status_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                return
            if status.get("verification", {}).get("gallery_state") == "not_loaded":
                try:
                    gallery = self.server.status_cache.get_gallery()  # type: ignore[attr-defined]
                    status["verification"]["gallery"] = gallery["items"]
                    status["verification"]["gallery_state"] = gallery["gallery_state"]
                except Exception as exc:
                    self.log_error("GALLERY_BUILD_FAILED: %s", type(exc).__name__)
                    self._send(503, json.dumps({"error": "gallery_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                    return
            path = resolve_capture_file(self.project_root, status, requested)
            body = self._read_file(path) if path else None
            if body is None:
                self.send_error(404)
                return
            self._send(200, body, mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
            return

        if parsed.path.startswith("/reference/"):
            raw_path = parsed.path[len("/reference/"):]
            try:
                requested = unquote(raw_path, errors="strict")
            except UnicodeError:
                self.send_error(404)
                return
            try:
                status = self._status()
            except Exception as exc:
                self.log_error("STATUS_BUILD_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "status_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                return
            file_path = resolve_reference_file(self.project_root, status, requested)
            if file_path is None:
                self.send_error(404)
                return
            body = self._read_file(file_path)
            if body is None:
                self.send_error(404)
                return
            content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
            self._send(200, body, content_type, is_reference=True)
            return

        if parsed.path.startswith("/source/"):
            raw_path = parsed.path[len("/source/"):]
            try:
                requested = unquote(raw_path, errors="strict")
            except UnicodeError:
                self.send_error(404)
                return
            try:
                status = self._status()
            except Exception as exc:
                self.log_error("STATUS_BUILD_FAILED: %s", type(exc).__name__)
                self._send(503, json.dumps({"error": "status_unavailable", "reason": type(exc).__name__}).encode("utf-8"), "application/json; charset=utf-8")
                return
            file_path = resolve_source_file(self.project_root, status, requested)
            if file_path is None:
                self.send_error(404)
                return
            body = self._read_file(file_path)
            if body is None:
                self.send_error(404)
                return
            self._send(200, body, "text/plain; charset=utf-8")
            return

        if parsed.path.startswith("/run-artifact/"):
            try:
                requested = unquote(parsed.path[len("/run-artifact/"):], errors="strict")
            except UnicodeError:
                self.send_error(404)
                return
            allowed = requested.startswith(("planning/evidence/", "planning/verification-plans/", "planning/ui-inventory/",
                                            ".concord/evidence/", ".concord/delegation-handoffs/", ".concord/delegated-results/",
                                            "requirements/", "specs/"))
            candidate = safe_file(self.project_root, requested) if allowed else None
            if candidate is None or not candidate.is_file():
                self.send_error(404)
                return
            body = self._read_file(candidate)
            if body is None:
                self.send_error(404)
                return
            extension = candidate.suffix.lower()
            content_type = mimetypes.guess_type(candidate.name)[0] if extension in {".png", ".jpg", ".jpeg", ".webp", ".gif"} else "text/plain; charset=utf-8"
            self._send(200, body, content_type or "application/octet-stream")
            return

        self.send_error(404)

    def log_message(self, format_string: str, *args: object) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), format_string % args))


PAGE_ID_PATTERN = re.compile(r"^PAGE-[A-Z0-9][A-Z0-9_-]*$")
REQUIREMENT_ID_PATTERN = re.compile(r"^REQ-[A-Za-z0-9_-]{1,60}$")
ARTIFACT_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
ARTIFACT_TEXT_EXTENSIONS = {".md", ".yaml", ".yml"}
MAX_ARTIFACT_IMAGES = 500
MAX_REPORT_BYTES = 512 * 1024
_ARTIFACT_MENTION = re.compile(r"planning/evidence/(?:screenshots|analysis)/[A-Za-z0-9_./-]*[A-Za-z0-9_/-]")


def _read_small_text(project_root: Path, relative_path: str) -> str | None:
    candidate = _no_symlink_components(project_root, relative_path)
    try:
        if candidate is None or not candidate.is_file() or candidate.stat().st_size > MAX_REPORT_BYTES:
            return None
        return candidate.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def page_artifact_groups(project_root: Path, page_id: str, report_paths: list[str]) -> dict:
    """Captures and analysis documents that a Page's parity reports merely MENTION (comment text).

    A mention is a navigation aid, not Evidence: nothing here binds a capture to a verification result.
    """
    from urllib.parse import quote
    groups: list[dict] = []
    documents: list[dict] = []
    seen: set[str] = set()
    for report_path in report_paths:
        text = _read_small_text(project_root, report_path)
        for mention in _ARTIFACT_MENTION.findall(text or ""):
            mention = mention.rstrip("/.")
            if mention in seen or any(part.startswith(".") for part in PurePosixPath(mention).parts):
                continue
            seen.add(mention)
            target = _no_symlink_components(project_root, mention)
            if target is None:
                continue
            suffix = PurePosixPath(mention).suffix.lower()
            if target.is_dir() and mention.startswith("planning/evidence/screenshots/"):
                images = sorted((item for item in target.iterdir() if item.is_file() and not item.is_symlink()
                                 and item.suffix.lower() in ARTIFACT_IMAGE_EXTENSIONS), key=lambda item: item.name.casefold())
                groups.append({
                    "label": PurePosixPath(mention).name, "path": mention, "source": "parity_report_comment", "bound": False,
                    "report_path": report_path, "total": len(images),
                    "items": [{"name": item.name, "path": f"{mention}/{item.name}",
                               "url": f"/page-artifact/{page_id}/{quote(mention + '/' + item.name)}"} for item in images[:MAX_ARTIFACT_IMAGES]],
                })
            elif target.is_file() and suffix in ARTIFACT_IMAGE_EXTENSIONS:
                groups.append({"label": PurePosixPath(mention).name, "path": mention, "source": "parity_report_comment", "bound": False,
                               "report_path": report_path, "total": 1,
                               "items": [{"name": target.name, "path": mention, "url": f"/page-artifact/{page_id}/{quote(mention)}"}]})
            elif target.is_file() and suffix in ARTIFACT_TEXT_EXTENSIONS:
                documents.append({"name": target.name, "path": mention, "report_path": report_path, "url": f"/page-artifact/{page_id}/{quote(mention)}"})
    return {"groups": groups, "documents": documents}


def _page_reports(status: dict, page_id: str) -> list[dict]:
    return [item for item in status.get("verification", {}).get("parity_reports", []) if item.get("page_id") == page_id]


def resolve_page_artifact(project_root: Path, status: dict, page_id: str, requested: str) -> Path | None:
    """Only files that the Page's own parity reports mention (and that are images or analysis text) are served."""
    if not PAGE_ID_PATTERN.fullmatch(page_id):
        return None
    canonical = canonical_url_path(requested)
    if canonical is None:
        return None
    reports = [item["report_path"] for item in _page_reports(status, page_id)]
    artifacts = page_artifact_groups(project_root, page_id, reports)
    allowed = {item["path"] for group in artifacts["groups"] for item in group["items"]} | {doc["path"] for doc in artifacts["documents"]}
    if canonical not in allowed:
        return None
    path = _no_symlink_components(project_root, canonical)
    try:
        if path is None or not path.is_file() or path.stat().st_size > MAX_SOURCE_BYTES:
            return None
    except OSError:
        return None
    return path


def _dimension_summary(record: dict) -> list[dict]:
    dimensions = record.get("dimensions") if isinstance(record.get("dimensions"), dict) else {}
    result = []
    for name, value in dimensions.items():
        if isinstance(value, dict):
            note = value.get("note") or value.get("not_applicable_rationale")
            result.append({"dimension": str(name), "result": str(value.get("result")) if value.get("result") is not None else None,
                           "required": value.get("required") is not False, "note": str(note)[:240] if note else None})
        else:
            result.append({"dimension": str(name), "result": str(value), "required": True, "note": None})
    return result[:12]


def _is_html_fragment(project_root: Path, html_source: dict) -> bool | None:
    path = html_source.get("path") if isinstance(html_source, dict) else None
    if html_source.get("availability") != "available" or not isinstance(path, str):
        return None
    text = _read_small_text(project_root, path)
    if text is None:
        return None
    head = text[:8192].lower()
    return not any(marker in head for marker in ("<!doctype html", "<html"))


def build_page_hub(project_root: Path, status: dict, page_id: str, *, bound_runs: list[dict], timeline_events: list[dict]) -> dict | None:
    """Everything the Page Hub shows for ONE Page. Relationships come only from canonical fields; mentions stay labelled."""
    page_status = {**status, "verification": {**status.get("verification", {}), "gallery": bound_runs, "gallery_state": "available"}}
    preview = next((item for item in build_page_previews(project_root, page_status, only_page_id=page_id)["items"] if item["page_id"] == page_id), None)
    if preview is None:
        return None
    inventory = load_page_inventory(project_root, page_id) or {}
    inventory_path = f"planning/ui-inventory/{page_id}.yaml"
    for candidate in sorted((_no_symlink_components(project_root, "planning/ui-inventory") or project_root).glob("*.yaml")):
        try:
            if yaml.safe_load(candidate.read_text(encoding="utf-8")).get("page_id") == page_id:
                inventory_path = candidate.relative_to(project_root).as_posix()
                break
        except (OSError, yaml.YAMLError, AttributeError):
            continue
    reports = _page_reports(status, page_id)
    report_paths = [item["report_path"] for item in reports]
    artifacts = page_artifact_groups(project_root, page_id, report_paths)

    def recorded_in(path: str) -> dict | None:
        found = [event for event in timeline_events if (event.get("source") or {}).get("path") == path and event.get("commit")]
        if not found:
            return None
        newest = max(found, key=lambda event: event["occurred_epoch"])
        return {"commit": newest["commit"]["short"], "committed_at": newest["occurred_at"], "subject": newest["commit"]["subject"][:120]}

    report_items = []
    for item in reports:
        text = _read_small_text(project_root, item["report_path"])
        try:
            record = yaml.safe_load(text) if text else {}
        except yaml.YAMLError:
            record = {}
        record = record if isinstance(record, dict) else {}
        report_items.append({
            **item, "evidence_level": record.get("evidence_level") if isinstance(record.get("evidence_level"), str) else None,
            "target_mockup": record.get("target_mockup") if isinstance(record.get("target_mockup"), str) else None,
            "app_url": record.get("app_url") if isinstance(record.get("app_url"), str) else None,
            "dimensions": _dimension_summary(record), "recorded_in": recorded_in(item["report_path"]),
            "source_url": f"/source/{item['report_path']}",
        })
    report_items.sort(key=lambda item: (item.get("verified_at") or "", item["report_path"]), reverse=True)
    authority = product_authority(status, project_root)
    authority_details = build_authority_projection(project_root, status)
    binding = next((item for item in authority_details["page_bindings"] if item["page_id"] == page_id), None)
    reference_identity = next((item for item in authority_details["references"] if item.get("canonical_path") == preview["reference"].get("path")), None)
    if reference_identity:
        preview["reference"]["inventory_revision"] = preview["reference"].get("inventory_revision") or reference_identity.get("revision_id")
        preview["reference"]["identity_hash_state"] = reference_identity.get("identity_hash_state")
    authority_paths = {item.get("artifact_path") or item.get("canonical_path") for item in authority["items"]}
    ledger_items = status.get("project", {}).get("revision_ledger", {}).get("items", [])
    for report in report_items:
        report["stale"] = bool(authority_paths and report.get("target_mockup") and report["target_mockup"] not in authority_paths)
        report["verified_revision"] = next((item.get("revision_id") for item in ledger_items if item.get("artifact_path") == report.get("target_mockup")), None)
    bound_runs = [{**run, "historical": bool(run.get("historical") or (authority_paths and run.get("reference_path") not in authority_paths))} for run in bound_runs]
    report_index = {report["report_path"]: report for report in report_items}
    for group in artifacts["groups"]:
        report = report_index.get(group["report_path"], {})
        group.update({"stale": report.get("stale", False), "revision": report.get("verified_revision"), "scenario": report.get("scenario_id"), "role": "UNKNOWN", "state": "UNKNOWN", "capture_class": "REPORTED_UNBOUND_IMAGE"})

    entries = [entry for entry in status.get("verification", {}).get("evidence", {}).get("entries", []) if entry.get("screen_id") == page_id]
    targets = [target for target in status.get("project", {}).get("active_targets", {}).get("items", [])
               if page_id in (target.get("screen_ids") or [])
               or (inventory.get("mockup_name") and target.get("mockup_name") == inventory.get("mockup_name"))]
    ledger = [item for item in status.get("project", {}).get("revision_ledger", {}).get("items", []) if page_id in (item.get("screens") or [])]
    decisions = [item for item in status.get("decisions", {}).get("items", []) if page_id in (item.get("affected_screens") or [])]
    requirement_index = {item["id"]: item for item in status.get("requirements", {}).get("items", [])}
    requirements: dict[str, dict] = {}
    for decision in decisions:
        for requirement_id in decision.get("affected_requirements", []):
            entry = requirements.setdefault(requirement_id, {"id": requirement_id, "title": (requirement_index.get(requirement_id) or {}).get("title"),
                                                              "status": (requirement_index.get(requirement_id) or {}).get("status"), "via": []})
            entry["via"].append(decision["id"])
    findings = [item for item in status.get("findings", {}).get("items", []) if inventory_path in (item.get("source_artifact_paths") or [])]
    mismatch = (preview.get("implementation") or {}).get("mismatch")
    attention = []
    if reports and not entries:
        attention.append({"code": "PARITY_NOT_BOUND", "text": "Parity wurde berichtet, ist aber an keine Evidenz gebunden (kein Evidence-Manifest)."})
    if not reports:
        attention.append({"code": "NO_PARITY_REPORT", "text": "Es gibt keinen Parity-Report für diese Page."})
    if mismatch:
        attention.append({"code": "INTENT_FACT_MISMATCH", "text": (preview.get("implementation") or {}).get("mismatch_reason") or "Absicht und Fakt der Implementierung widersprechen sich."})
    if preview["html_source"]["availability"] == "available" and preview["implementation_mode"] != "HTML_FIRST":
        attention.append({"code": "HTML_SOURCE_PRESENT_SETTING_OFF", "text": "Eine HTML-Quelle liegt vor, die Projekt-Einstellung html_first ist jedoch aus (Einstellung ≠ Artefakt)."})
    if preview["reference"]["availability"] != "available":
        attention.append({"code": "REFERENCE_UNAVAILABLE", "text": "Die Referenz (Mockup) ist nicht auffindbar."})
    if preview["reference"].get("inventory_drift") in ("mismatch", "unknown"):
        page_revision = preview["reference"].get("inventory_revision") or "UNKNOWN"
        active_revision = preview["reference"].get("active_revision") or "UNKNOWN"
        attention.append({
            "code": "ACTIVE_TARGET_INVENTORY_DRIFT",
            "text": f"Page-Inventar bindet {page_revision}; aktive Mockup-Revision ist {active_revision}.",
        })
    reference_path = preview["reference"].get("path")
    checked_against = report_items[0].get("target_mockup") if report_items else None
    if reference_path and checked_against and reference_path != checked_against:
        attention.append({"code": "REFERENCE_DIFFERS_FROM_REPORT_TARGET",
                          "text": f"Die Referenz der Page ({PurePosixPath(reference_path).name}) weicht vom Prüfziel des letzten Parity-Reports ({PurePosixPath(checked_against).name}) ab."})
    if report_items and report_items[0].get("reported_result") in ("PARTIAL", "FAIL"):
        attention.append({"code": "PARITY_RESULT_" + str(report_items[0]["reported_result"]), "text": f"Letztes berichtetes Ergebnis: {report_items[0]['reported_result']}."})
    for gap in preview["implementation"].get("gaps", []):
        attention.insert(0, {"code": "DISCOVERY_OR_IDENTITY_GAP", "text": gap})
    if preview["reference"].get("stale"):
        attention.insert(0, {"code": "STALE_PAGE_REFERENCE", "text": "Page-Referenz ist nicht die aktuelle Produkt-Authority. Vor der nächsten Prüfung die explizite Page-Rebindung klären."})
    dimension_status = preview["evidence_status"]["dimensions"]
    recommended = "Defekte und Contract-Konflikte zuerst klären." if preview["has_defect"] or preview["authority_conflicts"]["items"] else "Inventar-Identität explizit auf Page/Layout/Snippet binden." if preview["lifecycle"] == "INVENTORY_ONLY" else "Page-Referenz gegen ACTIVE_TARGET reconciliieren." if preview["reference"].get("stale") else "Aktuelle Runtime-, Visual-, Behavior- und Role-Evidence aufnehmen und in einem Manifest binden."
    unmapped = []
    if preview["lifecycle"] == "INVENTORY_ONLY":
        records, model = observed_page_records(project_root)
        for record in records:
            if not record.get("_discovered"):
                continue
            discovery = implementation_discovery(project_root, record, model)
            if discovery["model_identity"].get("kind") in ("Snippet", "Layout") and discovery["classification"].startswith("HTML_FIRST"):
                unmapped.append({"page_id": record["page_id"], "name": record["page_name"], "classification": discovery["classification"], "paths": discovery["paths"], "binding": "NOT_MAPPED_TO_INVENTORY_ALIAS"})
    return {
        "page_id": page_id, "page_name": preview["page_name"], "title": inventory.get("title") if isinstance(inventory.get("title"), str) else None,
        "unmapped_implementations": unmapped,
        "summary": {"implementation_type": preview["implementation"]["classification"], "current_active_target": authority, "current_binding": binding["current_binding"] if binding else "NOT_RECORDED", "reference_revision": preview["reference"].get("inventory_revision"), "last_verified_against": report_items[0].get("verified_revision") or report_items[0].get("target_mockup") if report_items else None, "static_evidence": "STATIC_EXPLICIT_PATH" if preview["implementation"]["paths"] else "NOT_RECORDED", "evidence_dimensions": dimension_status, "open_gaps": len(attention), "stale_reports": sum(report["stale"] for report in report_items), "recommended_next_action": recommended, "lifecycle": preview["lifecycle"], "inventory_state": preview["inventory_state"]},
        "purpose": (str(inventory.get("purpose")).strip()[:600] if inventory.get("purpose") else None),
        "implementation": {**(preview.get("implementation") or {}), "mode": preview["implementation_mode"]},
        "mockup_driven": preview.get("mockup_driven"),
        "authority": {"active_targets": [{key: target.get(key) for key in ("reference_id", "canonical_path", "revision_id", "mockup_name", "authoritative_state")} for target in targets],
                      "revision_ledger": [{"revision_id": item["revision_id"], "active_target": item["active_target"]} for item in ledger]},
        "visuals": {
            "reference": preview["reference"],
            "design_preview": {**preview["html_source"], "fragment": _is_html_fragment(project_root, preview["html_source"])},
            "runtime": {"recorded_readiness": preview.get("runtime_status"),
                        "app_urls": sorted({item["app_url"] for item in report_items if item.get("app_url")})[:3]},
            "captures": {
                "bound_runs": [{key: run.get(key) for key in ("entry_id", "run_id", "scenario_id", "revision", "parity_result", "historical", "reference_path", "captures")} for run in bound_runs[:6]],
                "reported": artifacts["groups"], "documents": artifacts["documents"],
            },
        },
        "parity": {"reports": report_items, "evidence_binding": {"state": "BOUND" if entries else "NOT_RECORDED", "entries": len(entries)},
                   "model_commit_fingerprint": {"observation_state": "NOT_RECORDED"}},
        "context": {"decisions": [{key: item.get(key) for key in ("id", "title", "status", "created_at", "confirmed_at")} for item in decisions],
                    "requirements": list(requirements.values()),
                    "findings": [{"id": item["id"], "title": item.get("title"), "lifecycle_status": item.get("lifecycle_status"), "blocking": item.get("blocking")} for item in findings],
                    "tasks": {"observation_state": "NOT_OBSERVABLE", "items": [],
                              "note": "Das Datenmodell kennt keine kanonische Beziehung zwischen Task und Page."}},
        "sources": {"inventory": None if inventory.get("_discovered") else inventory_path, "inventory_url": None if inventory.get("_discovered") else f"/diagnostic-source/{inventory_path}", "model": inventory.get("_model_path"), "reports": report_paths},
        "attention": attention,
    }


def build_requirement_slice(status: dict, requirement_id: str) -> dict | None:
    requirement = next((item for item in status.get("requirements", {}).get("items", []) if item["id"] == requirement_id), None)
    if requirement is None:
        return None
    decisions = [item for item in status.get("decisions", {}).get("items", []) if requirement_id in (item.get("affected_requirements") or [])]
    pages = sorted({page for decision in decisions for page in (decision.get("affected_screens") or [])})
    return {
        "requirement": requirement,
        "assessment": requirement.get("delivery_assessment"),
        "traceability": {
            "tasks": [item for item in status.get("delivery", {}).get("tasks", {}).get("items", []) if requirement_id in (item.get("requirement_ids") or [])],
            "test_contracts": [item for item in status.get("verification", {}).get("test_contracts", {}).get("items", []) if requirement_id in (item.get("requirement_ids") or [])],
            "evidence": [item for item in status.get("verification", {}).get("evidence", {}).get("entries", []) if requirement_id in (item.get("requirement_ids") or [])],
            "findings": [item for item in status.get("findings", {}).get("items", []) if requirement_id in (item.get("requirement_ids") or [])],
            "decisions": decisions,
            "pages_via_decisions": pages,
        },
    }


class TimelineService:
    """Serves the derived project timeline without repository analysis on the request path.

    The Git-history reconstruction runs once in the background (and incrementally when HEAD moves);
    requests only filter the in-memory index. Never writes into the project.
    """

    FILTER_PATTERNS = {
        "from": r"\d{4}-\d{2}-\d{2}", "to": r"\d{4}-\d{2}-\d{2}", "limit": r"\d{1,3}", "min_significance": r"[1-3]",
        "include_mentions": r"[01]", "cursor": r"\d{1,12}:EV-[0-9a-f]{16}", "entity": r"[a-z_]{2,24}:[A-Za-z0-9._-]{1,80}",
        "authority": r"CANONICAL_RECORD|GIT_DERIVED|COMMIT_TRAILER|GIT_MENTION", "lane": r"attributed|unattributed",
    }

    def __init__(self, project_root: Path):
        self.project_root = project_root
        self._thread: threading.Thread | None = None
        self._ready = False
        self._error: str | None = None
        self._lock = threading.Lock()
        self._module = None
        try:
            import build_project_timeline
            self._module = build_project_timeline
        except Exception as exc:  # distributions without the module keep the Board working
            self._error = type(exc).__name__
        self.start()

    def start(self) -> None:
        if self._module is None:
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._build, name="mxagile-timeline-index", daemon=True)
            self._thread.start()

    def _build(self) -> None:
        started = time.perf_counter()
        try:
            self._module.get_index(self.project_root, ttl=0.0)
            self._ready, self._error = True, None
        except Exception as exc:
            self._error = type(exc).__name__
        _emit_board_timing("timeline_index", seconds=round(time.perf_counter() - started, 3), ready=self._ready)

    def events(self) -> list[dict]:
        """In-memory index events (empty while building or without Git); never triggers a scan on the request path."""
        if self._module is None or not self._ready or (self._thread is not None and self._thread.is_alive()):
            return []
        try:
            index = self._module.get_index(self.project_root, ttl=3.0)
        except Exception:
            return []
        return index["events"] if index["state"] == "READY" else []

    def valid_filters(self, query: dict[str, list[str]]) -> dict[str, str] | None:
        allowed = set(self._module.FILTER_KEYS) if self._module else set()
        if set(query) - allowed or any(len(values) != 1 for values in query.values()):
            return None
        filters: dict[str, str] = {}
        for key, (value,) in query.items():
            pattern = self.FILTER_PATTERNS.get(key)
            if key == "group":
                pattern = "|".join(self._module._TYPE_GROUPS)
            elif pattern is None:
                pattern = r"[A-Za-z0-9._:-]{1,80}"
            if not re.fullmatch(pattern, value):
                return None
            filters[key] = value
        return filters

    def response(self, filters: dict[str, str]) -> tuple[int, dict]:
        if self._module is None:
            return 200, {"events": [], "next_cursor": None, "total": 0, "index": {"state": "UNAVAILABLE", "reason": self._error}}
        if self._thread is not None and self._thread.is_alive():
            return 200, {"events": [], "next_cursor": None, "total": 0, "index": {"state": "BUILDING", "reason": None}}
        if not self._ready:
            if self._error:
                return 200, {"events": [], "next_cursor": None, "total": 0, "index": {"state": "ERROR", "reason": self._error}}
            self.start()
            return 200, {"events": [], "next_cursor": None, "total": 0, "index": {"state": "BUILDING", "reason": None}}
        index = self._module.get_index(self.project_root, ttl=3.0)  # HEAD moved -> incremental, otherwise memory
        if index["state"] != "READY":
            return 200, {"events": [], "next_cursor": None, "total": 0, "index": index["meta"]}
        return 200, self._module.query(index, filters)


class RunActivityService:
    """Validated operational history; it never feeds the canonical project status projection."""

    CATEGORIES = {"all", "delivery", "children", "verification", "gates", "recovery", "updates", "warnings"}
    TYPE_CATEGORIES = {
        "delivery": {"delivery_authorized", "delivery_blocked", "publication_requested"},
        "children": {"child_started", "child_completed", "child_accepted", "child_partial", "child_rejected", "child_stale", "child_needs_human"},
        "verification": {"verdict_received", "repair_round_started"},
        "gates": {"gate_evaluated", "gate_invalidated"},
        "recovery": {"lifecycle_resync_started", "lifecycle_resync_completed", "context_stale", "recovery_required", "run_interrupted", "run_resumed"},
        "updates": {"update_started", "update_partial", "update_completed", "migration_started", "migration_completed"},
    }

    def __init__(self, project_root: Path):
        self.project_root = project_root.resolve()

    def response(self, category: str = "all", limit: int = 150) -> dict:
        if not 1 <= limit <= 500:
            raise ValueError("RUN_ACTIVITY_LIMIT_OUT_OF_RANGE")
        snapshot = run_events.read_events(self.project_root, limit=run_events.MAX_EVENTS)
        events = snapshot["events"]
        if category == "warnings":
            events = [event for event in events if event["event_class"] == "DIAGNOSTIC" or event["event_type"] in {"delivery_blocked", "child_rejected", "child_stale", "child_needs_human", "gate_invalidated", "recovery_required"}]
        elif category != "all":
            events = [event for event in events if event["event_type"] in self.TYPE_CATEGORIES[category]]
        return {"events": events[-limit:], "active_runs": run_events.active_runs(snapshot["events"]),
                "total_valid": snapshot["total_valid"], "invalid_lines": snapshot["invalid_lines"],
                "partial_tail_files": snapshot["partial_tail_files"], "truncated": snapshot["truncated"],
                "order": "chronological_oldest_to_newest", "state_authority": "canonical_artifacts"}


class ProjectBoardServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(
        self,
        project_root: Path,
        ui_root: Path,
        port: int,
        *,
        background_refresh: bool = False,
        persist_cache: bool = False,
    ):
        started = time.perf_counter()
        self.project_root = project_root.resolve()
        self.ui_root = ui_root.resolve()
        self.status_cache = ProjectStatusCache(self.project_root, persist=persist_cache)
        self.timeline = TimelineService(self.project_root)
        self.run_activity = RunActivityService(self.project_root)
        # Requests trust a snapshot validated within this window; legacy mode keeps per-request validation.
        self.status_cache.request_window = 0.0 if legacy_cache_mode() else VALIDATION_WINDOW_SECONDS
        self._refresh_stop = threading.Event()
        self._refresh_thread: threading.Thread | None = None
        super().__init__(("127.0.0.1", port), ProjectBoardHandler)
        self.created_at = time.perf_counter()
        self.startup_seconds = self.created_at - started
        if background_refresh and not legacy_cache_mode():
            self._refresh_thread = threading.Thread(target=self._refresh_loop, name="mxagile-board-revalidate", daemon=True)
            self._refresh_thread.start()
        _emit_board_timing("server_bound", seconds=round(self.startup_seconds, 4), port=self.server_port)

    def _refresh_loop(self) -> None:
        interval = BACKGROUND_REFRESH_SECONDS
        while not self._refresh_stop.wait(interval):
            started = time.perf_counter()
            try:
                self.status_cache.revalidate()
            except Exception as exc:  # surfaced via projection_info on the next request
                _emit_board_timing("background_revalidate_failed", reason=type(exc).__name__)
            # Adaptive pacing bounds idle CPU: at most ~1/3 of wall time is spent on validation.
            interval = max(BACKGROUND_REFRESH_SECONDS, 3 * (time.perf_counter() - started))

    def server_close(self) -> None:
        self._refresh_stop.set()
        super().server_close()


def default_project_root() -> Path:
    script_path = Path(__file__).resolve()
    for parent in script_path.parents:
        if parent.name != ".mxagile" and (parent / ".mxagile").is_dir():
            return parent
    return Path.cwd().resolve()


def main() -> int:
    parser = argparse.ArgumentParser(description="Serve the read-only MxAgile project board on loopback.")
    parser.add_argument("--project-root", type=Path, default=default_project_root())
    parser.add_argument("--ui-root", type=Path, help="optional Board payload directory for isolated framework development; project data stays read-only")
    parser.add_argument("--port", type=int, default=8765, help="loopback port; 0 lets the operating system choose a free port (printed in the ready line)")
    parser.add_argument("--open", action="store_true", help="open the board URL in the default browser")
    args = parser.parse_args()
    root = args.project_root.resolve()
    ui_root = args.ui_root.resolve() if args.ui_root else root / ".mxagile" / "board"
    if not (root / ".mxagile").is_dir() or not (ui_root / "index.html").is_file():
        print("Project board payload unavailable", file=sys.stderr)
        return 2
    try:
        server = ProjectBoardServer(root, ui_root, args.port, background_refresh=True, persist_cache=True)
    except OSError as exc:
        print(f"Project board could not bind to loopback ({type(exc).__name__})", file=sys.stderr)
        return 2
    # flush: a parent process reading the pipe (Board smoke, --port 0) must see the ready line immediately
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"MxAgile Board: {url}", flush=True)
    print(f"Project root: {root}\nBoard UI root: {ui_root}", flush=True)
    if args.open:
        try:
            if not webbrowser.open(url, new=2):
                print("Default browser could not be opened; use the URL above.", file=sys.stderr)
        except Exception as exc:
            print(f"Default browser could not be opened ({type(exc).__name__}); use the URL above.", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())