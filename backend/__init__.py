import os
import sys
from pathlib import Path

os.environ.setdefault("AE_HOST_APP", "company-suite")


def resolve_ae_plugin_backend() -> Path | None:
    if os.environ.get("AE_PLUGIN_ENABLED", "1").strip() == "0":
        return None
    override = os.environ.get("AE_PLUGIN_DIR", "").strip()
    candidates = []
    if override:
        candidates.append(Path(override) / "backend")
    suite_root = Path(__file__).resolve().parent.parent
    candidates.extend([
        suite_root / "plugins" / "aliexpress" / "backend",
        suite_root.parent / "aliExpress" / "backend",
    ])
    for cand in candidates:
        if (cand / "ae_plugin.py").exists():
            return cand.resolve()
    return None


if not getattr(sys, "frozen", False):
    _ae_backend = resolve_ae_plugin_backend()
    if _ae_backend is not None:
        _ae_str = str(_ae_backend)
        if _ae_str not in __path__:
            __path__.append(_ae_str)
