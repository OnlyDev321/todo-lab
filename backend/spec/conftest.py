import os
import tempfile
from pathlib import Path

os.environ.setdefault(
    "SQLITE_DB_LOCATION",
    str(Path(tempfile.gettempdir()) / f"todo-lab-tests-{os.getpid()}.db"),
)
os.environ.setdefault("NODE_ENV", "test")
