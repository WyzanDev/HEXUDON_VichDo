"""Deterministic work clock (goal7 step 4, pkg-wb, 25/11/2026).

Counts calls of the solver's work kernels (no clocks). With HEXUDON_WORK_BUDGET=1 the per-day budget is expressed in
work units = sum(WEIGHTS[k] * count[k]); the budget for a day is UNITS_PER_SECOND (machine constant, measured by
build/calibrate_wb.py and stored in work_constant.json) x seconds, where seconds come from the payload only
(daySeconds - 3). Every count is a pure function of the computation, so a guard that compares counts gives the same
decision on any machine and under any load. HEXUDON_WB_TRACE=1 adds per-plan_day records (counts + wall seconds,
diagnostics only, never read by a decision).
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path

ENABLED = os.environ.get('HEXUDON_WORK_BUDGET') == '1'
TRACE = os.environ.get('HEXUDON_WB_TRACE') == '1'
COUNTS: dict = {}
TRACE_ROWS: list = []
# Absolute per-day deadlines in work units (set by pvp_solver before the planner forks; inherited by the worker).
LIMITS: dict = {}
_CONST = None


# Stage 1c (p3hc): the read-modify-write below can lose an increment when exact_routes threads add concurrently.
_LOCK = threading.Lock()


def _reinit_lock():
    global _LOCK
    _LOCK = threading.Lock()  # a fork can happen while another thread holds the lock


os.register_at_fork(after_in_child=_reinit_lock)


def add(key, n=1):
    with _LOCK:
        COUNTS[key] = COUNTS.get(key, 0) + n


def snapshot():
    return dict(COUNTS)


def constant():
    """{'units_per_second': U, 'weights': {...}, ...} from work_constant.json next to this file."""
    global _CONST
    if _CONST is None:
        _CONST = json.loads((Path(__file__).with_name('work_constant.json')).read_text())
    return _CONST


def units(counts=None):
    w = constant()['weights']
    c = COUNTS if counts is None else counts
    return sum(w.get(k, w.get(k.split(':')[0] + ':*', 0.0)) * v for k, v in c.items())


def day_units():
    """Work units of the day so far: counted units plus the fixed per-day overhead (process start, imports,
    prepare, final validation) expressed in units."""
    c = constant()
    return units() + c['units_per_second'] * c.get('overhead_seconds', 0.0)


class WorkCut(Exception):
    """Raised at a planner checkpoint once the day's hard work limit is passed (deterministic cutoff)."""
