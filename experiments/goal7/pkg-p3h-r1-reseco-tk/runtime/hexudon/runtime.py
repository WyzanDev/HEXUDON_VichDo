"""Planning CPU accounting, including completed native helper processes."""
import time
try:
    import resource
except ImportError:
    resource = None

CPU_SCOPE = ('parent process plus completed native child processes' if resource is not None
             else 'parent process only; child CPU accounting unavailable on this platform')


def total_cpu_seconds():
    if resource is None:
        return time.process_time()
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return time.process_time() + children.ru_utime + children.ru_stime
