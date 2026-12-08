"""SQL 核验运维台 backend package.

The console is a read-only BFF in front of ``sqlfluff-service``.  It never
writes to the service database; all service access is SELECT-only (I1/I2).
"""

from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.1.0"
