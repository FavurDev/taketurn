"""PyInstaller signature-verification helper (Fix 5). Stdlib only, no live build."""

from __future__ import annotations

import hashlib
import pathlib


def verify_signature(dist_dir: object, signature_path: object) -> bool:
    """Verify a dist artifact against a detached .sig digest file.

    Supports both onedir and onefile PyInstaller layouts: dist_dir may be
    a directory (onedir) or a single file (onefile).

    Args:
        dist_dir: Path to the dist directory or file to verify.
        signature_path: Path to the detached signature (.sig) file holding
            the expected sha256 hex digest text.

    Returns:
        True when the sha256 digest matches; False otherwise.
    """
    try:
        sig = pathlib.Path(str(signature_path))
        text = sig.read_text(encoding="utf-8").strip()
    except OSError:
        return False
    if not text:
        return False
    expected = text.split()[0]
    try:
        target = pathlib.Path(str(dist_dir))
        if target.is_dir():
            digest = hashlib.sha256()
            for child in sorted(target.iterdir()):
                if child.is_file():
                    digest.update(child.read_bytes())
            actual = digest.hexdigest()
        else:
            actual = hashlib.sha256(target.read_bytes()).hexdigest()
    except OSError:
        return False
    return actual == expected
