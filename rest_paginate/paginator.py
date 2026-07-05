"""Core iteration engine.

The engine knows nothing about a specific API. It repeatedly asks the
:class:`~rest_paginate.strategies.PaginationStrategy` for the next request,
calls the injected transport, and yields items until the strategy says stop
or a safety cap trips.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Iterator, List, NamedTuple, Optional


class Request(NamedTuple):
    """One HTTP request the transport should perform."""

    url: str
    params: Dict[str, Any]


class Page:
    """A parsed response handed back by the transport.

    Keeping this tiny and framework-neutral is deliberate: the transport
    adapts whatever client the caller uses (requests, httpx, urllib) into this
    shape, so the engine and strategies never depend on an HTTP library.
    """

    __slots__ = ("data", "_headers", "url")

    def __init__(
        self,
        data: Any,
        headers: Optional[Dict[str, str]] = None,
        url: str = "",
    ) -> None:
        self.data = data
        # Store headers lower-cased so lookups are case-insensitive, which is
        # what HTTP semantics call for and what real servers vary on.
        self._headers = {str(k).lower(): v for k, v in (headers or {}).items()}
        self.url = url

    def header(self, name: str, default: Optional[str] = None) -> Optional[str]:
        """Case-insensitive header lookup."""
        return self._headers.get(name.lower(), default)

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"Page(url={self.url!r}, headers={len(self._headers)}, data=...)"


# A transport is any callable that performs one request and returns a Page.
Transport = Callable[[Request], Page]


class PaginationError(RuntimeError):
    """Raised when pagination cannot make safe forward progress."""


def iterate_pages(
    transport: Transport,
    strategy: "PaginationStrategy",
    base_url: str,
    *,
    max_pages: Optional[int] = None,
) -> Iterator[Page]:
    """Yield :class:`Page` objects one request at a time.

    This is the low-level door. Most callers want :func:`paginate`, which
    flattens pages into items. Use this when you need response headers or the
    raw envelope of each page (for example to read a total-count header).

    A ``max_pages`` cap is strongly encouraged for any call against an API you
    do not control; a server bug or a strategy misconfiguration should not turn
    into an unbounded loop.
    """
    request: Optional[Request] = strategy.first_request(base_url)
    seen = 0
    prev: Optional[Request] = None
    while request is not None:
        if max_pages is not None and seen >= max_pages:
            return
        # Guard against a strategy that hands back the same request forever.
        if prev is not None and request == prev:
            raise PaginationError(
                "strategy returned an identical next request; stopping to "
                "avoid an infinite loop"
            )
        page = transport(request)
        yield page
        seen += 1
        prev = request
        request = strategy.next_request(page, request)


def paginate(
    transport: Transport,
    strategy: "PaginationStrategy",
    base_url: str,
    *,
    max_pages: Optional[int] = None,
    max_items: Optional[int] = None,
) -> Iterator[Any]:
    """Yield every item across every page as a flat stream.

    ``max_items`` stops early once that many items have been produced, which is
    handy for "give me the first N" without fetching the whole collection.
    """
    produced = 0
    for page in iterate_pages(
        transport, strategy, base_url, max_pages=max_pages
    ):
        items: List[Any] = strategy.items(page)
        for item in items:
            yield item
            produced += 1
            if max_items is not None and produced >= max_items:
                return


# Imported lazily for the type hint above without creating a circular import
# at module load time.
from .strategies import PaginationStrategy  # noqa: E402
