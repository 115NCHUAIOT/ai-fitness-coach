"""Ensure NLTK data is present without unexpected network access in offline mode."""

from __future__ import annotations

import nltk


def ensure_nltk_resource(package: str, resource: str, offline: bool) -> None:
    """Check a local NLTK resource, downloading only when explicitly online."""
    try:
        nltk.data.find(resource)
    except (LookupError, OSError) as exc:
        if offline:
            raise RuntimeError(
                f"Offline startup requires NLTK resource {package!r} in the local data path"
            ) from exc
        if not nltk.download(package):
            raise RuntimeError(f"Could not download NLTK resource {package!r}")
