"""Desktop launcher for BuildBible Studio."""
import argparse
import os
import sys
import threading
import time
import webbrowser

import uvicorn

from .app import create_app
from .reach import login_url_from_running_studio, studio_is_running
from .lag_watch import LagWatch
from ..onboarding.proctree import stay_responsive
from ..storage.db import DatabaseManager, get_default_db_path


def open_when_ready(server: uvicorn.Server, page: str, wait: float = 120.0) -> None:
    """The browser comes when the Studio answers: a page opened earlier shows a connection error instead."""
    until = time.monotonic() + wait
    while not server.started and not server.should_exit and time.monotonic() < until:
        time.sleep(0.1)
    if server.started:
        webbrowser.open(page)


def main():
    parser = argparse.ArgumentParser(description="BuildBible Studio Launcher")
    parser.add_argument("--host", default="127.0.0.1", help="Loopback host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8790, help="Port to listen on (default: 8790)")
    parser.add_argument("--snip", action="store_true",
                        help="also start the screenshot helper (tray icon and hotkey; needs buildbible[snip])")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    parser.add_argument("--open", choices=["phone"], help="Open the Studio on this window: phone - access from a phone")
    parser.add_argument("--desktop", action="store_true",
                        help="Run as an installed program (Windows): an icon near the clock opens and closes the Studio")
    parser.add_argument("--mobile-origin", default=os.environ.get("BUILDBIBLE_MOBILE_ORIGIN"),
                        help="Public HTTPS origin of the separate mobile gateway")
    parser.add_argument("--mobile-listener", action="store_true",
                        help="Start only the device listener for a local reverse tunnel, on the chosen port")
    args = parser.parse_args()
    if args.desktop and os.name != "nt":
        parser.error("--desktop is the installed program for Windows")
    window = f"#{args.open}" if args.open else ""  # the redirect of the sign-in link keeps it
    if args.mobile_listener:
        if args.host != "127.0.0.1" or args.port == 8790 or not args.mobile_origin or args.snip:
            parser.error("Mobile listener requires a separate loopback port and --mobile-origin")
        app = create_app(get_default_db_path(), mobile_origin=args.mobile_origin, mobile_only=True)
        # The owner instance owns startup recovery, workers and shutdown hooks.
        uvicorn.run(app, host=args.host, port=args.port, proxy_headers=False, lifespan="off", log_level="info")
        return

    url = f"http://{args.host}:{args.port}"
    if studio_is_running(url):
        # Already running: do not fail on the busy port, just sign this browser in.
        link = login_url_from_running_studio(url, get_default_db_path().parent)
        if link is None:
            print()
            print(f" BuildBible Studio already runs at {url}, but it did not accept a sign-in request.")
            print(" It was probably started from another data folder. Close it and start BuildBible again.")
            print()
            raise SystemExit(1)
        print()
        print(f" BuildBible Studio already runs at {url}; signing in...")
        print()
        if not args.no_browser:
            webbrowser.open(link + window)
        else:
            print(" Owner sign-in link (single use, expires in 120 s):")
            print(f" {link}")
        return

    stay_responsive()
    db_mgr = DatabaseManager()
    app = create_app(db_mgr.db_path, mobile_origin=args.mobile_origin)
    app.state.desktop = args.desktop
    app.router.on_startup.append(LagWatch(db_mgr.db_path.parent / "logs" / "studio-slow.log").start)

    from ..core import helper_token  # the helper's token file: readable by this user only
    helper_token.restrict_to_current_user(helper_token.token_path(db_mgr.db_path.parent))
    if args.snip:
        import subprocess
        subprocess.Popen([sys.executable, "-m", "buildbible.snip", "--url", url, "--state-dir", str(db_mgr.db_path.parent)])
    # One-time owner sign-in link (WeLizard/BuildBible#2). It works once and
    # expires; a new launcher start issues a new link.
    login_url = f"{url}/auth/bootstrap?code={app.state.session_mgr.issue_bootstrap_code()}"
    print(f"\n==========================================")
    print(f" BuildBible Studio starting at: {url}")
    print(f" Press Ctrl+C to stop.")
    print(f"==========================================\n")

    # The installed program has no console: its log file keeps no one-time links of the access log.
    server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.port, log_level="info",
                                           access_log=not args.desktop, timeout_graceful_shutdown=8 if args.desktop else None))
    if args.no_browser:
        print(f" Owner sign-in link (single use, expires in "
              f"{app.state.session_mgr.BOOTSTRAP_TTL_SECONDS} s):\n {login_url}\n")
    else:
        threading.Thread(target=open_when_ready, args=(server, login_url + window), daemon=True).start()
    if args.desktop:
        from .tray import Tray
        tray = Tray(server, url, app.state.session_mgr.issue_bootstrap_code, db_mgr.db_path)
        tray.start()
    try:
        server.run()
    finally:
        if args.desktop:
            tray.stop()
    if not server.started:
        sys.exit(3)


if __name__ == "__main__":
    main()
