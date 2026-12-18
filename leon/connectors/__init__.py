"""Connecteurs de sources. Chaque module s'enregistre via @register à l'import."""

from leon.connectors import base  # noqa: F401

# Les modules de connecteurs sont importés dans leon/connectors/_all.py (généré par l'intégration).
try:
    from leon.connectors import _all  # noqa: F401
except ImportError:  # pragma: no cover
    pass
