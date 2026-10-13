"""Single source of truth for haql-rrc version numbers.

Mirrors haql-qc's convention: ``__version__`` is the distribution and
``RULESET_VERSION`` is the meaning of the findings. haql-rrc reuses the
haql-qc RULESET_VERSION for the parts of the run that inherit qc rules, and
carries its own filing-layer ruleset version so a filing finding stays
interpretable after the filing rules move on.
"""

__version__ = "0.1.0"

RULESET_VERSION = "1.0.0"

TOOL = "haql-rrc"