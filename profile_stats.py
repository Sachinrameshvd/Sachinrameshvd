#!/usr/bin/env python3
"""Generate themed GitHub analytics SVG cards from real GitHub GraphQL data.

Outputs (in ./generated/):
  stats.svg      contribution totals for the last year + repo/star/follower counts
  languages.svg  most-used languages across your public, non-fork repositories
  streak.svg     current streak, longest streak, all-time contributions
  activity.svg   daily contributions over the last 31 days

Standard library only. Needs GITHUB_TOKEN (the workflow's built-in token works) and USERNAME.
Run offline against a saved API response with:  profile_stats.py --fixture data.json
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import urllib.request
from html import escape
from pathlib import Path

OUT = Path("generated")
API = "https://api.github.com/graphql"

# Theme: midnight / electric blue / purple
BG, PANEL, STROKE = "#05070D", "#0B1020", "#1E2A44"
BLUE, DEEP, PURPLE, LILAC = "#00D4FF", "#2F7BFF", "#8B5CF6", "#A78BFA"
TEXT, MUTED, DIM = "#E6EDF7", "#8B9BB4", "#5E6E8A"
SANS = "'Segoe UI', Inter, 'Helvetica Neue', Helvetica, Arial, sans-serif"
MONO = "'JetBrains Mono', SFMono-Regular, Consolas, 'Liberation Mono', Menlo, monospace"

PROFILE_QUERY = """
query($login: String!) {
  user(login: $login) {
    createdAt
    followers { totalCount }
    repositories(ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC, first: 100) {
      totalCount
      nodes {
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
    contributionsCollection {
      contributionYears
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      totalPullRequestReviewContributions
      restrictedContributionsCount
      contributionCalendar { totalContributions }
    }
  }
}"""

YEAR_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar { weeks { contributionDays { date contributionCount } } }
    }
  }
}"""


# ---------------------------------------------------------------- data

def gql(token: str, query: str, variables: dict) -> dict:
    req = urllib.request.Request(
        API,
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {token}", "User-Agent": "profile-stats-action"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        payload = json.load(r)
    if payload.get("errors"):
        raise SystemExit(f"GraphQL error: {payload['errors']}")
    return payload["data"]


def fetch(token: str, login: str) -> dict:
    """Return {'profile': ..., 'days': [{date, contributionCount}, ...]} with every day since joining."""
    profile = gql(token, PROFILE_QUERY, {"login": login})["user"]
    days: list[dict] = []
    for year in sorted(profile["contributionsCollection"]["contributionYears"]):
        data = gql(token, YEAR_QUERY, {
            "login": login,
            "from": f"{year}-01-01T00:00:00Z",
            "to": f"{year}-12-31T23:59:59Z",
        })
        for week in data["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]:
            days.extend(week["contributionDays"])
    return {"profile": profile, "days": days}


def summarize(raw: dict, today: dt.date) -> dict:
    p = raw["profile"]
    cc = p["contributionsCollection"]
    days = sorted(
        {d["date"]: d["contributionCount"] for d in raw["days"] if d["date"] <= today.isoformat()}.items()
    )

    # streaks (today with zero contributions doesn't break the current streak yet)
    longest = run = 0
    longest_range = (None, None)
    run_start = None
    for date, count in days:
        if count > 0:
            run_start = run_start or date
            run += 1
            if run > longest:
                longest, longest_range = run, (run_start, date)
        else:
            run, run_start = 0, None
    current, cur_start, cur_end = 0, None, None
    idx = len(days) - 1
    if idx >= 0 and days[idx][1] == 0 and days[idx][0] == today.isoformat():
        idx -= 1
    while idx >= 0 and days[idx][1] > 0:
        current += 1
        cur_start = days[idx][0]
        cur_end = cur_end or days[idx][0]
        idx -= 1

    # languages by bytes across public, non-fork, owned repos
    langs: dict[str, dict] = {}
    for repo in p["repositories"]["nodes"]:
        for e in repo["languages"]["edges"]:
            l = langs.setdefault(e["node"]["name"], {"size": 0, "color": e["node"]["color"] or MUTED})
            l["size"] += e["size"]
    total_bytes = sum(l["size"] for l in langs.values()) or 1
    top = sorted(langs.items(), key=lambda kv: kv[1]["size"], reverse=True)[:6]

    return {
        "year_total": cc["contributionCalendar"]["totalContributions"],
        "commits": cc["totalCommitContributions"] + cc["restrictedContributionsCount"],
        "prs": cc["totalPullRequestContributions"],
        "issues": cc["totalIssueContributions"],
        "reviews": cc["totalPullRequestReviewContributions"],
        "repos": p["repositories"]["totalCount"],
        "stars": sum(r["stargazerCount"] for r in p["repositories"]["nodes"]),
        "followers": p["followers"]["totalCount"],
        "since": p["createdAt"][:4],
        "all_time": sum(c for _, c in days),
        "current": current, "current_range": (cur_start, cur_end),
        "longest": longest, "longest_range": longest_range,
        "languages": [(n, v["color"], v["size"] / total_bytes) for n, v in top],
        "last31": days[-31:],
    }


# ---------------------------------------------------------------- svg helpers

def fmt(n: int) -> str:
    return f"{n/1000:.1f}k" if n >= 10000 else f"{n:,}"


def fdate(s: str | None) -> str:
    if not s:
        return "—"
    return dt.date.fromisoformat(s).strftime("%b %-d, %Y")


def card(w: int, h: int, title: str, body: str, label: str) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{escape(label)}">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{PANEL}"/><stop offset="1" stop-color="{BG}"/></linearGradient>
    <linearGradient id="acc" x1="0" x2="1"><stop offset="0" stop-color="{BLUE}"/><stop offset="1" stop-color="{PURPLE}"/></linearGradient>
    <style>
      .in {{ animation: in .8s ease-out both; }}
      @keyframes in {{ from {{ opacity: 0; transform: translateY(6px); }} to {{ opacity: 1; transform: none; }} }}
      .grow {{ transform-box: fill-box; transform-origin: left; animation: grow 1.2s cubic-bezier(.2,.8,.2,1) both; }}
      @keyframes grow {{ from {{ transform: scaleX(0); }} to {{ transform: scaleX(1); }} }}
      .up {{ transform-box: fill-box; transform-origin: bottom; animation: up 1.2s cubic-bezier(.2,.8,.2,1) both; }}
      @keyframes up {{ from {{ transform: scaleY(0); }} to {{ transform: scaleY(1); }} }}
      .pulse {{ animation: pulse 2.6s ease-in-out infinite; }}
      @keyframes pulse {{ 0%,100% {{ opacity: .45; }} 50% {{ opacity: 1; }} }}
    </style>
  </defs>
  <rect x=".5" y=".5" width="{w-1}" height="{h-1}" rx="14" fill="url(#g)" stroke="{STROKE}"/>
  <rect x="24" y="22" width="8" height="8" rx="2" fill="{BLUE}" class="pulse"/>
  <text x="40" y="31" font-family="{MONO}" font-size="13" letter-spacing="1.5" fill="{MUTED}">{escape(title)}</text>
{body}
</svg>
"""


# ---------------------------------------------------------------- cards

def stats_svg(s: dict) -> str:
    rows = [
        ("Contributions (last year)", s["year_total"], BLUE),
        ("Commits", s["commits"], TEXT),
        ("Pull requests", s["prs"], TEXT),
        ("Issues", s["issues"], TEXT),
        ("Code reviews", s["reviews"], TEXT),
        ("Public repositories", s["repos"], TEXT),
        ("Stars earned", s["stars"], LILAC),
    ]
    body = []
    for i, (k, v, c) in enumerate(rows):
        y = 66 + i * 26
        body.append(
            f'  <g class="in" style="animation-delay:{.08*i:.2f}s">'
            f'<text x="24" y="{y}" font-family="{SANS}" font-size="14" fill="{MUTED}">{k}</text>'
            f'<text x="396" y="{y}" text-anchor="end" font-family="{MONO}" font-size="15" font-weight="700" fill="{c}">{fmt(v)}</text></g>'
        )
    body.append(f'  <text x="24" y="{66 + 7*26 + 2}" font-family="{MONO}" font-size="11" fill="{DIM}">on GitHub since {s["since"]} · {fmt(s["followers"])} followers</text>')
    return card(420, 270, "GITHUB STATS", "\n".join(body), "GitHub statistics")


def languages_svg(s: dict) -> str:
    langs = s["languages"]
    body = []
    if not langs:
        body.append(f'  <text x="24" y="80" font-family="{SANS}" font-size="14" fill="{MUTED}">No public language data yet.</text>')
    # stacked bar
    x = 24.0
    for i, (name, color, share) in enumerate(langs):
        w = 372 * share
        body.append(f'  <rect class="grow" style="animation-delay:{.1*i:.1f}s" x="{x:.1f}" y="52" width="{max(w, 1.5):.1f}" height="10" fill="{color}"/>')
        x += w
    body.insert(0, f'  <clipPath id="bar"><rect x="24" y="52" width="372" height="10" rx="5"/></clipPath>')
    body = [body[0], '  <g clip-path="url(#bar)">', *body[1:], '  </g>']
    for i, (name, color, share) in enumerate(langs):
        col, row = i % 2, i // 2
        x0, y0 = 24 + col * 196, 96 + row * 28
        body.append(
            f'  <g class="in" style="animation-delay:{.3+.08*i:.2f}s"><circle cx="{x0+5}" cy="{y0-4}" r="5" fill="{color}"/>'
            f'<text x="{x0+18}" y="{y0}" font-family="{SANS}" font-size="13" fill="{TEXT}">{escape(name)}</text>'
            f'<text x="{x0+180}" y="{y0}" text-anchor="end" font-family="{MONO}" font-size="12" fill="{MUTED}">{share*100:.1f}%</text></g>'
        )
    body.append(f'  <text x="24" y="{66 + 7*26 + 2}" font-family="{MONO}" font-size="11" fill="{DIM}">by code size · public, non-fork repositories</text>')
    return card(420, 270, "MOST-USED LANGUAGES", "\n".join(body), "Most used languages")


def streak_svg(s: dict) -> str:
    cols = [
        (fmt(s["all_time"]), "Total contributions", f'{s["since"]} – present', TEXT),
        (str(s["current"]), "Current streak", f'{fdate(s["current_range"][0])} – {fdate(s["current_range"][1])}' if s["current"] else "start one today", BLUE),
        (str(s["longest"]), "Longest streak", f'{fdate(s["longest_range"][0])} – {fdate(s["longest_range"][1])}' if s["longest"] else "—", LILAC),
    ]
    body = []
    for i, (num, label, sub, c) in enumerate(cols):
        cx = 140 + i * 280
        body.append(
            f'  <g class="in" style="animation-delay:{.12*i:.2f}s">'
            + (f'<circle cx="{cx}" cy="92" r="40" fill="none" stroke="{STROKE}" stroke-width="5"/>'
               f'<circle cx="{cx}" cy="92" r="40" fill="none" stroke="url(#acc)" stroke-width="5" stroke-linecap="round" stroke-dasharray="251" stroke-dashoffset="{251 - 251 * min(int(num) if num.isdigit() else 0, 30) / 30:.0f}" transform="rotate(-90 {cx} 92)"/>' if i else "")
            + f'<text x="{cx}" y="101" text-anchor="middle" font-family="{SANS}" font-size="26" font-weight="800" fill="{c}">{num}</text>'
            f'<text x="{cx}" y="160" text-anchor="middle" font-family="{SANS}" font-size="14" font-weight="600" fill="{TEXT}">{label}</text>'
            f'<text x="{cx}" y="180" text-anchor="middle" font-family="{MONO}" font-size="11" fill="{DIM}">{escape(sub)}</text></g>'
        )
    body.append(f'  <line x1="280" y1="56" x2="280" y2="180" stroke="{STROKE}"/><line x1="560" y1="56" x2="560" y2="180" stroke="{STROKE}"/>')
    return card(840, 200, "CONTRIBUTION STREAK", "\n".join(body), "Contribution streak")


def activity_svg(s: dict) -> str:
    days = s["last31"]
    W, H, L, R, T, B = 840, 240, 48, 24, 56, 196
    peak = max([c for _, c in days] + [1])
    n = max(len(days) - 1, 1)
    pts = [(L + (W - L - R) * i / n, B - (B - T) * c / peak) for i, (_, c) in enumerate(days)]
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = f"M{L},{B} L" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts) + f" L{W-R},{B} Z"
    grid = "".join(
        f'<line x1="{L}" y1="{B - (B-T)*k/4:.1f}" x2="{W-R}" y2="{B - (B-T)*k/4:.1f}" stroke="{STROKE}" stroke-dasharray="3 5"/>'
        f'<text x="{L-10}" y="{B - (B-T)*k/4 + 4:.1f}" text-anchor="end" font-family="{MONO}" font-size="10" fill="{DIM}">{round(peak*k/4)}</text>'
        for k in range(5)
    )
    labels = "".join(
        f'<text x="{pts[i][0]:.1f}" y="{B+20}" text-anchor="middle" font-family="{MONO}" font-size="10" fill="{DIM}">{dt.date.fromisoformat(days[i][0]).strftime("%b %-d")}</text>'
        for i in range(0, len(days), 5)
    ) if days else ""
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.6" fill="{LILAC}"/>' for x, y in pts)
    body = f"""  <defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{DEEP}" stop-opacity=".45"/><stop offset="1" stop-color="{DEEP}" stop-opacity="0"/></linearGradient></defs>
  {grid}
  <path class="up" d="{area}" fill="url(#area)"/>
  <polyline points="{line}" fill="none" stroke="{BLUE}" stroke-width="2.2" stroke-linejoin="round" stroke-dasharray="2000"><animate attributeName="stroke-dashoffset" from="2000" to="0" dur="1.8s" fill="freeze"/></polyline>
  <g class="in" style="animation-delay:1s">{dots}</g>
  {labels}
  <text x="{W-24}" y="31" text-anchor="end" font-family="{MONO}" font-size="11" fill="{DIM}">last 31 days · {sum(c for _, c in days)} contributions</text>"""
    return card(W, H, "CONTRIBUTION ACTIVITY", body, "Contribution activity, last 31 days")


# ---------------------------------------------------------------- main

def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--fixture":
        raw = json.loads(Path(sys.argv[2]).read_text())
    else:
        token, login = os.environ.get("GITHUB_TOKEN"), os.environ.get("USERNAME")
        if not token or not login:
            raise SystemExit("Set GITHUB_TOKEN and USERNAME.")
        raw = fetch(token, login)
    s = summarize(raw, dt.datetime.now(dt.timezone.utc).date())
    OUT.mkdir(exist_ok=True)
    for name, svg in {
        "stats.svg": stats_svg(s),
        "languages.svg": languages_svg(s),
        "streak.svg": streak_svg(s),
        "activity.svg": activity_svg(s),
    }.items():
        (OUT / name).write_text(svg, encoding="utf-8")
        print("wrote", OUT / name)


if __name__ == "__main__":
    main()
