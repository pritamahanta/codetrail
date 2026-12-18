import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from app.hosted import main, run_stack


def command(code):
    return [sys.executable, "-c", code]


class HostedLauncherTests(unittest.TestCase):
    def test_requires_cloud_connections(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(main(), 1)

    def test_failed_migration_does_not_launch_services(self):
        with tempfile.TemporaryDirectory() as temporary:
            marker = Path(temporary) / "started"
            child = command(f"from pathlib import Path; Path({str(marker)!r}).touch()")
            self.assertEqual(run_stack(command("raise SystemExit(2)"), child, child), 1)
            self.assertFalse(marker.exists())

    def test_child_exit_fails_stack(self):
        with tempfile.TemporaryDirectory() as temporary:
            marker = Path(temporary) / "worker.pid"
            worker = command(f"import os,time; from pathlib import Path; "
                             f"Path({str(marker)!r}).write_text(str(os.getpid())); time.sleep(60)")
            api = command("import time; time.sleep(1); raise SystemExit(3)")
            self.assertEqual(run_stack(command("pass"), api, worker, grace_seconds=1), 1)
            self.assertTrue(marker.exists())
            with self.assertRaises(ProcessLookupError):
                os.kill(int(marker.read_text()), 0)

    def test_sigterm_stops_both_processes(self):
        with tempfile.TemporaryDirectory() as temporary:
            paths = [Path(temporary) / name for name in ("api.pid", "worker.pid")]
            children = [command(f"import os,time; from pathlib import Path; "
                                f"Path({str(path)!r}).write_text(str(os.getpid())); time.sleep(60)")
                        for path in paths]
            script = ("from app.hosted import run_stack; "
                      f"raise SystemExit(run_stack({command('pass')!r}, "
                      f"{children[0]!r}, {children[1]!r}, grace_seconds=1))")
            supervisor = subprocess.Popen(command(script))
            try:
                deadline = time.monotonic() + 10
                while not all(path.exists() for path in paths):
                    self.assertIsNone(supervisor.poll())
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.05)
                supervisor.send_signal(signal.SIGTERM)
                self.assertEqual(supervisor.wait(timeout=5), 0)
                for path in paths:
                    with self.assertRaises(ProcessLookupError):
                        os.kill(int(path.read_text()), 0)
            finally:
                if supervisor.poll() is None:
                    supervisor.terminate()
                    supervisor.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
