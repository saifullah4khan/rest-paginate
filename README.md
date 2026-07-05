# rest-paginate

One iterator over any paginated REST API, whether it uses page numbers, offsets, opaque cursors, or a `Link` header.

## The problem

Every third-party REST API paginates, and almost none of them agree on how. One uses `?page=2`, the next uses `?offset=50&limit=50`, a third hands back an opaque `next_cursor` buried in the body, and GitHub only tells you where the next page is through an RFC 5988 `Link` header. So the same "just give me all the records" loop gets rewritten, slightly differently and slightly wrong, in every integration. This library writes that loop once and lets you pick the strategy per API.

## Quickstart

```bash
pip install rest-paginate
```

You supply a tiny transport that adapts your HTTP client of choice into a `Page`. Nothing in this library imports `requests` or `httpx`, so it works with whatever you already use.

```python
import requests
from rest_paginate import LinkHeaderStrategy, Page, paginate
from rest_paginate.paginator import Request

session = requests.Session()

def transport(req: Request) -> Page:
    resp = session.get(req.url, params=req.params, timeout=30)
    resp.raise_for_status()
    return Page(data=resp.json(), headers=dict(resp.headers), url=resp.url)

url = "https://api.github.com/repos/octocat/Hello-World/stargazers"
for user in paginate(transport, LinkHeaderStrategy(), url, max_pages=50):
    print(user["login"])
```

Switching to a cursor API is a one-line change to the strategy:

```python
from rest_paginate import CursorStrategy

strategy = CursorStrategy(items_key="data", cursor_key="next_cursor")
for record in paginate(transport, strategy, "https://api.example.com/v1/contacts"):
    ...
```

## Design decisions

**The transport is injected, not built in.** The engine calls a plain `transport(request) -> Page` callable that you write. That keeps the package dependency-free, lets it work with sync or session-based clients, and makes every test run offline against a fake transport instead of a live server. It also means auth, timeouts, and retries stay under your control where they belong.

**Strategy is separate from the engine.** The loop that fetches pages and yields items never changes. What changes between APIs is three small questions: what is the first request, what is the next request, and where are the items. Each strategy answers exactly those, so supporting a new API shape means writing a short class, not forking the loop.

**Stop conditions are explicit per strategy.** Cursor and `Link` APIs tell you when to stop, so those strategies stop when the signal disappears. Page-number and offset APIs usually do not, so those stop on an empty page or, when the page size is known, on a short page. This mirrors how each style actually behaves in the wild rather than assuming a `total` field that many APIs do not send.

**There is a hard guard against infinite loops.** If a misconfigured strategy ever returns the same request twice in a row, the engine raises `PaginationError` instead of hammering the API forever. For any API you do not control, `max_pages` gives you a second, absolute ceiling.

**Items are pulled with a flexible selector.** `items_key` accepts `None` (the body is already a list), a top-level key, a dotted path like `"result.records"`, or a callable for anything stranger. Cursor lookups use the same selector, so a cursor nested at `paging.next` needs no custom code.

**Two entry points.** `paginate` flattens everything into a flat stream of items, which is what most callers want. `iterate_pages` yields whole `Page` objects when you need response headers, for example to read an `X-Total-Count`.

## Configuration

Common options across strategies:

| Option | Applies to | Default | What it does |
| --- | --- | --- | --- |
| `items_key` | all | `None` | Where the item list lives: `None`, a key, a dotted path, or a callable |
| `extra_params` | all | `{}` | Constant query params merged into requests (filters, query-string auth) |
| `page_param` / `size_param` | `PageNumberStrategy` | `page` / `per_page` | Query param names for the page index and page size |
| `page_size` | `PageNumberStrategy` | `None` | Enables the short-page stop; also sent as the size param |
| `start_page` | `PageNumberStrategy` | `1` | First page index |
| `limit` | `OffsetStrategy` | required | Page size; the offset advances by this each request |
| `offset_param` / `limit_param` | `OffsetStrategy` | `offset` / `limit` | Query param names |
| `cursor_key` | `CursorStrategy` | `next_cursor` | Where the next cursor lives in the body (selector) |
| `cursor_param` | `CursorStrategy` | `cursor` | Query param name that carries the cursor |
| `initial_cursor` | `CursorStrategy` | `None` | Starting cursor when the API requires one |
| `rel` / `header_name` | `LinkHeaderStrategy` | `next` / `Link` | Which link relation to follow and which header holds it |

Caps passed to `paginate` / `iterate_pages`:

| Option | Default | What it does |
| --- | --- | --- |
| `max_pages` | `None` | Stop after this many requests |
| `max_items` | `None` | Stop after yielding this many items (`paginate` only) |

## Testing

The whole suite runs offline. Each test wires up a fake transport that serves canned pages keyed off the request, which is exactly the contract a real server follows, so the strategies are exercised end to end without a network.

```bash
pip install -e ".[dev]"
pytest
```

## License

MIT. See [LICENSE](LICENSE).
