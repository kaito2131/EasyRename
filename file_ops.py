from __future__ import annotations

import errno
import shutil
from pathlib import Path

from rename_ops import move_no_replace


def transfer_file(source: Path, target: Path, *, move: bool) -> None:
    if move:
        try:
            move_no_replace(source, target)
            return
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise
    # Exclusive creation protects files created after destination name selection.
    created = False
    try:
        with source.open("rb") as incoming:
            with target.open("xb") as outgoing:
                created = True
                shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
        shutil.copystat(source, target)
    except BaseException:
        if created:
            target.unlink()
        raise
    if move:
        source.unlink()
