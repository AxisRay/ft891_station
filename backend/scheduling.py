"""Optional Linux thread placement; no realtime scheduling or extra privileges."""
import logging
import os

log = logging.getLogger(__name__)


def configure_thread(role, background=False):
    # Affinity applies to the calling thread only. Empty settings keep the OS
    # scheduler free to use every permitted CPU.
    requested = os.getenv('SDR_' + role.upper() + '_CPUS', '').strip()
    try:
        if requested:
            cpus = {int(value) for value in requested.split(',')}
            if not cpus or not cpus <= os.sched_getaffinity(0):
                raise ValueError('CPU is outside the permitted affinity mask')
            os.sched_setaffinity(0, cpus)
        if background:
            # Lower only spectrum priority; RX/audio retain normal priority.
            os.setpriority(os.PRIO_PROCESS, 0, 5)
    except (AttributeError, OSError, ValueError):
        log.exception('Unable to configure %s thread scheduling', role)
