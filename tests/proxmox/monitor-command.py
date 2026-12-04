#!/usr/bin/env python3
"""Run an integration command and report progress from its log."""
import argparse
import os
from pathlib import Path
import signal
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--log', required=True, type=Path)
    parser.add_argument('--progress-log', type=Path, help='separate file written by the test')
    parser.add_argument('--interval', type=int, default=60)
    parser.add_argument('--idle-timeout', type=int, default=600)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if not args.command or args.interval < 1 or args.idle_timeout < args.interval:
        parser.error('provide a command and positive intervals, with idle timeout at least interval')
    command = args.command[1:] if args.command[0] == '--' else args.command
    if not command:
        parser.error('provide a command after --')
    # The log may contain generated test credentials.
    fd = os.open(args.log, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb', buffering=0) as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        previous = 0
        last_progress = time.monotonic()
        try:
            while process.poll() is None:
                try:
                    return process.wait(timeout=args.interval)
                except subprocess.TimeoutExpired:
                    pass
                current = os.fstat(log.fileno()).st_size
                if args.progress_log and args.progress_log.exists():
                    current += args.progress_log.stat().st_size
                if current != previous:
                    last_progress = time.monotonic()
                print(f'Integration test running, {current} log bytes, '
                      f'{int(time.monotonic() - last_progress)} seconds without output', flush=True)
                previous = current
                if time.monotonic() - last_progress >= args.idle_timeout:
                    print('Integration test stopped after no log progress.', flush=True)
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait()
                    return 124
            return process.returncode
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait()


if __name__ == '__main__':
    raise SystemExit(main())
