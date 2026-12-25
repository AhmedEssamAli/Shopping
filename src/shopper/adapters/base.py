from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import Offer, PlatformFees


class NotCalibrated(RuntimeError):
    """The adapter has no verified search method yet."""


class Adapter(ABC):
    name: str
    label: str
    needs_browser: bool = False
    slow: bool = False  # a search takes many seconds: ask this shop only while it can still win (shelf.py)
    login_url: str = ""

    @abstractmethod
    async def search(self, query: str, limit: int = 12) -> list[Offer]: ...

    def cart_link(self, lines: list[tuple[Offer, int]]) -> str | None:
        """One link that puts all lines into this platform's cart, if the platform supports it."""
        return None

    supports_cart_push: bool = False

    async def add_to_cart(self, lines: list[tuple[Offer, int]]) -> list[str]:
        """Put lines into your real cart on the platform. Returns one status line per item."""
        raise NotImplementedError

    def live_fees(self) -> PlatformFees | None:
        """Fees the platform itself reported (better than config), if the adapter knows them."""
        return None

    def warning(self) -> str:
        """What is wrong with this shop's prices although it answered; empty when nothing is."""
        return ""

    async def close(self) -> None:
        return None
