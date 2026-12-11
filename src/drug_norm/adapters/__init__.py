r"""Adapters that normalize drug records from specific sources into the common schema.

Each adapter reads source‑specific input and emits :class:`dict`\s conforming to
:mod:`drug_norm.schema`.  The ``source`` key on each emitted record identifies
the originating system.
"""

from __future__ import annotations

from drug_norm.schema import coerce_record, REQUIRED_KEYS

__all__ = ["tamin", "sakhad"]
