"""rest_paginate: iterate every record from a paginated REST API.

Third-party REST APIs disagree on how they paginate: some use ``?page=2``,
some hand back an opaque ``next_cursor``, some only set an RFC 5988 ``Link``
header. This package hides that difference behind one iterator so calling code
can just loop over items.

The transport is injected, so this library never imports ``requests`` or
``httpx`` and stays trivially testable offline.
"""

from .paginator import Page, iterate_pages, paginate
from .strategies import (
    CursorStrategy,
    LinkHeaderStrategy,
    OffsetStrategy,
    PageNumberStrategy,
    PaginationStrategy,
)

__all__ = [
    "Page",
    "paginate",
    "iterate_pages",
    "PaginationStrategy",
    "PageNumberStrategy",
    "OffsetStrategy",
    "CursorStrategy",
    "LinkHeaderStrategy",
]

__version__ = "0.1.0"
