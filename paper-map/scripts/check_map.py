#!/usr/bin/env python3
"""Validate a local paper map, without network requests or semantic judgments."""
import argparse
from datetime import date
from graphlib import TopologicalSorter, CycleError
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import parse_qs, unquote, urlsplit


def require(condition, message):
    if not condition:
        raise ValueError(message)


def string(obj, key):
    value = obj[key]
    require(isinstance(value, str) and value.strip(), f"empty or invalid {key}")
    return value.strip()


def clean_url(url):
    parsed = urlsplit(url)
    host, path = (parsed.hostname or "").lower(), unquote(parsed.path).rstrip("/")
    require(parsed.scheme in ("http", "https") and "." in host and not re.search(r"\s",url),
            f"invalid URL {url}")
    require(host not in {"example.org", "example.com"}, "replace sample URL")
    if host in ("openreview.net", "www.openreview.net") and path in ("/forum", "/pdf"):
        ids = parse_qs(parsed.query).get("id", [])
        require(len(ids) == 1 and ids[0].strip(), f"missing or ambiguous OpenReview id: {url}")
        return "openreview:" + ids[0]
    if host in ("doi.org", "dx.doi.org"):
        prefix = "/10.48550/arxiv."
        if not path.casefold().startswith(prefix):
            return "doi:" + path.casefold()
        key = path[len(prefix):]
    elif host in ("arxiv.org", "www.arxiv.org", "export.arxiv.org"):
        key = re.sub(r"^/(pdf|abs|html)/", "", path)
    else:
        key = None
    if key is not None:
        return "arxiv:" + re.sub(r"(v\d+)?(\.pdf)?$", "", key.casefold())
    return host + path + ("?" + parsed.query if parsed.query else "")


def paper_keys(item):
    title = unicodedata.normalize("NFKC", string(item, "title")).casefold()
    require(any(c.isalnum() for c in title), "missing paper title")
    title = "".join(c for c in title if c.isalnum() or c in "+#")
    return "title:" + title, clean_url(string(item, "url"))


def compare(papers, other):
    """Report rows to investigate. Differences alone never prove an omission."""
    candidates = other["papers"] if isinstance(other, dict) else other
    require(isinstance(candidates, list) and candidates, "empty or invalid comparison list")
    # The main index has already passed duplicate checks.
    current = {key: p["id"] for p in papers for key in paper_keys(p)}
    reported = set()
    for row in candidates:
        keys = paper_keys(row)
        if keys in reported:
            continue
        reported.add(keys)
        by_title, by_url = (current.get(key) for key in keys)
        if by_title and by_title == by_url:
            continue
        if not by_title and not by_url:
            label = "UNMATCHED"
        else:
            label = f"VERIFY (title: {by_title or '-'}, URL: {by_url or '-'})"
        print(f"{label} {row['title']} | {row['url']}")
    print("Only the supplied lists were compared. Verify identities and scope against sources.")


def check(data):
    string(data, "scope")
    queries, papers, links, path = [data[k] for k in ("queries","papers","links","path")]
    require(all(type(values) is list for values in (queries,papers,links,path)), "expected arrays")
    require(queries and all(isinstance(q,str) and q.strip() for q in queries), "missing search queries")
    require(papers, "empty bibliography")
    years, seen, graph, edges = {}, {}, TopologicalSorter(), set()
    for item in papers:
        key = string(item, "id")
        require(key not in years, f"duplicate ID {key}")
        for field in ("branch","locator"):
            string(item,field)
        year = item["year"]
        require(type(year) is int and 1000 <= year <= date.today().year, f"invalid year {key}")
        years[key] = year
        for uid in paper_keys(item):
            require(uid not in seen, f"check possible duplicate: {key} and {seen.get(uid)}")
            seen[uid] = key
    for link in links:
        a, b, rel = [string(link,k) for k in ("from","to","relation")]
        require(a in years and b in years and a != b, f"broken link {a} -> {b}")
        require(rel in ("extends","contrast","context"), f"invalid relation {rel}")
        string(link,"evidence")
        require((a,b,rel) not in edges, "duplicate link")
        edges.add((a,b,rel))
        if rel=="extends":
            require(years[a] <= years[b], f"reversed chronology {a} -> {b}")
            graph.add(b,a)
    list(graph.static_order())
    require(path and len(path)==len(set(path)) and all(i in years for i in path), "broken reading path")
    print(f"OK: {len(years)} papers, {len(links)} links, {len(path)} reading steps. Check sources manually.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index",type=Path)
    parser.add_argument("--compare", type=Path, metavar="CANDIDATES.json",
                        help="flag candidate papers missing from the index or matching on one field only")
    args = parser.parse_args()
    try:
        data = json.loads(args.index.read_text(encoding="utf-8"))
        check(data)
        if args.compare:
            compare(data["papers"], json.loads(args.compare.read_text(encoding="utf-8")))
    except (OSError,ValueError,KeyError,TypeError,CycleError) as problem:
        parser.error(str(problem))
