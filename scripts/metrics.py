"""Build public statistics with Python 3.10+ and an authenticated GitHub CLI.

Run python scripts/metrics.py NightMean from the repository root to regenerate
assets/metrics locally. The Refresh profile metrics workflow runs daily and can
be dispatched manually. It publishes only changed SVGs after a successful run.
"""

import argparse
import json
import re
import subprocess
from collections import Counter
from html import escape
from pathlib import Path
from xml.etree import ElementTree

OUTPUT = Path(__file__).resolve().parents[1] / "assets" / "metrics"
QUERY = """
query($owner: String!, $cursor: String) {
  user(login: $owner) {
    repositories(first: 50, after: $cursor, ownerAffiliations: OWNER,
                 privacy: PUBLIC, isFork: false, orderBy: {field: NAME, direction: ASC}) {
      pageInfo { hasNextPage endCursor }
      nodes {
        stargazerCount forkCount watchers { totalCount } releases { totalCount }
        openIssues: issues(states: OPEN) { totalCount }
        closedIssues: issues(states: CLOSED) { totalCount }
        openPRs: pullRequests(states: OPEN) { totalCount }
        mergedPRs: pullRequests(states: MERGED) { totalCount }
        closedPRs: pullRequests(states: CLOSED) { totalCount }
        languages(first: 100) { totalSize edges { size node { name color } } }
      }
    }
  }
}
"""
# Stroke paths in a 16 by 16 square.
ICONS = {
    "Repositories": "M2 13V3Q2 1.5 4 1.5H13V14H11M13 11H4Q1 11 3 14H4M6 11V15L7.5 14 9 15V11",
    "Stars": "M8 1 10.1 5.3 15 6 11.5 9.5 12.3 14.5 8 12.1 3.7 14.5 4.5 9.5 1 6 5.9 5.3Z",
    "Forks": "M4 5V6Q4 8 8 8T12 6V5M8 8V11M4 5a2 2 0 1 0 0-4 2 2 0 1 0 0 4"
             "M12 5a2 2 0 1 0 0-4 2 2 0 1 0 0 4M8 15a2 2 0 1 0 0-4 2 2 0 1 0 0 4",
    "Releases": "M2 2H8L15 9 9 15 2 8ZM5.3 5.3h.3",
    "Watchers": "M1 8Q8-3 15 8 8 19 1 8ZM10.4 8a2.4 2.4 0 1 1-4.8 0 2.4 2.4 0 1 1 4.8 0",
}
STYLE = """<style>
text { font: 14px "Segoe UI",sans-serif; fill: #3d444d }
.strong,.heading { font-weight: 600; fill: #1f2328 }
.heading { font-size: 16px; fill: #0969da }
.small { font-size: 13px }
path { stroke: #0969da; fill: none; stroke-width: 1.35; stroke-linejoin: round; stroke-linecap: round }
@media (prefers-color-scheme: dark) {
  text { fill: #c9d1d9 }
  .strong { fill: #e6edf3 }
  .heading { fill: #67b1ff }
  path { stroke: #67b1ff }
}
</style>"""


def repositories(owner: str):
    variables = {"owner": owner}
    while True:
        response = subprocess.run(
            ["gh", "api", "graphql", "--input", "-"], timeout=45, check=True,
            input=json.dumps({"query": QUERY, "variables": variables}).encode(),
            stdout=subprocess.PIPE,
        )
        result = json.loads(response.stdout)
        if result.get("errors"):
            raise ValueError("Incomplete GraphQL response")
        page = result["data"]["user"]["repositories"]
        yield from page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            return
        cursor = page["pageInfo"]["endCursor"]
        if not cursor or cursor == variables.get("cursor"):
            raise ValueError("Invalid repository cursor")
        variables["cursor"] = cursor


def label(x, y, value, style="", align="start"):
    return f'<text x="{x}" y="{y}" class="{style}" text-anchor="{align}">{escape(str(value))}</text>'


def chart(title, width, height, body):
    svg = "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f"<title>{title}</title>", STYLE, label(1, 21, title, "heading"), *body, "</svg>", "",
    ])
    ElementTree.fromstring(svg)
    return svg


def dot(x, y, color):
    return f'<circle cx="{x}" cy="{y}" r="4.5" fill="{color}"/>'


