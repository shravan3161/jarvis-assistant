"""Printing a page of Jarvis's own into a PDF, with the Edge that every Windows 11 has. No window opens."""

from __future__ import annotations

import os
import subprocess
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING

from jarvis.errors import ToolFailed
from jarvis.pc.child import MOST_MEMORY, Job, child_environment, work_folder
from jarvis.pc.unseen import start_unseen

if TYPE_CHECKING:
    from jarvis.cancel import CancelToken
    from jarvis.paths import Paths

SECONDS, END_SECONDS = 60, 5
IN_PROGRAMS = Path("Microsoft", "Edge", "Application", "msedge.exe")
OPTIONS = (
    "--headless",
    "--disable-gpu",
    "--disable-extensions",
    "--disable-background-networking",
    "--disable-component-update",
    "--disable-sync",
    "--no-first-run",
    "--no-default-browser-check",
    "--no-pdf-header-footer",
)
FAILED = "The PDF couldn't be made. A Word file with the same text would work."


def print_page(page: str, paths: Paths, token: CancelToken) -> bytes:
    """page: a whole web page that needs nothing from elsewhere. Edge gets a profile of its own, not the owner's."""
    edge = _edge()
    with work_folder(paths) as folder:
        source, target = folder / "page.html", folder / "page.pdf"
        source.write_text(page, encoding="utf-8")
        args = [str(edge), *OPTIONS, f"--user-data-dir={folder / 'edge'}", f"--print-to-pdf={target}", source.as_uri()]
        _run(args, folder, child_environment(paths, dry_run=False), token)
        try:
            data = target.read_bytes()
        except OSError as error:
            raise ToolFailed(FAILED) from error
    if not data.startswith(b"%PDF"):
        raise ToolFailed(FAILED)
    return data


def _run(args: list[str], folder: Path, environment: dict[str, str], token: CancelToken) -> None:
    """Until it is done, its time is over or the owner says stop. Then nothing of it is left."""
    token.check()
    job = Job(MOST_MEMORY)
    try:
        process = start_unseen(args, job, folder, environment)
        unregister = token.on_cancel(job.terminate)
        try:
            with suppress(subprocess.TimeoutExpired):
                process.wait(SECONDS)
        finally:
            unregister()
            job.terminate()
            with suppress(subprocess.TimeoutExpired):
                process.wait(END_SECONDS)
    except OSError as error:
        raise ToolFailed(FAILED) from error
    finally:
        job.close()
    token.check()


def _edge() -> Path:
    for variable in ("ProgramFiles(x86)", "ProgramFiles"):
        edge = Path(os.environ.get(variable, ""), IN_PROGRAMS)
        if edge.is_absolute() and edge.exists():
            return edge
    raise ToolFailed(f"{FAILED} Microsoft Edge isn't on this PC, and Jarvis prints with it.")
