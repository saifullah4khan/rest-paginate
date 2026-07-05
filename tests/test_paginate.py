"""Offline tests. No network: every transport is a fake that serves canned
pages keyed off the request, exactly as a real server would respond.
"""

import pytest

from rest_paginate import (
    CursorStrategy,
    LinkHeaderStrategy,
    OffsetStrategy,
    Page,
    PageNumberStrategy,
    iterate_pages,
    paginate,
)
from rest_paginate.paginator import PaginationError, Request
from rest_paginate.strategies import _extract_items, parse_link_header


# --------------------------------------------------------------------------
# Page number
# --------------------------------------------------------------------------
def test_page_number_walks_until_empty_page():
    pages = {
        1: [1, 2, 3],
        2: [4, 5, 6],
        3: [7],
        4: [],
    }

    def transport(req: Request) -> Page:
        return Page(data=pages[req.params["page"]])

    got = list(paginate(transport, PageNumberStrategy(), "http://x/items"))
    assert got == [1, 2, 3, 4, 5, 6, 7]


def test_page_number_stops_on_short_page_when_size_known():
    calls = []
    pages = {1: [1, 2, 3, 4, 5], 2: [6, 7]}

    def transport(req):
        calls.append(req.params["page"])
        return Page(data=pages[req.params["page"]])

    got = list(
        paginate(
            transport,
            PageNumberStrategy(page_size=5),
            "http://x/items",
        )
    )
    assert got == [1, 2, 3, 4, 5, 6, 7]
    # A short second page means we never ask for page 3.
    assert calls == [1, 2]


def test_page_number_nested_items_key_and_extra_params():
    def transport(req):
        assert req.params["api_key"] == "k"  # extra_params flow through
        page = req.params["page"]
        data = {"result": {"records": [page * 10]}} if page <= 2 else {"result": {"records": []}}
        return Page(data=data)

    strategy = PageNumberStrategy(
        items_key="result.records",
        extra_params={"api_key": "k"},
    )
    got = list(paginate(transport, strategy, "http://x/items"))
    assert got == [10, 20]


def test_max_items_stops_early():
    def transport(req):
        return Page(data=[1, 2, 3, 4, 5])  # would loop forever without a cap

    got = list(
        paginate(
            transport,
            PageNumberStrategy(),
            "http://x",
            max_items=3,
        )
    )
    assert got == [1, 2, 3]


def test_max_pages_caps_requests():
    seen = []

    def transport(req):
        seen.append(req.params["page"])
        return Page(data=[req.params["page"]])

    got = list(
        paginate(transport, PageNumberStrategy(), "http://x", max_pages=2)
    )
    assert got == [1, 2]
    assert seen == [1, 2]


# --------------------------------------------------------------------------
# Offset / limit
# --------------------------------------------------------------------------
def test_offset_advances_by_limit_and_stops_on_short_page():
    windows = {0: [1, 2], 2: [3, 4], 4: [5]}
    seen = []

    def transport(req):
        off = req.params["offset"]
        seen.append(off)
        return Page(data=windows[off])

    got = list(
        paginate(transport, OffsetStrategy(limit=2), "http://x/items")
    )
    assert got == [1, 2, 3, 4, 5]
    assert seen == [0, 2, 4]


def test_offset_requires_positive_limit():
    with pytest.raises(ValueError):
        OffsetStrategy(limit=0)


# --------------------------------------------------------------------------
# Cursor
# --------------------------------------------------------------------------
def test_cursor_chain_follows_body_cursor():
    responses = {
        None: {"items": [1, 2], "next_cursor": "c2"},
        "c2": {"items": [3, 4], "next_cursor": "c3"},
        "c3": {"items": [5], "next_cursor": None},
    }

    def transport(req):
        return Page(data=responses[req.params.get("cursor")])

    strategy = CursorStrategy(items_key="items")
    got = list(paginate(transport, strategy, "http://x/items"))
    assert got == [1, 2, 3, 4, 5]


def test_cursor_supports_dotted_cursor_key_and_initial_cursor():
    responses = {
        "start": {"items": [1], "paging": {"next": "n2"}},
        "n2": {"items": [2], "paging": {"next": ""}},
    }

    def transport(req):
        return Page(data=responses[req.params["cursor"]])

    strategy = CursorStrategy(
        items_key="items",
        cursor_key="paging.next",
        initial_cursor="start",
    )
    got = list(paginate(transport, strategy, "http://x/items"))
    assert got == [1, 2]


# --------------------------------------------------------------------------
# Link header
# --------------------------------------------------------------------------
def test_link_header_follows_next_until_absent():
    pages = {
        "http://x/items": Page(
            data=[1, 2],
            headers={"Link": '<http://x/items?page=2>; rel="next"'},
            url="http://x/items",
        ),
        "http://x/items?page=2": Page(
            data=[3, 4],
            headers={"link": '<http://x/items?page=3>; rel="next", <http://x/items?page=1>; rel="prev"'},
        ),
        "http://x/items?page=3": Page(data=[5], headers={}),
    }

    def transport(req):
        return pages[req.url]

    got = list(paginate(transport, LinkHeaderStrategy(), "http://x/items"))
    assert got == [1, 2, 3, 4, 5]


def test_parse_link_header_variants():
    assert parse_link_header(None) == {}
    assert parse_link_header("") == {}
    parsed = parse_link_header(
        '<https://a/2>; rel="next", <https://a/9>; rel="last"'
    )
    assert parsed == {"next": "https://a/2", "last": "https://a/9"}
    # Unquoted rel and extra whitespace still parse.
    assert parse_link_header("<https://a/2>; rel=next") == {"next": "https://a/2"}


# --------------------------------------------------------------------------
# Engine behaviour
# --------------------------------------------------------------------------
def test_iterate_pages_exposes_headers():
    def transport(req):
        page = req.params["page"]
        return Page(
            data=[page] if page < 3 else [],
            headers={"X-Total-Count": "2"},
        )

    totals = [
        p.header("x-total-count")
        for p in iterate_pages(transport, PageNumberStrategy(), "http://x")
    ]
    assert totals[0] == "2"


def test_infinite_loop_guard_raises():
    # A broken strategy that always asks for the same page.
    class Stuck(PageNumberStrategy):
        def next_request(self, page, prev_request):
            return prev_request  # identical request, forever

    def transport(req):
        return Page(data=[1])

    with pytest.raises(PaginationError):
        list(paginate(transport, Stuck(), "http://x"))


def test_extract_items_rejects_non_list():
    with pytest.raises(TypeError):
        _extract_items({"items": {"not": "a list"}}, "items")


def test_missing_items_key_yields_nothing():
    # Absent key resolves to None which the extractor treats as empty.
    assert _extract_items({"other": [1]}, "items") == []
