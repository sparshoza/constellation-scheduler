import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.wsgi import application as app  # noqa: E402

__all__ = ["app"]
