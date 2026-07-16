"""Extract and cache application icons from acquired APK files."""

from __future__ import annotations

import zipfile
from io import BytesIO
from pathlib import Path
from typing import List, Optional

from PIL import Image

_DENSITY_ORDER = ("xxxhdpi", "xxhdpi", "xhdpi", "hdpi", "mdpi", "ldpi", "anydpi")
_ICON_MARKERS = ("ic_launcher", "ic_launcher_round", "app_icon", "launcher_icon")
_DEFAULT_ICON_PATH = Path(__file__).resolve().parents[2] / "assets" / "icons" / "android_default.png"


def _score_icon_path(path: str) -> int:
    lower = path.lower()
    score = 0
    for index, density in enumerate(_DENSITY_ORDER):
        if density in lower:
            score += (len(_DENSITY_ORDER) - index) * 10
    if "/mipmap-" in lower:
        score += 5
    if any(marker in lower for marker in _ICON_MARKERS):
        score += 20
    if lower.endswith(".png"):
        score += 2
    return score


def _pick_best_icon(names: List[str]) -> Optional[str]:
    candidates = [name for name in names if name.lower().endswith((".png", ".webp"))]
    if not candidates:
        return None
    launcher_candidates = [
        name
        for name in candidates
        if any(marker in name.lower() for marker in _ICON_MARKERS) or "/mipmap-" in name.lower()
    ]
    pool = launcher_candidates or candidates
    return max(pool, key=_score_icon_path)


def extract_icon_from_apk(apk_path: Path, output_path: Path, *, size: int = 48) -> bool:
    """Extract a launcher icon from ``apk_path`` and save a PNG to ``output_path``."""
    if not apk_path.exists():
        return False
    try:
        with zipfile.ZipFile(apk_path) as archive:
            icon_name = _pick_best_icon(archive.namelist())
            if not icon_name:
                return False
            raw = archive.read(icon_name)
        image = Image.open(BytesIO(raw))
        if image.mode not in ("RGB", "RGBA"):
            image = image.convert("RGBA")
        image.thumbnail((size, size), Image.Resampling.LANCZOS)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        image.save(output_path, format="PNG")
        return output_path.exists()
    except Exception:
        return False


def icon_cache_path(evidence_root: Path, package_name: str) -> Path:
    safe_name = package_name.replace(".", "_")
    return evidence_root / "applications" / "icons" / f"{safe_name}.png"


def resolve_icon_path(
    evidence_root: Path,
    package_name: str,
    *,
    local_apk_path: Optional[str] = None,
) -> Optional[Path]:
    """Return a cached icon path, extracting from APK on demand when needed."""
    cached = icon_cache_path(evidence_root, package_name)
    if cached.exists() and cached.stat().st_size > 0:
        return cached

    apk_candidates: List[Path] = []
    if local_apk_path:
        apk_candidates.append(evidence_root.parent / Path(local_apk_path))
    safe_name = package_name.replace(".", "_")
    apk_candidates.append(evidence_root / "applications" / "apks" / f"{safe_name}.apk")

    for apk_path in apk_candidates:
        if extract_icon_from_apk(apk_path, cached):
            return cached
    return None


def default_android_icon_path() -> Path:
    if _DEFAULT_ICON_PATH.exists():
        return _DEFAULT_ICON_PATH
    _DEFAULT_ICON_PATH.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGBA", (48, 48), (0, 0, 0, 0))
    from PIL import ImageDraw

    draw = ImageDraw.Draw(image)
    draw.ellipse((2, 2, 46, 46), fill="#3DDC84")
    draw.rectangle((20, 8, 28, 14), fill="white")
    draw.ellipse((14, 18, 34, 36), fill="white")
    draw.ellipse((18, 24, 22, 28), fill="#3DDC84")
    draw.ellipse((26, 24, 30, 28), fill="#3DDC84")
    draw.rectangle((20, 30, 28, 34), fill="#3DDC84")
    image.save(_DEFAULT_ICON_PATH, format="PNG")
    return _DEFAULT_ICON_PATH
