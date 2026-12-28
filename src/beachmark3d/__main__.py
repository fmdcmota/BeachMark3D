"""`python -m beachmark3d` does what `beachmark` does, for when that command is not found."""

import sys

from beachmark3d.cli import main

if __name__ == "__main__":
    sys.exit(main())
