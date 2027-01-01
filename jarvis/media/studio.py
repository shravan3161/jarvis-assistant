"""Making videos on a thread of their own: a short one is waited for, a long one goes on beside the conversation."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from jarvis import log
from jarvis.cancel import Cancelled, CancelToken, run_blocking
from jarvis.ending import Ending
from jarvis.errors import ToolFailed
from jarvis.lines import VIDEO_FAILED, VIDEO_READY, VIDEO_STOPPED

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

# What comes next often needs the new video, such as sending it. So the conversation waits for it that long.
PATIENCE = 60.0


@dataclass(eq=False)
class _Job:
    """made: gets the new file. tells_stop: nobody else says that it was stopped."""

    made: Sequence[Path] = ()
    began: float = field(default_factory=time.monotonic)
    tells_stop: bool = False
    token: CancelToken = field(default_factory=CancelToken)
    over: threading.Event = field(default_factory=threading.Event)
    result: str = ""
    error: BaseException | None = None


def _not_told(ending: Ending) -> None:
    pass


class Studio:
    def __init__(self, announce: Callable[[Ending], None] = _not_told) -> None:
        self._announce = announce
        self._lock = threading.Lock()
        # Those that nobody waits for any more
        self._beside: list[_Job] = []

    def make(
        self, work: Callable[[CancelToken], str], token: CancelToken, made: Sequence[Path] = ()
    ) -> str | None:
        """made: where work puts the new file. What work returns, or None when it takes long. Then it goes on, and the owner is told when it is ready.

        A stop ends it as long as it is waited for.
        """
        job = _Job(made)
        unregister = token.on_cancel(job.token.cancel)
        threading.Thread(target=self._run, args=(job, work), name="studio", daemon=True).start()
        try:
            job.over.wait(PATIENCE)
            with self._lock:
                if not job.over.is_set():
                    self._beside.append(job)
                    return None
        finally:
            unregister()
        if job.error:
            raise job.error
        return job.result

    def stop(self, tells: bool = False) -> bool:
        """Ends what goes on beside the conversation. Whether there was something. tells: the owner is told of it, because
        no reply says so."""
        with self._lock:
            jobs = list(self._beside)
        for job in jobs:
            job.tells_stop = tells
            job.token.cancel()
        return bool(jobs)

    def _run(self, job: _Job, work: Callable[[CancelToken], str]) -> None:
        try:
            job.result = run_blocking(lambda: work(job.token), job.token, "video")
        except BaseException as error:
            job.error = error
        with self._lock:
            job.over.set()
            is_beside = job in self._beside
            if is_beside:
                self._beside.remove(job)
        if is_beside:
            self._tell(job)

    def _tell(self, job: _Job) -> None:
        seconds = time.monotonic() - job.began
        if isinstance(job.error, Cancelled):
            if job.tells_stop:
                self._announce(Ending("stopped", seconds, "video", VIDEO_STOPPED))
        elif job.error:
            log.event("problem", where="video", text=str(job.error)[:300])
            why = str(job.error) if isinstance(job.error, ToolFailed) else ""
            self._announce(Ending("failed", seconds, "video", VIDEO_FAILED, why))
        else:
            self._announce(Ending("done", seconds, "video", VIDEO_READY, made=job.made))
