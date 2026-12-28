"""Vendored ninjatracing - converts .ninja_log to Chrome trace format.

Source: https://github.com/nico/ninjatracing
License: Apache 2.0
"""

from .ninjatracing import log_to_dicts

__all__ = ["log_to_dicts"]
