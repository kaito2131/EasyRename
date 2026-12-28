from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4
from filenames import invalid_windows_name


class RenameFailure(OSError):
    def __init__(self, cause: Exception, locations: dict[str, Path], recovery_errors: list[str]):
        super().__init__(str(cause))
        self.locations = locations
        self.recovery_errors = recovery_errors


def move_no_replace(source: Path, target: Path) -> None:
    if os.path.lexists(target):
        raise FileExistsError(str(target))
    # Windows rename rejects an existing destination even if it appears after the check.
    if os.name == "nt":
        source.rename(target)
    else:
        os.link(source, target, follow_symlinks=False)
        try:
            source.unlink()
        except OSError:
            target.unlink()
            raise


def execute_renames(plans: list[tuple[str, Path, Path]]) -> None:
    # Reject malformed plans before any source is moved to a temporary name.
    rows, sources, targets = set(), set(), set()
    for row, source, target in plans:
        if row in rows or source in sources or target in targets:
            raise RenameFailure(ValueError("重複する変更計画です。"), {}, [])
        if source.parent != target.parent or invalid_windows_name(target.name):
            raise RenameFailure(ValueError("変更先の名前またはフォルダが不正です。"), {}, [])
        rows.add(row)
        sources.add(source)
        targets.add(target)
    locations = {row: source for row, source, _ in plans}
    temporary = {
        row: source.with_name(f".easyrename_tmp_{uuid4().hex}{source.suffix}")
        for row, source, _ in plans
    }
    staged: set[str] = set()
    finalized: set[str] = set()
    try:
        for row, source, _ in plans:
            move_no_replace(source, temporary[row])
            locations[row] = temporary[row]
            staged.add(row)
        for row, _, target in plans:
            move_no_replace(temporary[row], target)
            locations[row] = target
            finalized.add(row)
    except OSError as cause:
        errors = []
        # Vacate all final names before restoring originals, including cycles.
        for row, _, _ in reversed(plans):
            if row not in finalized:
                continue
            try:
                move_no_replace(locations[row], temporary[row])
                locations[row] = temporary[row]
                finalized.remove(row)
            except OSError as exc:
                errors.append(f"{locations[row]} -> {temporary[row]}: {exc}")
        for row, source, _ in plans:
            if row not in staged or row in finalized:
                continue
            try:
                move_no_replace(locations[row], source)
                locations[row] = source
            except OSError as exc:
                errors.append(f"{locations[row]} -> {source}: {exc}")
        raise RenameFailure(cause, locations, errors) from cause