def bar(width, items):
    total = sum(value for _, value, _ in items)
    if not total:
        return ""
    parts = [f'<clipPath id="bar"><rect y="38" width="{width}" height="9" rx="4.5"/></clipPath>',
             '<g clip-path="url(#bar)">']
    x = 0
    for _, value, color in items:
        size = width * value / total
        parts.append(f'<rect x="{x:.2f}" y="38" width="{size:.2f}" height="9" fill="{color}"/>')
        x += size
    return "".join(parts) + "</g>"


def stats(counts, narrow):
    body = []
    for i, (name, path) in enumerate(ICONS.items()):
        y = 46 + i * (39 if narrow else 25)
        body += [f'<path transform="translate(1 {y-12})" d="{path}"/>',
                 label(22, y, name, "small" if narrow else ""),
                 label(22 if narrow else 166, y + 16 if narrow else y, counts[name],
                       "strong", "start" if narrow else "end")]
    return chart("GitHub Stats", 112 if narrow else 168, 226 if narrow else 155, body)


def languages(repos):
    sizes = Counter()
    colors = {}
    for repo in repos:
        data = repo["languages"]
        if sum(edge["size"] for edge in data["edges"]) != data["totalSize"]:
            raise ValueError("Language breakdown is incomplete")
        for edge in data["edges"]:
            name = edge["node"]["name"]
            if name == "CSS":
                continue
            sizes[name] += edge["size"]
            color = edge["node"]["color"] or "#8b949e"
            if not re.fullmatch(r"#[a-fA-F0-9]{6}", color):
                raise ValueError("Invalid language color")
            colors[name] = color
    top = sorted(sizes, key=lambda n: (-sizes[n], n))[:5]
    items = [(name, sizes[name], colors[name]) for name in top]
    other = sizes.total() - sum(sizes[n] for n in top)
    if other:
        items.append(("Other", other, "#8b949e"))
    return items


def language_chart(items, narrow):
    width = 180 if narrow else 518
    body = [bar(width, items)]
    total = sum(value for _, value, _ in items)
    if not total:
        raise ValueError("No language data available")
    for i, (name, value, color) in enumerate(items):
        x = 0 if narrow else 270 * (i % 2)
        y = 76 + (i * 27 if narrow else i // 2 * 33)
        body += [dot(x + 6, y - 4.5, color), label(x + 17, y, name, "small strong"),
                 label(x + (178 if narrow else 246), y, f"{value / total:.1%}", "small", "end")]
    return chart("Languages", width, 226 if narrow else 155, body)


def status(title, items):
    body = [bar(336, items)]
    for x, (name, count, color) in zip([1, 106, 224], items):
        body += [dot(x + 5, 68, color), label(x + 16, 73, f"{count} {name}", "small")]
    return chart(title, 336, 82, body)


def render(repos):
    if not repos:
        raise ValueError("Expected public repositories")

    def count(key):
        return sum(repo[key]["totalCount"] for repo in repos)

    counts = {"Repositories": len(repos), "Stars": sum(r["stargazerCount"] for r in repos),
              "Forks": sum(r["forkCount"] for r in repos), "Releases": count("releases"),
              "Watchers": count("watchers")}
    items = languages(repos)
    return {
        "stats": stats(counts, False),
        "stats-small": stats(counts, True),
        "languages": language_chart(items, False),
        "languages-small": language_chart(items, True),
        "issues": status("Issues", [("open", count("openIssues"), "#3fb950"),
                                    ("closed", count("closedIssues"), "#bc8cff")]),
        "pull-requests": status("Pull requests", [("open", count("openPRs"), "#3fb950"),
                                                ("merged", count("mergedPRs"), "#bc8cff"),
                                                ("closed", count("closedPRs"), "#f85149")]),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version="%(prog)s 1.0.0")
    parser.add_argument("owner", help="GitHub user whose public, non-fork repositories to count")
    args = parser.parse_args()
    charts = render(list(repositories(args.owner)))
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for name, svg in charts.items():
        (OUTPUT / f"{name}.svg").write_text(svg, encoding="utf-8", newline="\n")
    print(f"Rendered {len(charts)} charts for {args.owner}")
