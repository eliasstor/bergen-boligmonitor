"""Datainnsamlere for Finn.no, Hybel.no, SSB og lokale bolignyheter (RSS)."""

from .finn import collect_finn_bergen
from .hybel import collect_hybel_bergen
from .news import collect_bergen_housing_news
from .ssb import collect_ssb_bergen

__all__ = [
    "collect_finn_bergen",
    "collect_hybel_bergen",
    "collect_ssb_bergen",
    "collect_bergen_housing_news",
]
