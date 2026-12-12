"""Public commit identifier shared by authenticated reporting views."""
from functools import lru_cache
import os
import re
import subprocess


@lru_cache(maxsize=1)
def build_identifier():
    for name in ("RENDER_GIT_COMMIT", "GITHUB_SHA", "COMMIT_SHA", "STREAMLIT_COMMIT_SHA"):
        value = os.getenv(name, "").strip()
        if re.fullmatch(r"[a-fA-F0-9]{7,64}", value):
            return value[:12]
    try:
        value = subprocess.check_output(["git", "rev-parse", "--short=12", "HEAD"],
                                        stderr=subprocess.DEVNULL, text=True, timeout=1).strip()
        if re.fullmatch(r"[a-fA-F0-9]{12}", value):
            return value
    except (OSError, subprocess.SubprocessError, UnicodeError):
        pass
    return "build id unavailable"
