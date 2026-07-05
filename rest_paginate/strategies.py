"""Pagination strategies.

Each strategy answers three questions for the engine:

* what is the first request?
* given a page, what is the next request (or ``None`` to stop)?
* how do I pull the list of items out of a page?

Add support for a new API shape by writing a small strategy; the engine does
not change.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Union

from .paginator import Page, Request

# An items selector is either a top-level key, a dotted path ("data.items"),
# a callable that receives the parsed body and returns the list, or None to
# mean "the body is already the list".
ItemsKey = Union[str, Callable[[Any], Any], None]


def _select(body: Any, key: ItemsKey) -> Any:
    """Resolve a selector against a parsed response body."""
    if key is None:
        return body
    if callable(key):
        return key(body)
    node: Any = body
    for part in str(key).split("."):
        if isinstance(node, dict):
            node = node.get(part)
        else:
            return None
    return node


def _extract_items(body: Any, key: ItemsKey) -> List[Any]:
    value = _select(body, key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise TypeError(
            f"expected a list of items at {key!r}, got {type(value).__name__}"
        )
    return value


class PaginationStrategy:
    """Base class. Subclasses implement the three engine hooks."""

    def first_request(self, base_url: str) -> Request:  # pragma: no cover
        raise NotImplementedError

    def next_request(
        self, page: Page, prev_request: Request
    ) -> Optional[Request]:  # pragma: no cover
        raise NotImplementedError

    def items(self, page: Page) -> List[Any]:  # pragma: no cover
        raise NotImplementedError


class PageNumberStrategy(PaginationStrategy):
    """``?page=1``, ``?page=2`` style pagination.

    Because page-number APIs rarely advertise "there is a next page", the
    strategy stops when a page comes back empty, or (when ``page_size`` is
    known) when a page returns fewer items than a full page.
    """

    def __init__(
        self,
        *,
        page_param: str = "page",
        size_param: str = "per_page",
        page_size: Optional[int] = None,
        start_page: int = 1,
        items_key: ItemsKey = None,
        extra_params: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.page_param = page_param
        self.size_param = size_param
        self.page_size = page_size
        self.start_page = start_page
        self.items_key = items_key
        self.extra_params = dict(extra_params or {})

    def first_request(self, base_url: str) -> Request:
        params = dict(self.extra_params)
        params[self.page_param] = self.start_page
        if self.page_size is not None:
            params[self.size_param] = self.page_size
        return Request(base_url, params)

    def next_request(
        self, page: Page, prev_request: Request
    ) -> Optional[Request]:
        count = len(self.items(page))
        if count == 0:
            return None
        if self.page_size is not None and count < self.page_size:
            return None
        params = dict(prev_request.params)
        params[self.page_param] = params.get(self.page_param, self.start_page) + 1
        return Request(prev_request.url, params)

    def items(self, page: Page) -> List[Any]:
        return _extract_items(page.data, self.items_key)


class OffsetStrategy(PaginationStrategy):
    """``?offset=0&limit=50`` style pagination.

    ``limit`` is required: offset paging has no natural stop signal, so the
    strategy needs the page size to know when a short page means "done".
    """

    def __init__(
        self,
        *,
        limit: int,
        offset_param: str = "offset",
        limit_param: str = "limit",
        start_offset: int = 0,
        items_key: ItemsKey = None,
        extra_params: Optional[Dict[str, Any]] = None,
    ) -> None:
        if limit <= 0:
            raise ValueError("limit must be a positive integer")
        self.limit = limit
        self.offset_param = offset_param
        self.limit_param = limit_param
        self.start_offset = start_offset
        self.items_key = items_key
        self.extra_params = dict(extra_params or {})

    def first_request(self, base_url: str) -> Request:
        params = dict(self.extra_params)
        params[self.offset_param] = self.start_offset
        params[self.limit_param] = self.limit
        return Request(base_url, params)

    def next_request(
        self, page: Page, prev_request: Request
    ) -> Optional[Request]:
        count = len(self.items(page))
        if count < self.limit:
            return None
        params = dict(prev_request.params)
        params[self.offset_param] = (
            params.get(self.offset_param, self.start_offset) + self.limit
        )
        return Request(prev_request.url, params)

    def items(self, page: Page) -> List[Any]:
        return _extract_items(page.data, self.items_key)


class CursorStrategy(PaginationStrategy):
    """Opaque-cursor pagination where the next cursor lives in the body.

    The response carries something like ``{"next_cursor": "abc", "data": [...]}``.
    Iteration stops when that field is missing or falsy.
    """

    def __init__(
        self,
        *,
        cursor_key: ItemsKey = "next_cursor",
        cursor_param: str = "cursor",
        items_key: ItemsKey = None,
        initial_cursor: Optional[str] = None,
        extra_params: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.cursor_key = cursor_key
        self.cursor_param = cursor_param
        self.items_key = items_key
        self.initial_cursor = initial_cursor
        self.extra_params = dict(extra_params or {})

    def first_request(self, base_url: str) -> Request:
        params = dict(self.extra_params)
        if self.initial_cursor is not None:
            params[self.cursor_param] = self.initial_cursor
        return Request(base_url, params)

    def next_request(
        self, page: Page, prev_request: Request
    ) -> Optional[Request]:
        cursor = _select(page.data, self.cursor_key)
        if not cursor:
            return None
        params = dict(prev_request.params)
        params[self.cursor_param] = cursor
        return Request(prev_request.url, params)

    def items(self, page: Page) -> List[Any]:
        return _extract_items(page.data, self.items_key)


# rel="next" inside a single Link header segment, e.g.
#   <https://api.example.com/items?page=2>; rel="next"
_LINK_SEGMENT = re.compile(r"<([^>]*)>\s*;\s*(.*)")
_REL = re.compile(r'rel\s*=\s*"?([^",;]+)"?')


def parse_link_header(value: Optional[str]) -> Dict[str, str]:
    """Parse an RFC 5988 ``Link`` header into ``{rel: url}``.

    Returns an empty mapping for a missing or unparseable header rather than
    raising, so a server that simply omits the header ends iteration cleanly.
    """
    links: Dict[str, str] = {}
    if not value:
        return links
    for segment in value.split(","):
        match = _LINK_SEGMENT.match(segment.strip())
        if not match:
            continue
        url, attrs = match.group(1), match.group(2)
        rel = _REL.search(attrs)
        if rel:
            links[rel.group(1).strip()] = url.strip()
    return links


class LinkHeaderStrategy(PaginationStrategy):
    """RFC 5988 ``Link`` header pagination (the GitHub API style).

    The next page's full URL arrives in the response header, so the next
    request carries an empty params dict; everything is already baked into the
    URL the server gave us.
    """

    def __init__(
        self,
        *,
        rel: str = "next",
        header_name: str = "Link",
        items_key: ItemsKey = None,
        extra_params: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.rel = rel
        self.header_name = header_name
        self.items_key = items_key
        self.extra_params = dict(extra_params or {})

    def first_request(self, base_url: str) -> Request:
        return Request(base_url, dict(self.extra_params))

    def next_request(
        self, page: Page, prev_request: Request
    ) -> Optional[Request]:
        links = parse_link_header(page.header(self.header_name))
        next_url = links.get(self.rel)
        if not next_url:
            return None
        return Request(next_url, {})

    def items(self, page: Page) -> List[Any]:
        return _extract_items(page.data, self.items_key)
