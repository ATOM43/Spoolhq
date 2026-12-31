"""What the Graphify program starts with. Graphify restarts itself as `<python> -m graphify`
to fix the hash seed, which a standalone program can't do, so the variable is set before the
import; the seed itself is fixed by PyInstaller's `--python-option=hash_seed=0`."""

import multiprocessing
import os

os.environ.setdefault("PYTHONHASHSEED", "0")
from graphify.__main__ import main  # noqa: E402

if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
