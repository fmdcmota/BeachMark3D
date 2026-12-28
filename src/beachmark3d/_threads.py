"""One thread for numpy's linear algebra when the program runs by itself.

The matrices here are small, so more threads win no time, but on 16 cores numpy sets half a
gigabyte aside for them. This has to be imported before numpy. A number already set stays, and a
script that uses `beachmark3d` as a library is left alone.
"""

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
