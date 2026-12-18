"""Single-container demo launcher; ordinary API and worker commands are unchanged."""
import os
import signal
import subprocess
import sys
import time


def run_stack(migration, api, worker, *, grace_seconds=15):
    """Migrate first, supervise both children, and stop together on failure."""
    children = []
    stopping = False

    def request_stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    previous = {sig: signal.signal(sig, request_stop)
                for sig in (signal.SIGTERM, signal.SIGINT)}

    def start(command):
        child = subprocess.Popen(command, start_new_session=True)
        children.append(child)
        return child

    try:
        print("Applying database migrations", flush=True)
        migrate = start(migration)
        while not stopping and migrate.poll() is None:
            time.sleep(0.2)
        if stopping:
            return 0
        if migrate.returncode != 0:
            print("Migration failed; refusing to start services", file=sys.stderr, flush=True)
            return 1
        children.remove(migrate)

        if stopping:
            return 0
        print("Starting API and indexing worker", flush=True)
        api_process = start(api)
        if stopping:
            return 0
        worker_process = start(worker)
        while not stopping:
            for name, child in (("API", api_process), ("Worker", worker_process)):
                if child.poll() is not None:
                    print(f"{name} exited ({child.returncode}); stopping stack",
                          file=sys.stderr, flush=True)
                    return 1
            time.sleep(0.2)
        return 0
    except OSError:
        print("Could not start a required process", file=sys.stderr, flush=True)
        return 1
    finally:
        # Let Uvicorn and Celery handle TERM first (Celery's warm shutdown).
        for child in children:
            if child.poll() is None:
                try:
                    child.terminate()
                except ProcessLookupError:
                    pass
        deadline = time.monotonic() + grace_seconds
        while any(child.poll() is None for child in children) and time.monotonic() < deadline:
            time.sleep(0.1)
        # Also clean up remaining descendants, such as the Node analyzer.
        for child in children:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def main():
    # Avoid silently falling back to local development addresses in the cloud.
    required = ("CODETRAIL_DATABASE_URL", "CODETRAIL_REDIS_URL")
    missing = [name for name in required if not os.environ.get(name, "").strip()]
    if missing:
        print("Missing hosted environment variables: " + ", ".join(missing),
              file=sys.stderr, flush=True)
        return 1
    os.environ["CODETRAIL_ENVIRONMENT"] = "production"
    python = sys.executable
    return run_stack(
        [python, "-m", "alembic", "upgrade", "head"],
        [python, "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0",
         "--port", os.environ.get("PORT", "8000")],
        [python, "-m", "celery", "-A", "app.workers.celery_app:celery_app",
         "worker", "--loglevel=info", "--pool=prefork", "--concurrency=1"],
    )


if __name__ == "__main__":
    raise SystemExit(main())
