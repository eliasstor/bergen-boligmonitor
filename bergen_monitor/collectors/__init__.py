"""Datainnsamlere for Finn.no, Hybel.no og Statistisk sentralbyrå (SSB)."""

from .finn import collect_finn_bergen
from .hybel import collect_hybel_bergen
from .ssb import collect_ssb_bergen

__all__ = ["collect_finn_bergen", "collect_hybel_bergen", "collect_ssb_bergen"]
