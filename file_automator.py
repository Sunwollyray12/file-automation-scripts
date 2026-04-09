#!/usr/bin/env python3
"""
file_automator.py — Configurable File Automation System
========================================================
Watches folders and applies user-defined rules: move, rename,
delete, or compress files automatically based on patterns.

Usage:
    # Run with config file:
    python file_automator.py --config rules.yaml

    # Run once (no watching):
    python file_automator.py --config rules.yaml --once

    # Dry run (preview actions, no changes):
    python file_automator.py --config rules.yaml --dry-run

Requirements: Python 3.8+  |  Only standard libraries + PyYAML
"""

import os
import sys
import re
import json
import time
import shutil
import zipfile
import logging
import argparse
import hashlib
from pathlib import Path
from datetime import datetime, timedelta
from typing import Any

# Optional YAML support — falls back to JSON if not installed
try:
    import yaml
    HAS_YAML = True
except ImportError:
    HAS_YAML = False


# ──────────────────────────────────────────────
#  Logging Setup
# ──────────────────────────────────────────────

def setup_logging(log_file: str = "file_automator.log", level: str = "INFO") -> logging.Logger:
    logger = logging.getLogger("file_automator")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    # File handler
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)
    # Console handler
    ch = logging.StreamHandler()
    ch.setFormatter(fmt)
    logger.addHandler(ch)
    return logger


# ──────────────────────────────────────────────
#  Config Loader
# ──────────────────────────────────────────────

def load_config(path: str) -> dict:
    """Load rules from JSON or YAML config file."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Config file not found: {path}")

    text = p.read_text(encoding="utf-8")

    if p.suffix in (".yaml", ".yml"):
        if not HAS_YAML:
            raise ImportError("PyYAML not installed. Use: pip install pyyaml")
        return yaml.safe_load(text)
    elif p.suffix == ".json":
        return json.loads(text)
    else:
        # Try JSON first, then YAML
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            if HAS_YAML:
                return yaml.safe_load(text)
            raise ValueError(f"Cannot parse config: {path}")


# ──────────────────────────────────────────────
#  Rule Matching
# ──────────────────────────────────────────────

def matches_rule(file_path: Path, rule: dict) -> bool:
    """Check if a file matches a rule's conditions."""
    name = file_path.name
    suffix = file_path.suffix.lower()

    # Match by extension list
    extensions = rule.get("extensions", [])
    if extensions and suffix not in [e.lower() if e.startswith(".") else f".{e.lower()}" for e in extensions]:
        return False

    # Match by glob/regex pattern
    pattern = rule.get("pattern")
    if pattern:
        if not re.search(pattern, name, re.IGNORECASE):
            return False

    # Match by file age (days)
    older_than_days = rule.get("older_than_days")
    if older_than_days is not None:
        mtime = datetime.fromtimestamp(file_path.stat().st_mtime)
        if datetime.now() - mtime < timedelta(days=older_than_days):
            return False

    # Match by file size (bytes)
    larger_than = rule.get("larger_than_mb")
    if larger_than is not None:
        size_mb = file_path.stat().st_size / (1024 * 1024)
        if size_mb < larger_than:
            return False

    smaller_than = rule.get("smaller_than_mb")
    if smaller_than is not None:
        size_mb = file_path.stat().st_size / (1024 * 1024)
        if size_mb > smaller_than:
            return False

    return True


# ──────────────────────────────────────────────
#  Actions
# ──────────────────────────────────────────────

def safe_dest(dest: Path) -> Path:
    """Avoid overwriting — append _1, _2, etc. if file exists."""
    if not dest.exists():
        return dest
    stem, suffix = dest.stem, dest.suffix
    counter = 1
    while (dest.parent / f"{stem}_{counter}{suffix}").exists():
        counter += 1
    return dest.parent / f"{stem}_{counter}{suffix}"


def action_move(file_path: Path, rule: dict, logger: logging.Logger, dry: bool) -> str:
    dest_dir = Path(rule["destination"]).expanduser()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = safe_dest(dest_dir / file_path.name)
    if not dry:
        shutil.move(str(file_path), str(dest))
    return f"MOVE {file_path.name} -> {dest}"


def action_rename(file_path: Path, rule: dict, logger: logging.Logger, dry: bool) -> str:
    template = rule.get("rename_template", "{stem}_{date}{suffix}")
    now = datetime.now()
    new_name = template.format(
        stem=file_path.stem,
        suffix=file_path.suffix,
        date=now.strftime("%Y%m%d"),
        time=now.strftime("%H%M%S"),
        ext=file_path.suffix.lstrip("."),
    )
    dest = safe_dest(file_path.parent / new_name)
    if not dry:
        file_path.rename(dest)
    return f"RENAME {file_path.name} -> {dest.name}"


