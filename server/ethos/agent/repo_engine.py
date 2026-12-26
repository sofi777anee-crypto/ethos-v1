"""Software engineering engine: repository inspection, precise patches, tests, lint/typecheck, diff/revert and pre-push verification."""

from __future__ import annotations

from datetime import datetime, timezone
import difflib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from typing import Any, Dict, List, Optional
from uuid import uuid4

from .backends import build_safe_env
from .delivery_gate import verify_path


_SKIP_DIRS = {
    ".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
    ".gradle", ".kotlin", ".idea", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "target", "coverage", ".next", ".nuxt", "vendor", "Pods", ".tox",
}
_SOURCE_EXTS = {
    ".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".jsx": "JavaScript",
    ".java": "Java", ".kt": "Kotlin", ".kts": "Kotlin", ".go": "Go", ".rs": "Rust",
    ".c": "C", ".h": "C", ".cpp": "C++", ".hpp": "C++", ".cs": "C#", ".rb": "Ruby",
    ".php": "PHP", ".swift": "Swift", ".dart": "Dart", ".html": "HTML", ".css": "CSS",
    ".scss": "SCSS", ".sql": "SQL", ".sh": "Shell",
}
_MANIFESTS = (
    "pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "Pipfile",
    "package.json", "tsconfig.json", "deno.json", "Cargo.toml", "go.mod",
    "pom.xml", "build.gradle", "build.gradle.kts", "Makefile", "Dockerfile",
    "composer.json", "Gemfile", "mix.exs", "pubspec.yaml",
)
_COMMIT_JUNK_EXCLUDES = (
    ":(exclude).kotlin", ":(exclude).eval_results", ":(exclude)__pycache__",
    ":(exclude)*.pyc", ":(exclude).pytest_cache", ":(exclude).mypy_cache",
    ":(exclude)node_modules", ":(exclude).DS_Store", ":(exclude)*.tmp",
    ":(exclude)*.log", ":(exclude).env", ":(exclude).venv", ":(exclude)venv",
)
_PATCH_PATH_RE = re.compile(r"^(?:diff --git a/(.+?) b/(.+)|(?:\+\+\+|---) (?:[ab]/)?(.+?)(?:\t.*)?)$")
_TEST_FILE_RE = re.compile(r"(^|/)(test_[^/]+\.py|[^/]+_test\.py)$")
_NODE_TEST_RE = re.compile(r"(^|/)([^/]+\.(test|spec)\.[cm]?[jt]sx?)$")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class RepoEngine:
    """Workspace-scoped software engineering tools used by the agent's repo_* tools."""

    def __init__(self, workspace_dir: Path, backup_dir: Optional[Path] = None) -> None:
        self.workspace_dir = Path(workspace_dir).resolve()
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        self.backup_dir = (
            Path(backup_dir).resolve()
            if backup_dir is not None
            else (self.workspace_dir.parent / "data" / "repo_backups").resolve()
        )
        self._touched: Dict[str, List[str]] = {}

    def _record_touched(self, repo: Path, rels: List[str]) -> None:
        key = self._rel_to(self.workspace_dir, repo)
        current = self._touched.setdefault(key, [])
        for rel in rels:
            if rel and rel not in current:
                current.append(rel)

    def touched_files(self, repo_dir: str = ".") -> List[str]:
        """Repository-relative files edited through apply_patch in this process."""
        try:
            key = self._rel_to(self.workspace_dir, self._safe_dir(repo_dir))
        except Exception:
            return []
        return list(self._touched.get(key) or [])

    # ------------------------------------------------------------------
    # Path / process helpers
    # ------------------------------------------------------------------
    def _safe_dir(self, repo_dir: str) -> Path:
        target = (self.workspace_dir / (repo_dir or ".")).resolve()
        if not target.is_relative_to(self.workspace_dir):
            raise PermissionError("Repository path escapes the workspace.")
        if not target.is_dir():
            raise FileNotFoundError(f"Repository directory not found: {repo_dir}")
        return target

    def _safe_file(self, repo: Path, rel: str) -> Path:
        clean = str(rel or "").strip()
        if not clean or clean.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", clean):
            raise PermissionError("Absolute paths are not allowed.")
        target = (repo / clean).resolve()
        if not target.is_relative_to(repo):
            raise PermissionError("Path escapes the repository.")
        return target

    @staticmethod
    def _rel_to(repo: Path, target: Path) -> str:
        try:
            return target.resolve().relative_to(repo.resolve()).as_posix()
        except ValueError:
            return str(target)

    def _rel_ws(self, repo: Path, rel_repo: str) -> str:
        return self._rel_to(self.workspace_dir, repo / rel_repo)

    @staticmethod
    def _env() -> Dict[str, str]:
        return build_safe_env({
            "GIT_TERMINAL_PROMPT": "0",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        })

    def _run(
        self,
        args: List[str],
        cwd: Path,
        timeout: int = 60,
        *,
        input_text: Optional[str] = None,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                args,
                cwd=str(cwd),
                env=self._env(),
                input=input_text,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            return {
                "returncode": proc.returncode,
                "stdout": (proc.stdout or "")[:20000],
                "stderr": (proc.stderr or "")[:8000],
                "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            }
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            return {
                "returncode": 124,
                "stdout": str(out)[:8000],
                "stderr": (str(err) + f"\nTimed out after {timeout}s")[:8000],
                "timed_out": True,
                "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            }
        except Exception as exc:
            return {
                "returncode": 127,
                "stdout": "",
                "stderr": f"{type(exc).__name__}: {exc}",
                "duration_ms": round((time.perf_counter() - t0) * 1000, 1),
            }

    def _run_shell(self, command: str, cwd: Path, timeout: int = 180) -> Dict[str, Any]:
        return self._run(["/bin/sh", "-c", command], cwd, timeout=timeout)

    def _git(self, repo: Path, args: List[str], timeout: int = 60) -> Dict[str, Any]:
        if not shutil.which("git"):
            return {"returncode": 127, "stdout": "", "stderr": "git is not installed"}
        return self._run(["git"] + args, repo, timeout=timeout)

    def _is_git_repo(self, repo: Path) -> bool:
        if not (repo / ".git").exists():
            # Allow a directory inside a parent repository.
            res = self._git(repo, ["rev-parse", "--is-inside-work-tree"])
            return res.get("returncode") == 0 and "true" in (res.get("stdout") or "").lower()
        res = self._git(repo, ["rev-parse", "--is-inside-work-tree"])
        return res.get("returncode") == 0 and "true" in (res.get("stdout") or "").lower()

    @staticmethod
    def _git_root(repo: Path) -> Path:
        res = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(repo),
            env=RepoEngine._env(),
            capture_output=True,
            text=True,
            timeout=15,
        )
        if res.returncode == 0 and (res.stdout or "").strip():
            return Path(res.stdout.strip()).resolve()
        return repo

    # ------------------------------------------------------------------
    # Repository inspection
    # ------------------------------------------------------------------
    def _walk_files(self, repo: Path, max_files: int = 400) -> List[str]:
        files: List[str] = []
        for dirpath, dirnames, filenames in os.walk(repo):
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in _SKIP_DIRS and not d.startswith(".") or d in (".github",)
            )
            for name in sorted(filenames):
                if name.endswith((".pyc", ".pyo")) or name == ".DS_Store":
                    continue
                rel = Path(dirpath, name).relative_to(repo).as_posix()
                files.append(rel)
                if len(files) >= max_files:
                    return files
        return files

    def _detect_commands(self, repo: Path, files: List[str]) -> Dict[str, Optional[str]]:
        commands: Dict[str, Optional[str]] = {
            "test": None, "lint": None, "typecheck": None, "build": None,
            "package_manager": None, "test_framework": None,
        }
        py_tests = [f for f in files if _TEST_FILE_RE.search(f)]
        has_tests_dir = (repo / "tests").is_dir() and any(f.startswith("tests/") and f.endswith(".py") for f in files)
        if py_tests or has_tests_dir:
            if importlib.util.find_spec("pytest") is not None:
                commands["test"] = "python3 -m pytest -q"
                commands["test_framework"] = "pytest"
            else:
                commands["test"] = (
                    "python3 -m unittest discover -s tests -v" if has_tests_dir
                    else "python3 -m unittest discover -v"
                )
                commands["test_framework"] = "unittest"

        pkg_file = repo / "package.json"
        if pkg_file.is_file():
            try:
                pkg = json.loads(pkg_file.read_text(encoding="utf-8"))
                scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
            except (OSError, ValueError):
                scripts = {}
            if (repo / "pnpm-lock.yaml").is_file():
                pm, run_prefix = "pnpm", "pnpm"
            elif (repo / "yarn.lock").is_file():
                pm, run_prefix = "yarn", "yarn"
            elif (repo / "bun.lockb").is_file() or (repo / "bun.lock").is_file():
                pm, run_prefix = "bun", "bun"
            else:
                pm, run_prefix = "npm", "npm"
            commands["package_manager"] = pm
            if scripts.get("test"):
                commands["test"] = f"{run_prefix} test" if pm in ("npm", "pnpm", "bun") else "yarn test"
                commands["test_framework"] = "package.json"
            elif any(_NODE_TEST_RE.search(f) for f in files):
                commands["test"] = "node --test"
                commands["test_framework"] = "node-test"
            if scripts.get("lint"):
                commands["lint"] = f"{run_prefix} run lint"
            if scripts.get("typecheck"):
                commands["typecheck"] = f"{run_prefix} run typecheck"
            elif scripts.get("type-check"):
                commands["typecheck"] = f"{run_prefix} run type-check"
            if scripts.get("build"):
                commands["build"] = f"{run_prefix} run build"

        tsconfig = repo / "tsconfig.json"
        if tsconfig.is_file() and not commands["typecheck"]:
            tsc_bin = repo / "node_modules" / ".bin" / "tsc"
            if tsc_bin.exists():
                commands["typecheck"] = "./node_modules/.bin/tsc --noEmit"

        pyproject_text = ""
        for cfg in ("pyproject.toml", "setup.cfg"):
            p = repo / cfg
            if p.is_file():
                try:
                    pyproject_text += "\n" + p.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    pass
        ruff_configured = (
            "[tool.ruff" in pyproject_text
            or (repo / "ruff.toml").is_file()
            or (repo / ".ruff.toml").is_file()
        )
        flake8_configured = (repo / ".flake8").is_file() or "[flake8]" in pyproject_text
        if not commands["lint"]:
            if ruff_configured and importlib.util.find_spec("ruff") is not None:
                commands["lint"] = "python3 -m ruff check ."
            elif flake8_configured and importlib.util.find_spec("flake8") is not None:
                commands["lint"] = "python3 -m flake8 ."
        mypy_configured = (
            (repo / "mypy.ini").is_file() or (repo / ".mypy.ini").is_file()
            or "[tool.mypy]" in pyproject_text
        )
        if not commands["typecheck"] and mypy_configured and importlib.util.find_spec("mypy") is not None:
            commands["typecheck"] = "python3 -m mypy ."

        if (repo / "go.mod").is_file() and shutil.which("go"):
            commands["test"] = commands["test"] or "go test ./..."
            commands["build"] = commands["build"] or "go build ./..."
            commands["test_framework"] = commands["test_framework"] or "go test"
        if (repo / "Cargo.toml").is_file() and shutil.which("cargo"):
            commands["test"] = commands["test"] or "cargo test"
            commands["build"] = commands["build"] or "cargo build"
            commands["test_framework"] = commands["test_framework"] or "cargo test"
        if (repo / "pom.xml").is_file() and shutil.which("mvn"):
            commands["test"] = commands["test"] or "mvn -q test"
            commands["test_framework"] = commands["test_framework"] or "maven"
        if ((repo / "build.gradle").is_file() or (repo / "build.gradle.kts").is_file()):
            gradlew = repo / "gradlew"
            if gradlew.is_file():
                commands["test"] = commands["test"] or "./gradlew test"
                commands["build"] = commands["build"] or "./gradlew build"
                commands["test_framework"] = commands["test_framework"] or "gradle"
            elif shutil.which("gradle"):
                commands["test"] = commands["test"] or "gradle test"
                commands["test_framework"] = commands["test_framework"] or "gradle"
        return commands

    def inspect(self, repo_dir: str = ".", max_files: int = 200) -> Dict[str, Any]:
        try:
            repo = self._safe_dir(repo_dir)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        limit = max(20, min(int(max_files or 200), 1000))
        files = self._walk_files(repo, max_files=limit)
        languages: Dict[str, int] = {}
        for rel in files:
            lang = _SOURCE_EXTS.get(Path(rel).suffix.lower())
            if lang:
                languages[lang] = languages.get(lang, 0) + 1
        manifests = [name for name in _MANIFESTS if (repo / name).is_file()]
        tree: List[str] = []
        for dirpath, dirnames, filenames in os.walk(repo):
            dirnames[:] = sorted(
                d for d in dirnames
                if (d not in _SKIP_DIRS and not d.startswith(".")) or d == ".github"
            )
            rel_dir = Path(dirpath).relative_to(repo)
            depth = len(rel_dir.parts)
            if depth >= 2:
                dirnames[:] = []
            prefix = "" if rel_dir == Path(".") else rel_dir.as_posix() + "/"
            for d in dirnames:
                tree.append(f"{prefix}{d}/")
            for f in sorted(filenames):
                if f.endswith((".pyc", ".pyo")):
                    continue
                tree.append(f"{prefix}{f}")
            if len(tree) >= 120:
                tree = tree[:120]
                break
        commands = self._detect_commands(repo, files)
        git_info: Dict[str, Any] = {"is_git_repo": False}
        if self._is_git_repo(repo):
            git_info["is_git_repo"] = True
            branch = self._git(repo, ["rev-parse", "--abbrev-ref", "HEAD"])
            status = self._git(repo, ["status", "--porcelain", "-uall"])
            log = self._git(repo, ["log", "--oneline", "-5"])
            remote = self._git(repo, ["remote", "-v"])
            git_info.update({
                "branch": (branch.get("stdout") or "").strip(),
                "status": [line for line in (status.get("stdout") or "").splitlines() if line.strip()],
                "clean": not (status.get("stdout") or "").strip(),
                "recent_commits": [line for line in (log.get("stdout") or "").splitlines() if line.strip()],
                "remotes": [line for line in (remote.get("stdout") or "").splitlines() if line.strip()],
            })
        readme = ""
        for candidate in ("README.md", "README.rst", "README.txt", "readme.md"):
            rp = repo / candidate
            if rp.is_file():
                try:
                    readme = rp.read_text(encoding="utf-8", errors="replace")[:1500]
                except OSError:
                    readme = ""
                break
        return {
            "ok": True,
            "path": self._rel_to(self.workspace_dir, repo),
            "is_git_repo": git_info.get("is_git_repo", False),
            "git": git_info,
            "files": files,
            "file_count": len(files),
            "truncated": len(files) >= limit,
            "tree": tree,
            "languages": languages,
            "manifests": manifests,
            "commands": commands,
            "readme": readme,
        }

    # ------------------------------------------------------------------
    # Backups and revert
    # ------------------------------------------------------------------
    def _create_backup(self, repo: Path, rel_files: List[str]) -> str:
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        backup_id = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + "_" + uuid4().hex[:8]
        root = self.backup_dir / backup_id
        root.mkdir(parents=True, exist_ok=True)
        files_meta: Dict[str, Any] = {}
        for rel in rel_files:
            target = self._safe_file(repo, rel)
            if target.is_file():
                dest = root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, dest)
                files_meta[rel] = {"existed": True}
            else:
                files_meta[rel] = {"existed": False}
        meta = {
            "backup_id": backup_id,
            "repo_dir": self._rel_to(self.workspace_dir, repo),
            "files": files_meta,
            "created_at": _now_iso(),
        }
        (self.backup_dir / f"{backup_id}.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return backup_id

    def _load_backup(self, backup_id: str) -> Optional[Dict[str, Any]]:
        clean = re.sub(r"[^A-Za-z0-9_.-]", "", str(backup_id or ""))
        if not clean:
            return None
        path = self.backup_dir / f"{clean}.json"
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def _list_backups(self) -> List[Dict[str, Any]]:
        if not self.backup_dir.is_dir():
            return []
        out: List[Dict[str, Any]] = []
        for path in sorted(self.backup_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("backup_id"):
                    out.append(data)
            except (OSError, ValueError):
                continue
        return out

    def revert_change(self, repo_dir: str = ".", patch_id: str = "", file_path: str = "") -> Dict[str, Any]:
        try:
            repo = self._safe_dir(repo_dir)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        repo_rel = self._rel_to(self.workspace_dir, repo)
        target_rel = ""
        if file_path:
            try:
                target_rel = self._rel_to(repo, self._safe_file(repo, file_path))
            except Exception as exc:
                return {"ok": False, "error": str(exc)}

        meta: Optional[Dict[str, Any]] = None
        if patch_id:
            meta = self._load_backup(patch_id)
            if meta is None:
                return {"ok": False, "error": f"Patch backup not found: {patch_id}"}
            if meta.get("repo_dir") and meta.get("repo_dir") != repo_rel:
                return {
                    "ok": False, "error": "backup_repo_mismatch",
                    "message": f"Patch {patch_id} belongs to {meta.get('repo_dir')}, not {repo_rel}.",
                }
        else:
            for candidate in self._list_backups():
                if candidate.get("repo_dir") != repo_rel:
                    continue
                if target_rel and target_rel not in (candidate.get("files") or {}):
                    continue
                meta = candidate
                break

        if meta is None:
            # Fallback to git restore when no patch backup exists.
            if target_rel and self._is_git_repo(repo):
                res = self._git(repo, ["restore", "--source=HEAD", "--", target_rel])
                if res.get("returncode") != 0:
                    res = self._git(repo, ["checkout", "--", target_rel])
                if res.get("returncode") == 0:
                    return {
                        "ok": True,
                        "status": "reverted",
                        "mode": "git_restore",
                        "reverted_files": [self._rel_ws(repo, target_rel)],
                    }
                return {"ok": False, "error": "revert_failed", "detail": res}
            return {
                "ok": False,
                "error": "no_revert_target",
                "message": "No patch backup found for this repository/file and git restore is unavailable.",
            }

        backup_id = str(meta.get("backup_id"))
        backup_root = self.backup_dir / backup_id
        files_meta = dict(meta.get("files") or {})
        to_revert = [target_rel] if target_rel else list(files_meta.keys())
        reverted: List[str] = []
        reverted_repo: List[str] = []
        for rel in to_revert:
            info = files_meta.get(rel)
            if not info:
                continue
            target = self._safe_file(repo, rel)
            if info.get("existed"):
                src = backup_root / rel
                if not src.is_file():
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, target)
            else:
                if target.exists():
                    target.unlink()
            reverted.append(self._rel_ws(repo, rel))
            reverted_repo.append(rel)
            files_meta.pop(rel, None)
        if reverted_repo:
            current = self._touched.get(repo_rel)
            if current:
                self._touched[repo_rel] = [r for r in current if r not in reverted_repo]
        if files_meta:
            meta["files"] = files_meta
            (self.backup_dir / f"{backup_id}.json").write_text(
                json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        else:
            try:
                (self.backup_dir / f"{backup_id}.json").unlink(missing_ok=True)
                if backup_root.is_dir():
                    shutil.rmtree(backup_root)
            except OSError:
                pass
        if not reverted:
            return {"ok": False, "error": "nothing_reverted", "backup_id": backup_id}
        return {
            "ok": True,
            "status": "reverted",
            "mode": "patch_backup",
            "backup_id": backup_id,
            "reverted_files": reverted,
        }

    # ------------------------------------------------------------------
    # apply_patch
    # ------------------------------------------------------------------
    def _validate_unified_patch(self, repo: Path, patch: str) -> List[str]:
        if not patch.strip():
            raise ValueError("Patch content is empty.")
        files: List[str] = []
        for line in patch.splitlines():
            if line.startswith("diff --git "):
                m = re.match(r"^diff --git a/(.+?) b/(.+)$", line)
                if not m:
                    raise ValueError(f"Malformed diff header: {line[:120]}")
                for raw in (m.group(1), m.group(2)):
                    if raw.startswith("/") or ".." in Path(raw).parts:
                        raise PermissionError(f"Patch path is not allowed: {raw}")
                    self._safe_file(repo, raw)
                    if raw not in files:
                        files.append(raw)
            elif line.startswith("+++ ") or line.startswith("--- "):
                raw = line[4:].split("\t", 1)[0].strip()
                if raw == "/dev/null":
                    continue
                if raw.startswith(("a/", "b/")):
                    raw = raw[2:]
                if raw.startswith("/") or ".." in Path(raw).parts:
                    raise PermissionError(f"Patch path is not allowed: {raw}")
                self._safe_file(repo, raw)
                if raw not in files:
                    files.append(raw)
        if not files:
            raise ValueError("Patch does not reference any repository files.")
        return files

    def apply_patch(
        self,
        patch: str = "",
        repo_dir: str = ".",
        file_path: str = "",
        old_text: str = "",
        new_text: str = "",
        replace_all: bool = False,
        create: bool = False,
    ) -> Dict[str, Any]:
        try:
            repo = self._safe_dir(repo_dir)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        try:
            if patch and patch.strip():
                return self._apply_unified_patch(repo, patch)
            if not file_path:
                return {"ok": False, "error": "Provide either a unified diff in patch or file_path with old_text/new_text."}
            target = self._safe_file(repo, file_path)
            rel = self._rel_to(repo, target)
            if create and not old_text:
                existed = target.exists()
                if existed and not new_text:
                    return {"ok": False, "error": f"File already exists: {rel}"}
                before = target.read_text(encoding="utf-8", errors="replace") if existed else ""
                backup_id = self._create_backup(repo, [rel])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(new_text or "", encoding="utf-8")
                self._record_touched(repo, [rel])
                diff = "".join(difflib.unified_diff(
                    before.splitlines(keepends=True), (new_text or "").splitlines(keepends=True),
                    fromfile=f"a/{rel}", tofile=f"b/{rel}",
                ))
                return {
                    "ok": True, "status": "created" if not existed else "patched",
                    "mode": "search_replace", "files": [self._rel_ws(repo, rel)],
                    "repo_files": [rel], "backup_id": backup_id,
                    "replacements": 1, "diff": diff[:6000],
                }
            if not target.is_file():
                return {"ok": False, "error": f"File not found: {rel}"}
            if not old_text:
                return {"ok": False, "error": "old_text is required for search/replace patches."}
            before = target.read_text(encoding="utf-8", errors="replace")
            count = before.count(old_text)
            if count == 0:
                return {"ok": False, "error": "old_text_not_found", "message": f"old_text was not found in {rel}."}
            if count > 1 and not replace_all:
                return {
                    "ok": False, "error": "old_text_not_unique",
                    "message": f"old_text matched {count} locations in {rel}; add more context or set replace_all=true.",
                    "matches": count,
                }
            backup_id = self._create_backup(repo, [rel])
            updated = before.replace(old_text, new_text, -1 if replace_all else 1)
            target.write_text(updated, encoding="utf-8")
            self._record_touched(repo, [rel])
            diff = "".join(difflib.unified_diff(
                before.splitlines(keepends=True), updated.splitlines(keepends=True),
                fromfile=f"a/{rel}", tofile=f"b/{rel}",
            ))
            return {
                "ok": True, "status": "patched", "mode": "search_replace",
                "files": [self._rel_ws(repo, rel)], "repo_files": [rel],
                "backup_id": backup_id, "replacements": count if replace_all else 1,
                "diff": diff[:6000],
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _apply_unified_patch(self, repo: Path, patch: str) -> Dict[str, Any]:
        files = self._validate_unified_patch(repo, patch)
        if not shutil.which("git"):
            return {"ok": False, "error": "git is required to apply unified diffs."}
        existed = {rel: (repo / rel).is_file() for rel in files}
        backup_id = self._create_backup(repo, files)
        tmp_dir = self.backup_dir / backup_id
        tmp_dir.mkdir(parents=True, exist_ok=True)
        patch_file = tmp_dir / "_apply.patch"
        patch_file.write_text(patch if patch.endswith("\n") else patch + "\n", encoding="utf-8")
        check = self._run(
            ["git", "apply", "--check", "--whitespace=nowarn", str(patch_file)], repo, timeout=30
        )
        if check.get("returncode") != 0:
            # Clean up the unused backup and surface git's precise reason.
            shutil.rmtree(tmp_dir, ignore_errors=True)
            (self.backup_dir / f"{backup_id}.json").unlink(missing_ok=True)
            return {
                "ok": False, "error": "patch_apply_failed",
                "message": (check.get("stderr") or check.get("stdout") or "git apply --check failed").strip()[:1200],
                "files": [self._rel_ws(repo, rel) for rel in files],
            }
        applied = self._run(["git", "apply", "--whitespace=nowarn", str(patch_file)], repo, timeout=30)
        try:
            patch_file.unlink(missing_ok=True)
        except OSError:
            pass
        if applied.get("returncode") != 0:
            # Roll back any partial application using the backup.
            self.revert_change(repo_dir=self._rel_to(self.workspace_dir, repo), patch_id=backup_id)
            return {
                "ok": False, "error": "patch_apply_failed",
                "message": (applied.get("stderr") or applied.get("stdout") or "git apply failed").strip()[:1200],
            }
        self._record_touched(repo, files)
        return {
            "ok": True, "status": "applied", "mode": "unified_diff",
            "files": [self._rel_ws(repo, rel) for rel in files],
            "repo_files": files, "backup_id": backup_id,
            "created": [self._rel_ws(repo, rel) for rel in files if not existed.get(rel)],
            "diff": patch[:6000],
        }

    # ------------------------------------------------------------------
    # Tests / lint / typecheck
    # ------------------------------------------------------------------
    @staticmethod
    def _summarize_test_output(output: str, returncode: int) -> Dict[str, Any]:
        text = output or ""
        summary: Dict[str, Any] = {}
        ran = re.search(r"Ran (\d+) tests?", text)
        if ran:
            summary["tests_run"] = int(ran.group(1))
        for pat, key in (
            (r"(\d+) passed", "passed"),
            (r"(\d+) failed", "failed"),
            (r"(\d+) errors?", "errors"),
            (r"(\d+) skipped", "skipped"),
        ):
            m = re.search(pat, text)
            if m:
                summary[key] = int(m.group(1))
        if "FAILED (" in text or re.search(r"\bFAILED\b", text):
            summary["failed"] = summary.get("failed", 0) or 1
        summary["ok_marker"] = ("\nOK" in text or text.rstrip().endswith("OK") or "passed" in summary and not summary.get("failed") and not summary.get("errors"))
        return summary

    def run_tests(
        self,
        repo_dir: str = ".",
        command: str = "",
        timeout: int = 180,
        max_output_chars: int = 12000,
    ) -> Dict[str, Any]:
        try:
            repo = self._safe_dir(repo_dir)
        except Exception as exc:
            return {"ok": False, "passed": False, "error": str(exc)}
        cmd = (command or "").strip()
        if not cmd:
            info = self.inspect(self._rel_to(self.workspace_dir, repo), max_files=400)
            cmd = str((info.get("commands") or {}).get("test") or "").strip()
        if not cmd:
            return {
                "ok": False, "passed": False, "error": "no_test_command_detected",
                "message": "لم يُعثر على أمر اختبارات تلقائي؛ حدد command يدوياً.",
                "repo_dir": self._rel_to(self.workspace_dir, repo),
            }
        res = self._run_shell(cmd, repo, timeout=max(5, min(int(timeout or 180), 600)))
        combined = ((res.get("stdout") or "") + ("\n" + res.get("stderr") if res.get("stderr") else "")).strip()
        summary = self._summarize_test_output(combined, int(res.get("returncode", 1)))
        ran_zero = summary.get("tests_run") == 0
        passed = res.get("returncode") == 0 and not res.get("timed_out") and not ran_zero
        out: Dict[str, Any] = {
            "ok": passed,
            "passed": passed,
            "returncode": res.get("returncode", 1),
            "command": cmd,
            "repo_dir": self._rel_to(self.workspace_dir, repo),
            "duration_ms": res.get("duration_ms", 0),
            "timed_out": bool(res.get("timed_out")),
            "summary": summary,
            "stdout": (res.get("stdout") or "")[:max_output_chars],
            "stderr": (res.get("stderr") or "")[: max(1000, max_output_chars // 2)],
            "output": combined[:max_output_chars],
        }
        if ran_zero:
            out["message"] = "لم يتم تشغيل أي اختبار (Ran 0 tests)؛ لا يُعد هذا تحققاً ناجحاً."
        elif not passed:
            out["message"] = f"فشلت الاختبارات (exit code {res.get('returncode')})."
        return out

    def _builtin_syntax_check(self, repo: Path, files: List[str]) -> Dict[str, Any]:
        checked = 0
        errors: List[Dict[str, Any]] = []
        for rel in files:
            target = repo / rel
            if not target.is_file():
                ws_target = (self.workspace_dir / rel).resolve()
                if ws_target.is_relative_to(repo) and ws_target.is_file():
                    target = ws_target
                    rel = self._rel_to(repo, target)
                else:
                    continue
            ext = target.suffix.lower()
            if ext not in (".py", ".js", ".mjs", ".cjs", ".html", ".htm", ".css", ".json"):
                continue
            checked += 1
            ws_rel = self._rel_ws(repo, rel)
            gate = verify_path(ws_rel, self.workspace_dir)
            for err in gate.get("errors") or []:
                errors.append({
                    "file": rel,
                    "code": err.get("code", "syntax_error"),
                    "message": str(err.get("message", ""))[:300],
                })
            if checked >= 150:
                break
        return {"ok": not errors, "files_checked": checked, "errors": errors[:60]}

    def lint(self, repo_dir: str = ".", command: str = "", files: str = "") -> Dict[str, Any]:
        try:
            repo = self._safe_dir(repo_dir)
        except Exception as exc:
            return {"ok": False, "passed": False, "error": str(exc)}
        cmd = (command or "").strip()
        if not cmd:
            info = self.inspect(self._rel_to(self.workspace_dir, repo), max_files=400)
            cmd = str((info.get("commands") or {}).get("lint") or "").strip()
        if cmd:
            res = self._run_shell(cmd, repo, timeout=180)
            combined = ((res.get("stdout") or "") + ("\n" + res.get("stderr") if res.get("stderr") else "")).strip()
            passed = res.get("returncode") == 0
            return {
                "ok": passed, "passed": passed, "mode": "command", "command": cmd,
                "returncode": res.get("returncode", 1),
                "output": combined[:12000], "errors": [] if passed else [{"code": "lint_failed", "message": combined[-1200:] or "lint failed"}],
            }
        targets: List[str]
        if (files or "").strip():
            try:
                parsed = json.loads(files)
                targets = [str(x) for x in parsed] if isinstance(parsed, list) else []
            except ValueError:
                targets = [x.strip() for x in re.split(r"[\n,]", files) if x.strip()]
        else:
            targets = self._walk_files(repo, max_files=400)
        checked = self._builtin_syntax_check(repo, targets)
        return {
            "ok": checked["ok"], "passed": checked["ok"], "mode": "builtin_syntax",
            "command": "", "files_checked": checked["files_checked"],
            "errors": checked["errors"], "output": "",
        }

    def typecheck(self, repo_dir: str = ".", command: str = "") -> Dict[str, Any]:
        try:
            repo = self._safe_dir(repo_dir)
        except Exception as exc:
            return {"ok": False, "passed": False, "error": str(exc)}
        cmd = (command or "").strip()
        if not cmd:
            info = self.inspect(self._rel_to(self.workspace_dir, repo), max_files=400)
            cmd = str((info.get("commands") or {}).get("typecheck") or "").strip()
        if not cmd:
            return {
                "ok": True, "passed": True, "skipped": True,
                "reason": "no_typecheck_configured",
                "message": "لا يوجد مدقق أنواع مهيأ في هذا المستودع.",
            }
        res = self._run_shell(cmd, repo, timeout=240)
        combined = ((res.get("stdout") or "") + ("\n" + res.get("stderr") if res.get("stderr") else "")).strip()
        passed = res.get("returncode") == 0
        return {
            "ok": passed, "passed": passed, "mode": "command", "command": cmd,
            "returncode": res.get("returncode", 1),
            "output": combined[:12000],
            "errors": [] if passed else [{"code": "typecheck_failed", "message": combined[-1200:] or "typecheck failed"}],
        }

    # ------------------------------------------------------------------
    # git diff
    # ------------------------------------------------------------------
    def git_diff(
        self,
        repo_dir: str = ".",
        staged: bool = False,
        base: str = "",
        paths: str = "",
        max_chars: int = 20000,
    ) -> Dict[str, Any]:
        try:
            repo = self._safe_dir(repo_dir)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        if not self._is_git_repo(repo):
            return {"ok": False, "error": "not_a_git_repository", "message": f"{repo_dir} ليس مستودع Git."}
        diff_args = ["diff"]
        stat_args = ["diff", "--stat"]
        if staged:
            diff_args.append("--cached")
            stat_args.append("--cached")
        rev = ""
        if base.strip():
            rev = base.strip()
            if ".." not in rev:
                rev = f"{rev}...HEAD"
            diff_args.append(rev)
            stat_args.append(rev)
        path_list: List[str] = []
        if paths.strip():
            try:
                parsed = json.loads(paths)
                path_list = [str(x) for x in parsed] if isinstance(parsed, list) else []
            except ValueError:
                path_list = [x.strip() for x in re.split(r"[\n,]", paths) if x.strip()]
        if path_list:
            for rel in path_list:
                self._safe_file(repo, rel)
            diff_args += ["--"] + path_list
            stat_args += ["--"] + path_list
        diff_res = self._git(repo, diff_args)
        stat_res = self._git(repo, stat_args)
        status_res = self._git(repo, ["status", "--porcelain", "-uall"])
        branch_res = self._git(repo, ["rev-parse", "--abbrev-ref", "HEAD"])
        names_res = self._git(repo, ["diff", "--name-only"] + ([rev] if rev else []) + (["--cached"] if staged else []) + (["--"] + path_list if path_list else []))
        diff_text = diff_res.get("stdout") or ""
        limit = max(1000, int(max_chars or 20000))
        status_lines = [line for line in (status_res.get("stdout") or "").splitlines() if line.strip()]
        untracked = [line[3:].strip() for line in status_lines if line.startswith("??")]
        return {
            "ok": diff_res.get("returncode") == 0,
            "is_git_repo": True,
            "repo_dir": self._rel_to(self.workspace_dir, repo),
            "branch": (branch_res.get("stdout") or "").strip(),
            "status": status_lines,
            "untracked": untracked,
            "changed_files": [line for line in (names_res.get("stdout") or "").splitlines() if line.strip()],
            "stat": (stat_res.get("stdout") or "").strip(),
            "diff": diff_text[:limit],
            "truncated": len(diff_text) > limit,
        }

    # ------------------------------------------------------------------
    # Mandatory verification before push / PR
    # ------------------------------------------------------------------
    def verify_before_push(self, repo_dir: str = ".", base: str = "") -> Dict[str, Any]:
        try:
            repo = self._safe_dir(repo_dir)
        except Exception as exc:
            return {"ok": False, "passed": False, "error": "invalid_repo", "message": str(exc)}
        if not self._is_git_repo(repo):
            return {
                "ok": False, "passed": False, "error": "not_a_git_repository",
                "message": f"{repo_dir} ليس مستودع Git؛ لا يمكن الرفع دون مستودع صالح.",
            }
        repo_rel = self._rel_to(self.workspace_dir, repo)
        status_res = self._git(repo, ["status", "--porcelain", "-uall"])
        if status_res.get("returncode") != 0:
            return {"ok": False, "passed": False, "error": "git_status_failed", "detail": status_res}
        changed: List[str] = []
        for line in (status_res.get("stdout") or "").splitlines():
            if len(line) < 4:
                continue
            code = line[:2]
            raw = line[3:].strip()
            if " -> " in raw:
                raw = raw.split(" -> ", 1)[1].strip()
            raw = raw.strip('"')
            if code.strip() == "D":
                continue
            changed.append(raw)
        if (base or "").strip():
            diff_names = self._git(repo, ["diff", "--name-only", f"{base.strip()}...HEAD"])
            if diff_names.get("returncode") != 0:
                return {
                    "ok": False, "passed": False, "error": "invalid_base",
                    "message": (diff_names.get("stderr") or "git diff against base failed")[:400],
                }
            for rel in (diff_names.get("stdout") or "").splitlines():
                rel = rel.strip()
                if rel and rel not in changed and (repo / rel).is_file():
                    changed.append(rel)
        changed = [rel for rel in dict.fromkeys(changed) if (repo / rel).is_file() or (repo / rel).exists()]
        if not changed:
            return {
                "ok": False, "passed": False, "error": "nothing_to_commit",
                "message": "لا توجد تغييرات قابلة للتحقق أو الالتزام في المستودع.",
                "repo_dir": repo_rel,
            }

        # 1) Delivery-gate syntax/structural checks on every changed file.
        syntax_errors: List[Dict[str, Any]] = []
        checked_files: List[str] = []
        for rel in changed:
            target = (repo / rel).resolve()
            if not target.is_file():
                continue
            ws_rel = self._rel_ws(repo, rel)
            checked_files.append(ws_rel)
            gate = verify_path(ws_rel, self.workspace_dir)
            for err in gate.get("errors") or []:
                syntax_errors.append({
                    "file": rel,
                    "code": err.get("code", "syntax_error"),
                    "message": str(err.get("message", ""))[:300],
                })
        syntax_ok = not syntax_errors

        # 2) Run the repository's detected test suite.
        info = self.inspect(repo_rel, max_files=400)
        test_cmd = str((info.get("commands") or {}).get("test") or "").strip()
        tests: Dict[str, Any]
        if test_cmd:
            test_res = self.run_tests(repo_rel, command=test_cmd, timeout=180)
            tests = {
                "ran": True,
                "command": test_cmd,
                "passed": bool(test_res.get("passed")),
                "returncode": test_res.get("returncode"),
                "summary": test_res.get("summary", {}),
                "output_tail": (test_res.get("output") or "")[-2500:],
                "timed_out": bool(test_res.get("timed_out")),
            }
            if test_res.get("message"):
                tests["message"] = test_res["message"]
        else:
            tests = {
                "ran": False,
                "passed": None,
                "command": "",
                "reason": "no_tests_detected",
                "message": "لم يُعثر على اختبارات تلقائية؛ تم الاكتفاء بفحص بنية الملفات المعدلة.",
            }
        tests_ok = True if not tests["ran"] else bool(tests["passed"])
        ok = syntax_ok and tests_ok
        errors: List[str] = []
        if not syntax_ok:
            errors.append(
                "أخطاء بنيوية: " + "; ".join(f"{e['file']}: {e['message'][:120]}" for e in syntax_errors[:4])
            )
        if not tests_ok:
            errors.append(f"فشلت الاختبارات ({tests.get('command', '')}): {(tests.get('output_tail') or '')[-500:]}")
        return {
            "ok": ok,
            "passed": ok,
            "repo_dir": repo_rel,
            "changed_files": checked_files,
            "syntax": {"ok": syntax_ok, "errors": syntax_errors[:30]},
            "tests": tests,
            "errors": errors,
            "checked_at": _now_iso(),
        }


__all__ = ["RepoEngine", "_COMMIT_JUNK_EXCLUDES"]
