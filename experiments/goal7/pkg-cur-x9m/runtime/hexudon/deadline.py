"""Run a timed planner in a process with simulator-checked checkpoints."""
from __future__ import annotations

import multiprocessing
import os
from pathlib import Path
import pickle
import signal
import tempfile
import time
import traceback

from .hybrid import HybridPlan


def _worker(planner, args, kwargs, folder):
    from . import workclock
    trace_start = len(workclock.TRACE_ROWS)
    if os.name == 'posix':
        os.setsid()
    published = folder / 'incumbent'
    pending = folder / 'pending'

    def checkpoint(candidate, stage):
        with pending.open('wb') as handle:
            pickle.dump((candidate, stage), handle)
        pending.replace(published)

    try:
        checkpoint(planner(*args, **kwargs, checkpoint=checkpoint), 'complete')
    except Exception:
        (folder / 'error').write_text(traceback.format_exc())
        if os.environ.get('HEXUDON_P3C_VERIFY_LOG'):
            with open(os.environ['HEXUDON_P3C_VERIFY_LOG'], 'a') as handle:
                handle.write(f'{os.getpid()} WORKER ERROR {traceback.format_exc()}\n')
    finally:
        try:
            from . import native_inproc
            native_inproc.dump_timing()
        except Exception:  # noqa: BLE001
            pass
        # step 4 (pkg-wb): hand the worker's final work counts (also at a deterministic WorkCut) back to the parent
        if workclock.ENABLED or workclock.TRACE:
            import json
            (folder / 'wb.json').write_text(json.dumps({'counts': workclock.snapshot(),
                                                        'trace': workclock.TRACE_ROWS[trace_start:]}))


def _stop(process):
    if not process.is_alive():
        return
    if os.name == 'posix':
        try:
            # The worker and its native helpers share a dedicated process group.
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            process.kill()
    else:
        process.kill()
    process.join()


LAST_WB = {'data': None}  # step 4 (pkg-wb): work counts + trace rows of the last plan_before worker


def plan_before(planner, stop_at, fallback, *args, **kwargs):
    """Return the final plan or the latest fully written checkpoint at cutoff.

    stop_at=None (fixed-work evaluation, HEXUDON_FIXED_WORK=1): same forked worker and pickled result, but the
    parent waits for the planner to finish, so the result never depends on wall time."""
    context = multiprocessing.get_context('fork' if os.name == 'posix' else 'spawn')
    LAST_WB['data'] = None
    stage, error = 'idle', None
    best = fallback
    if stop_at is None or time.monotonic() < stop_at:
        with tempfile.TemporaryDirectory(prefix='hexudon-plan-') as temp:
            folder = Path(temp)
            process = context.Process(target=_worker, args=(planner, args, kwargs, folder))
            process.start()
            try:
                process.join(None if stop_at is None else max(0, stop_at - time.monotonic()))
            finally:
                _stop(process)
                process.close()
            published = folder / 'incumbent'
            if published.exists():
                with published.open('rb') as handle:
                    best, stage = pickle.load(handle)
            failure = folder / 'error'
            if failure.exists():
                error = failure.read_text()
            wb_file = folder / 'wb.json'
            if wb_file.exists():
                import json
                LAST_WB['data'] = json.loads(wb_file.read_text())

    if stage == 'complete':
        return best
    diagnostics = dict(getattr(best, 'diagnostics', {}))
    diagnostics['live_budget'] = {
        'status': ('work cut' if error and 'WorkCut' in error else 'planner error') if error else 'planning cutoff',
        'checkpoint': stage,
    }
    if error:
        diagnostics['live_budget']['error'] = error
    return HybridPlan(best.actions, best.result, best.rendezvous, diagnostics,
                      continuation=getattr(best, 'continuation', None))
