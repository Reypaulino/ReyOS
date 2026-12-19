"""Opt-in, bounded read-only Rust bridge; failures retain the existing backend."""
import json
import logging
import os
import selectors
import subprocess
import time

ENGINE = "/usr/bin/reyos-connect-engine"
LIMIT = 4 * 1024 * 1024
TIMEOUT = 4.0
COMMANDS = frozenset({"tailscale-summary", "wireguard-summary", "bluetooth",
                      "sync-summaries", "device-ids"})
log = logging.getLogger("reyos-connect.rust")


def enabled():
    return (os.environ.get("REYOS_RUST_CONNECT") == "1"
            and os.environ.get("REYOS_CONNECT_LEGACY") != "1")


def _exchange(command, request):
    """Drain stdout while writing stdin, with a single deadline and byte cap."""
    deadline = time.monotonic() + TIMEOUT
    proc = subprocess.Popen([ENGINE, command], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    output = bytearray()
    try:
        with selectors.DefaultSelector() as selector:
            os.set_blocking(proc.stdout.fileno(), False)
            selector.register(proc.stdout, selectors.EVENT_READ)
            if request:
                os.set_blocking(proc.stdin.fileno(), False)
                selector.register(proc.stdin, selectors.EVENT_WRITE)
            else:
                proc.stdin.close()
            pos = 0
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("helper deadline")
                for key, _ in selector.select(remaining):
                    pipe = key.fileobj
                    if pipe is proc.stdin:
                        try:
                            pos += os.write(pipe.fileno(), request[pos:pos + 65536])
                        except BlockingIOError:
                            continue
                        if pos == len(request):
                            selector.unregister(pipe)
                            pipe.close()
                    else:
                        try:
                            chunk = os.read(pipe.fileno(), min(65536, LIMIT + 1 - len(output)))
                        except BlockingIOError:
                            continue
                        if not chunk:
                            selector.unregister(pipe)
                            pipe.close()
                        else:
                            output.extend(chunk)
                            if len(output) > LIMIT:
                                raise ValueError("helper output too large")
        if proc.wait(timeout=max(0.0, deadline - time.monotonic())):
            raise ValueError("helper failed")
        return json.loads(output)
    finally:
        proc.stdin.close()
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def call(command, payload=None):
    if not enabled() or command not in COMMANDS:
        return None
    try:
        request = json.dumps(payload, allow_nan=False).encode("utf-8") if payload is not None else b""
        if len(request) > LIMIT:
            return None
        return _exchange(command, request)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError, UnicodeError):
        # Never log input, output, peer names, addresses or credentials.
        log.debug("Rust helper unavailable for %s; retaining legacy behavior", command)
        return None
