"""Desktop BigRun connection manager, using the project's Python environment."""
from pathlib import Path
import sys

if not getattr(sys, "frozen", False):
    MODULES = Path(__file__).resolve().parents[1] / "modules"
    sys.path.insert(0, str(MODULES))
    sys.path.insert(0, str(MODULES / "acquisition"))

from bigrun.launch import main

if __name__ == "__main__":
    main()
