#!/usr/bin/env python3
"""temp-folder-cleaner: delete old files from a folder according to rules.

By default it only runs a simulation (dry run). Files are deleted only
when --apply is passed.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

__version__ = "1.0.0"

SECONDS_PER_DAY = 86400


@dataclass
class Rule:
    """A single cleaning rule. A file matches when every condition holds."""

    pattern: str = "*"
    older_than_days: float = 0.0
    min_size_bytes: int = 0

    def matches(self, rel_path: str, size: int, mtime: float, now: float) -> bool:
        name = rel_path.rsplit("/", 1)[-1]
        if not (fnmatch.fnmatch(name, self.pattern) or fnmatch.fnmatch(rel_path, self.pattern)):
            return False
        if size < self.min_size_bytes:
            return False
        age_days = (now - mtime) / SECONDS_PER_DAY
        return age_days >= self.older_than_days

    @classmethod
    def from_dict(cls, data: dict) -> "Rule":
        if not isinstance(data, dict):
            raise ValueError("cada regla debe ser un objeto JSON")
        unknown = set(data) - {"pattern", "older_than_days", "min_size_kb"}
        if unknown:
            raise ValueError("claves desconocidas en regla: " + ", ".join(sorted(unknown)))
        pattern = data.get("pattern", "*")
        days = data.get("older_than_days", 0)
        size_kb = data.get("min_size_kb", 0)
        if not isinstance(pattern, str) or not pattern:
            raise ValueError("'pattern' debe ser un texto no vacio")
        if not isinstance(days, (int, float)) or days < 0:
            raise ValueError("'older_than_days' debe ser un numero >= 0")
        if not isinstance(size_kb, (int, float)) or size_kb < 0:
            raise ValueError("'min_size_kb' debe ser un numero >= 0")
        return cls(pattern=pattern, older_than_days=float(days), min_size_bytes=int(size_kb * 1024))


@dataclass
class Config:
    rules: List[Rule]
    exclude: List[str] = field(default_factory=list)
    remove_empty_dirs: bool = False


@dataclass
class Candidate:
    path: Path
    size: int
    age_days: float


@dataclass
class Report:
    deleted: List[Candidate] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    removed_dirs: List[Path] = field(default_factory=list)

    @property
    def total_bytes(self) -> int:
        return sum(c.size for c in self.deleted)


def load_config(path: Path) -> Config:
    """Load a JSON rules file."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except OSError as exc:
        raise ValueError(f"no se pudo leer {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON invalido en {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("el archivo de reglas debe ser un objeto JSON")
    raw_rules = data.get("rules")
    if not isinstance(raw_rules, list) or not raw_rules:
        raise ValueError("'rules' debe ser una lista no vacia")
    exclude = data.get("exclude", [])
    if not isinstance(exclude, list) or not all(isinstance(e, str) for e in exclude):
        raise ValueError("'exclude' debe ser una lista de patrones")
    return Config(
        rules=[Rule.from_dict(r) for r in raw_rules],
        exclude=exclude,
        remove_empty_dirs=bool(data.get("remove_empty_dirs", False)),
    )


def _is_excluded(rel_path: str, patterns: Sequence[str]) -> bool:
    name = rel_path.rsplit("/", 1)[-1]
    for pat in patterns:
        if fnmatch.fnmatch(rel_path, pat) or fnmatch.fnmatch(name, pat):
            return True
        # Excluding a directory pattern ("cache/" or "cache") excludes its content.
        stripped = pat.rstrip("/")
        if rel_path.startswith(stripped + "/"):
            return True
    return False


def find_candidates(root: Path, config: Config, now: Optional[float] = None) -> List[Candidate]:
    """Return files under root that match any rule and are not excluded."""
    now = time.time() if now is None else now
    found: List[Candidate] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(dirpath)
        rel_dir = base.relative_to(root).as_posix()
        rel_dir = "" if rel_dir == "." else rel_dir
        # Prune excluded directories so we never descend into them.
        dirnames[:] = sorted(
            d for d in dirnames
            if not _is_excluded(f"{rel_dir}/{d}".lstrip("/"), config.exclude)
        )
        for fname in sorted(filenames):
            full = base / fname
            rel = f"{rel_dir}/{fname}".lstrip("/")
            if full.is_symlink() or _is_excluded(rel, config.exclude):
                continue
            try:
                st = full.stat()
            except OSError:
                continue
            if any(rule.matches(rel, st.st_size, st.st_mtime, now) for rule in config.rules):
                found.append(Candidate(full, st.st_size, (now - st.st_mtime) / SECONDS_PER_DAY))
    return found


def _remove_empty_dirs(root: Path, config: Config, report: Report, apply: bool) -> None:
    deleted_here = {c.path for c in report.deleted}
    for dirpath, _dirnames, _filenames in os.walk(root, topdown=False):
        path = Path(dirpath)
        if path == root or path.is_symlink():
            continue
        rel = path.relative_to(root).as_posix()
        if _is_excluded(rel, config.exclude):
            continue
        try:
            remaining = [p for p in path.iterdir() if p not in report.removed_dirs]
        except OSError:
            continue
        if all(p in deleted_here for p in remaining):
            if apply:
                try:
                    path.rmdir()
                except OSError as exc:
                    report.errors.append(f"{path}: {exc}")
                    continue
            report.removed_dirs.append(path)


def clean(root: Path, config: Config, apply: bool = False, now: Optional[float] = None) -> Report:
    """Delete (or simulate deleting) matching files under root."""
    root = Path(root)
    if not root.is_dir():
        raise ValueError(f"no es una carpeta: {root}")
    report = Report()
    for cand in find_candidates(root, config, now):
        if apply:
            try:
                cand.path.unlink()
            except OSError as exc:
                report.errors.append(f"{cand.path}: {exc}")
                continue
        report.deleted.append(cand)
    if config.remove_empty_dirs:
        _remove_empty_dirs(root, config, report, apply)
    return report


def human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} GB"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="temp_cleaner",
        description="Borra archivos viejos de una carpeta segun reglas. "
                    "Por defecto solo simula; usa --apply para borrar de verdad.",
    )
    parser.add_argument("folder", type=Path, help="carpeta a limpiar")
    parser.add_argument("-c", "--config", type=Path, help="archivo JSON con reglas")
    parser.add_argument("-p", "--pattern", action="append",
                        help="patron glob (repetible, ej. '*.tmp'); por defecto '*'")
    parser.add_argument("-d", "--older-than", type=float, default=7.0, metavar="DIAS",
                        help="antiguedad minima en dias (por defecto 7)")
    parser.add_argument("-s", "--min-size", type=float, default=0.0, metavar="KB",
                        help="tamano minimo en KB (por defecto 0)")
    parser.add_argument("-x", "--exclude", action="append", default=[],
                        help="patron a excluir (repetible)")
    parser.add_argument("--remove-empty-dirs", action="store_true",
                        help="borra subcarpetas que queden vacias")
    parser.add_argument("--apply", action="store_true",
                        help="borra de verdad (sin esto es un simulacro)")
    parser.add_argument("-q", "--quiet", action="store_true", help="solo muestra el resumen")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def config_from_args(args: argparse.Namespace) -> Config:
    if args.config:
        config = load_config(args.config)
        config.exclude.extend(args.exclude)
        config.remove_empty_dirs = config.remove_empty_dirs or args.remove_empty_dirs
        return config
    if args.older_than < 0 or args.min_size < 0:
        raise ValueError("--older-than y --min-size deben ser >= 0")
    patterns = args.pattern or ["*"]
    rules = [Rule(p, args.older_than, int(args.min_size * 1024)) for p in patterns]
    return Config(rules=rules, exclude=list(args.exclude), remove_empty_dirs=args.remove_empty_dirs)


def main(argv: Optional[Iterable[str]] = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    try:
        config = config_from_args(args)
        report = clean(args.folder, config, apply=args.apply)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    verb = "Borrado" if args.apply else "Se borraria"
    if not args.quiet:
        for cand in report.deleted:
            print(f"{verb}: {cand.path} ({human_size(cand.size)}, {cand.age_days:.1f} dias)")
        for d in report.removed_dirs:
            print(f"{verb} carpeta vacia: {d}")
    for err in report.errors:
        print(f"error: {err}", file=sys.stderr)

    mode = "" if args.apply else " [SIMULACRO: usa --apply para borrar]"
    print(f"{len(report.deleted)} archivo(s), {human_size(report.total_bytes)}, "
          f"{len(report.removed_dirs)} carpeta(s) vacia(s){mode}")
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
