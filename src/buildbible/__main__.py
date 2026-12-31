"""``python -m buildbible``: the same as the command ``buildbible``."""
from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
