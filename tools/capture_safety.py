"""Safety helpers for visual QA that runs the real Drift Off timer UI."""

from __future__ import annotations

import time


def disarm_shutdown_for_capture(timer: object) -> None:
    """Prevent a visual QA timer from ever powering off the workstation."""
    def finish_without_shutdown() -> None:
        # _tick is in its expiry callback here; do not try to cancel that fired job.
        timer.tick_job = None
        timer.cancel_timer()

    timer._finish_timer = finish_without_shutdown


def cancel_countdown_tick(timer: object) -> None:
    """Cancel the timer callback after a manual preview refresh."""
    tick_job = getattr(timer, "tick_job", None)
    if tick_job:
        try:
            timer.after_cancel(tick_job)
        except Exception:
            pass
    timer.tick_job = None


def refresh_timer_for_capture(timer: object) -> None:
    """Refresh the real timer display once, without leaving a countdown armed."""
    timer._tick()
    cancel_countdown_tick(timer)


def refresh_pinned_timer_for_capture(timer: object, total_seconds: int, elapsed_seconds: int) -> int:
    """Pin timer state, then update countdown text and ring from the same snapshot."""
    timer.state.start(total_seconds, now=time.monotonic() - elapsed_seconds)
    refresh_timer_for_capture(timer)
    return timer.state.remaining()
