"""Synthetic Phase 2 catalog generator wrapper for test fixtures.

Re-exports the packaged generator from ``bilder.synthetic`` so existing test
imports and CLI invocations remain compatible.
"""

from bilder.synthetic import (
    SYNTHETIC_SCANNER_VERSION,
    generate_synthetic_catalog,
    main,
)

__all__ = [
    "SYNTHETIC_SCANNER_VERSION",
    "generate_synthetic_catalog",
    "main",
]

if __name__ == "__main__":
    raise SystemExit(main())
