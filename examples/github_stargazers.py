"""Fetch every stargazer of a public GitHub repo with the Link-header strategy.

GitHub paginates with the RFC 5988 ``Link`` header, so ``LinkHeaderStrategy``
handles it with no page math on your side.

Run:
    pip install requests
    python examples/github_stargazers.py octocat Hello-World
"""

import sys

import requests

from rest_paginate import LinkHeaderStrategy, Page, paginate
from rest_paginate.paginator import Request


def make_transport(session: requests.Session):
    def transport(req: Request) -> Page:
        resp = session.get(req.url, params=req.params, timeout=30)
        resp.raise_for_status()
        return Page(data=resp.json(), headers=dict(resp.headers), url=resp.url)

    return transport


def main() -> None:
    owner, repo = (sys.argv[1], sys.argv[2]) if len(sys.argv) >= 3 else ("octocat", "Hello-World")
    session = requests.Session()
    session.headers["Accept"] = "application/vnd.github+json"

    url = f"https://api.github.com/repos/{owner}/{repo}/stargazers"
    strategy = LinkHeaderStrategy(extra_params={"per_page": 100})

    count = 0
    # max_pages is a safety net against a runaway loop on an API you don't own.
    for user in paginate(make_transport(session), strategy, url, max_pages=50):
        count += 1
        print(user["login"])
    print(f"\n{count} stargazers", file=sys.stderr)


if __name__ == "__main__":
    main()