def action_compress(file_path: Path, rule: dict, logger: logging.Logger, dry: bool) -> str:
    dest_dir = Path(rule.get("destination", str(file_path.parent))).expanduser()
    dest_dir.mkdir(parents=True, exist_ok=True)
    zip_name = f"{file_path.stem}.zip"
    zip_path = safe_dest(dest_dir / zip_name)
    if not dry:
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.write(file_path, file_path.name)
        if rule.get("delete_original", False):
            file_path.unlink()
    extra = " (original deleted)" if rule.get("delete_original", False) else ""
    return f"COMPRESS {file_path.name} -> {zip_path.name}{extra}"


def action_delete(file_path: Path, rule: dict, logger: logging.Logger, dry: bool) -> str:
    if not dry:
        file_path.unlink()
    return f"DELETE {file_path.name}"


ACTIONS = {
    "move": action_move,
    "rename": action_rename,
    "compress": action_compress,
    "delete": action_delete,
}


# ──────────────────────────────────────────────
#  Core Engine
# ──────────────────────────────────────────────

def process_folder(watch_dir: Path, rules: list, logger: logging.Logger, dry: bool = False) -> int:
    """Scan a folder and apply matching rules. Returns count of actions taken."""
    if not watch_dir.exists():
        logger.warning(f"Watch folder does not exist: {watch_dir}")
        return 0

    count = 0
    for file_path in sorted(watch_dir.iterdir()):
        if not file_path.is_file():
            continue
        # Skip our own log file
        if file_path.name == "file_automator.log":
            continue

        for rule in rules:
            if matches_rule(file_path, rule):
                action_name = rule.get("action", "move")
                action_fn = ACTIONS.get(action_name)
                if not action_fn:
                    logger.error(f"Unknown action '{action_name}' in rule '{rule.get('name', '?')}'" )
                    continue
                try:
                    prefix = "[DRY RUN] " if dry else ""
                    result = action_fn(file_path, rule, logger, dry)
                    logger.info(f"{prefix}{result}")
                    count += 1
                except Exception as e:
                    logger.error(f"Failed on {file_path.name}: {e}")
                break  # First matching rule wins

    return count


def run_watcher(config: dict, logger: logging.Logger, dry: bool = False, interval: int = 2):
    """Poll-based folder watcher. Checks every `interval` seconds."""
    watch_dirs = config.get("watch_folders", [])
    rules = config.get("rules", [])

    if not watch_dirs:
        logger.error("No watch_folders defined in config")
        return

    logger.info(f"Watching {len(watch_dirs)} folder(s) with {len(rules)} rule(s) — polling every {interval}s")
    if dry:
        logger.info("DRY RUN MODE — no files will be changed")

    # Track seen files to only process new arrivals
    seen: dict[str, set] = {}
    for d in watch_dirs:
        p = Path(d).expanduser()
        if p.exists():
            seen[d] = {f.name for f in p.iterdir() if f.is_file()}
        else:
            seen[d] = set()

    try:
        while True:
            for d in watch_dirs:
                p = Path(d).expanduser()
                if not p.exists():
                    continue
                current = {f.name for f in p.iterdir() if f.is_file()}
                new_files = current - seen.get(d, set())
                if new_files:
                    logger.info(f"Detected {len(new_files)} new file(s) in {d}")
                    process_folder(p, rules, logger, dry)
                seen[d] = current
            time.sleep(interval)
    except KeyboardInterrupt:
        logger.info("Watcher stopped by user (Ctrl+C)")


def run_once(config: dict, logger: logging.Logger, dry: bool = False):
    """Single pass — process all matching files and exit."""
    watch_dirs = config.get("watch_folders", [])
    rules = config.get("rules", [])
    total = 0
    for d in watch_dirs:
        p = Path(d).expanduser()
        count = process_folder(p, rules, logger, dry)
        total += count
    logger.info(f"Done — {total} action(s) taken")


# ──────────────────────────────────────────────
#  CLI
# ──────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="File Automator — configurable folder watcher and file organiser"
    )
    parser.add_argument("--config", "-c", required=True, help="Path to rules config (JSON or YAML)")
    parser.add_argument("--once", action="store_true", help="Run once and exit (no watching)")
    parser.add_argument("--dry-run", action="store_true", help="Preview actions without making changes")
    parser.add_argument("--interval", type=int, default=2, help="Watch polling interval in seconds (default: 2)")
    parser.add_argument("--log-file", default="file_automator.log", help="Log file path")
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    args = parser.parse_args()

    logger = setup_logging(args.log_file, args.log_level)
    config = load_config(args.config)

    if args.once:
        run_once(config, logger, dry=args.dry_run)
    else:
        run_watcher(config, logger, dry=args.dry_run, interval=args.interval)


if __name__ == "__main__":
    main()
