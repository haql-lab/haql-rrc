"""RRC filing QC for Texas oil and gas production.

Deterministic, offline checks on production exports before they are filed to
the Railroad Commission of Texas, with a deadline and fine-exposure clock.
"""

from ._version import RULESET_VERSION, __version__

__all__ = ["__version__", "RULESET_VERSION"]