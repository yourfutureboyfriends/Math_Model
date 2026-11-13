"""Synthetic job handlers for the job-manager tests. Registered only when ML_JOB_TEST_KINDS=1, so the API
can never submit them in normal operation. They touch no real evidence."""
import os
import subprocess
import sys
import time
from pathlib import Path


def sleeper(config, progress, job):
    """Starts a grandchild (like the evaluator subprocess) and sleeps, reporting progress."""
    marker = Path(os.environ['ML_RESEARCH_ROOT']) / f"{job['id']}.grandchild"
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])
    marker.write_text(str(child.pid))
    # Wall-clock deadline: progress writes take time, so counting ticks would overrun the requested duration.
    start, seconds = time.monotonic(), float(config.get('seconds', 30))
    i = 0
    while time.monotonic() - start < seconds:
        progress('sleeping', min(1.0, (time.monotonic() - start) / seconds), f'tick {i}')
        i += 1
        time.sleep(0.2)
    child.kill()
    return {'slept': True}


def quick(config, progress, job):
    progress('working', 0.5, 'halfway')
    out = Path(os.environ['ML_RESEARCH_ROOT']) / f"{job['id']}.ran"
    with out.open('a') as f:
        f.write('x')
    return {'ok': True}


def hog(config, progress, job):
    """Allocates and touches memory past a small budget so the supervisor's memory enforcement can be tested."""
    block = bytearray(int(config.get('mb', 400)) * 1024 * 1024)
    for i in range(0, len(block), 4096):
        block[i] = 1
    for i in range(300):
        progress('holding', i / 300, 'holding memory')
        time.sleep(0.1)
    return {'held': len(block)}


def broken(config, progress, job):
    raise RuntimeError('synthetic failure')


TEST_KINDS = {
    'test_sleep': {'handler': 'api.ml.job_fixtures:sleeper', 'timeout': 60, 'cpu_seconds': 120, 'memory_mb': 2048,
                   'max_attempts': 2, 'group': 'test_sleep', 'roles': ('pm',), 'config': {'seconds': int}, 'label': 'Test sleep'},
    'test_quick': {'handler': 'api.ml.job_fixtures:quick', 'timeout': 60, 'cpu_seconds': 60, 'memory_mb': 2048,
                   'max_attempts': 1, 'group': 'test_quick', 'roles': ('pm',), 'config': {'n': int}, 'label': 'Test quick'},
    'test_hog': {'handler': 'api.ml.job_fixtures:hog', 'timeout': 60, 'cpu_seconds': 60, 'memory_mb': 150,
                 'max_attempts': 1, 'group': 'test_hog', 'roles': ('pm',), 'config': {'mb': int}, 'label': 'Test memory hog'},
    'test_broken': {'handler': 'api.ml.job_fixtures:broken', 'timeout': 60, 'cpu_seconds': 60, 'memory_mb': 2048,
                    'max_attempts': 1, 'group': 'test_broken', 'roles': ('pm',), 'config': {}, 'label': 'Test broken'},
}
