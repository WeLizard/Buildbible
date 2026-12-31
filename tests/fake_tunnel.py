"""A stand-in for a tunnel program in the tests of access from a phone: it prints a made-up address the way a
real tunnel prints its own, then waits to be stopped.

``fake_tunnel.py <port>`` — the port it was pointed at is part of the address, so a test sees the Studio passed it.
``FAKE_TUNNEL_DIES_WHEN=<file>`` — it ends by itself once that file appears (a tunnel that dropped; the test says
when, so a slow machine does not change the story).
``FAKE_TUNNEL_SILENT=1`` — it never prints an address."""
import os
import sys
import time

port = sys.argv[1] if len(sys.argv) > 1 else "0"
time.sleep(0.2)
print("starting the fake tunnel", flush=True)
if not os.environ.get("FAKE_TUNNEL_SILENT"):
    print(f"Your quick tunnel is ready: https://fake-{port}.example.test", flush=True)
dies = os.environ.get("FAKE_TUNNEL_DIES_WHEN")
while not (dies and os.path.exists(dies)):
    time.sleep(0.1)
print("the fake tunnel stops", flush=True)
