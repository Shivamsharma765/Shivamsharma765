"""Sync live GitHub telemetry, 26-week arcade level, streak table, and top 2 repos."""

from datetime import date
import html
import json
import os
import re
import textwrap
import urllib.request
from pathlib import Path

GRAPHQL_URL = "https://api.github.com/graphql"
ROOT_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT_DIR / "assets"
README_PATH = ROOT_DIR / "README.md"
STATS_SVG = ASSETS_DIR / "bento-stats.svg"
ARCADE_SVG = ASSETS_DIR / "arcade-cabinet.svg"
STREAK_SVG = ASSETS_DIR / "bento-streak.svg"
PROJECT_SVGS = [ASSETS_DIR / "project-1.svg", ASSETS_DIR / "project-2.svg"]
COLLAB_REPOS = [
    ("v1dwt", "AgentOS", ASSETS_DIR / "project-3.svg", 3),
    ("aceraspire5121-debug", "SevaSetu", ASSETS_DIR / "project-4.svg", 4),
]

LANG_LABELS = {
    "Jupyter Notebook": "Notebook",
    "TypeScript": "TS",
    "JavaScript": "JS",
}
LANG_COLORS = ["#FACC15", "#F97316", "#38BDF8", "#4ADE80"]

QUERY = """
query($login: String!) {
  user(login: $login) {
    pinnedItems(first: 2, types: REPOSITORY) {
      nodes {
        ... on Repository {
          name
          description
          stargazerCount
          primaryLanguage {
            name
          }
        }
      }
    }
    repositories(
      first: 100
      ownerAffiliations: OWNER
      isFork: false
      privacy: PUBLIC
      orderBy: {field: STARGAZERS, direction: DESC}
    ) {
      totalCount
      nodes {
        name
        description
        stargazerCount
        primaryLanguage {
          name
        }
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node {
              name
            }
          }
        }
      }
    }
    pullRequests {
      totalCount
    }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
  agentos: repository(owner: "v1dwt", name: "AgentOS") {
    stargazerCount
  }
  sevasetu: repository(owner: "aceraspire5121-debug", name: "SevaSetu") {
    stargazerCount
  }
}
"""


def format_short_date(iso_date: str, include_year: bool = False) -> str:
    """Format YYYY-MM-DD as 'Mon DD' or 'Mon ''YY'."""
    dt = date.fromisoformat(iso_date)
    return dt.strftime("%b '%y") if include_year else dt.strftime("%b %d")


def format_range(start_iso: str, end_iso: str) -> str:
    """Format a start/end ISO date pair compactly, disambiguating cross-year spans."""
    if start_iso == end_iso:
        return format_short_date(start_iso)
    cross_year = start_iso[:4] != end_iso[:4]
    return f"{format_short_date(start_iso, cross_year)} - {format_short_date(end_iso, cross_year)}"


def wrap_description(desc: str | None) -> tuple[str, str]:
    """Wrap repository description cleanly into two fixed-width SVG lines."""
    clean = (desc or "Explore source code and documentation on GitHub.").strip()
    lines = textwrap.wrap(clean, width=48)
    line1 = lines[0] if lines else ""
    line2 = lines[1] if len(lines) > 1 else ""
    if len(lines) > 2:
        line2 = line2[:45].rstrip() + "..."
    return html.escape(line1), html.escape(line2)


def compute_streak_stats(days: list[dict], total_contributions: int) -> dict[str, str]:
    """Compute current streak, longest streak, active days, and peak day."""
    if not days:
        return {
            "streak-total": f"{total_contributions:,}",
            "streak-total-range": "Last 365 Days",
            "streak-active-days": "0 Active Days",
            "streak-current": "0d",
            "streak-current-range": "No recent streak",
            "streak-longest": "0d",
            "streak-longest-range": "No streak yet",
            "streak-best-day": "Peak: 0",
        }

    best_len, best_start, best_end = 0, "", ""
    cur_len, cur_start = 0, ""
    for day in days:
        if day["contributionCount"] > 0:
            if cur_len == 0:
                cur_start = day["date"]
            cur_len += 1
            if cur_len >= best_len:
                best_len = cur_len
                best_start = cur_start
                best_end = day["date"]
        else:
            cur_len = 0

    anchor = len(days) - 1
    if days[anchor]["contributionCount"] == 0 and anchor >= 1 and days[anchor - 1]["contributionCount"] > 0:
        anchor -= 1

    active_len = 0
    active_end = days[anchor]["date"]
    active_start = active_end
    idx = anchor
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        active_len += 1
        active_start = days[idx]["date"]
        idx -= 1

    active_days = sum(1 for d in days if d["contributionCount"] > 0)
    peak_day = max(days, key=lambda d: d["contributionCount"])
    peak_count = peak_day["contributionCount"]
    unit = "commit" if peak_count == 1 else "commits"

    return {
        "streak-total": f"{total_contributions:,}",
        "streak-total-range": format_range(days[0]["date"], days[-1]["date"]),
        "streak-active-days": f"{active_days} Active Days",
        "streak-current": f"{active_len}d",
        "streak-current-range": format_range(active_start, active_end) if active_len > 0 else "No active streak",
        "streak-longest": f"{best_len}d",
        "streak-longest-range": format_range(best_start, best_end) if best_len > 0 else "No streak yet",
        "streak-best-day": f"Peak: {peak_count} {unit}",
    }


def compute_language_breakdown(repos: list[dict]) -> list[tuple[str, int, str]]:
    """Aggregate language byte counts across non-fork repos into up to 4 buckets."""
    totals: dict[str, int] = {}
    for repo in repos:
        for edge in (repo.get("languages") or {}).get("edges", []):
            name = edge["node"]["name"]
            totals[name] = totals.get(name, 0) + edge["size"]

    total_bytes = sum(totals.values())
    if total_bytes <= 0:
        return [("Python", 100, LANG_COLORS[0])]

    ordered = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    if len(ordered) > 4:
        top3 = ordered[:3]
        other_bytes = sum(sz for _, sz in ordered[3:])
        buckets = top3 + [("Other", other_bytes)]
    else:
        buckets = ordered

    result: list[tuple[str, int, str]] = []
    for idx, (name, size) in enumerate(buckets):
        pct = max(1, round((size / total_bytes) * 100))
        label = LANG_LABELS.get(name, name)
        result.append((label, pct, LANG_COLORS[idx % len(LANG_COLORS)]))
    return result


def select_featured_repos(username: str, pinned: list[dict], repos: list[dict]) -> list[dict]:
    """Select top 2 owned repos, preferring pinned items and excluding profile/AgentOS."""
    selected: list[dict] = []
    seen: set[str] = {username.lower(), "agentos"}

    for repo in pinned:
        name = repo.get("name", "")
        if name and name.lower() not in seen:
            selected.append(repo)
            seen.add(name.lower())

    candidates = [r for r in repos if r.get("name", "").lower() not in seen]
    candidates.sort(
        key=lambda r: (
            r.get("stargazerCount", 0),
            1 if (r.get("description") or "").strip() else 0,
            1 if r.get("primaryLanguage") else 0,
        ),
        reverse=True,
    )
    for repo in candidates:
        if len(selected) >= 2:
            break
        selected.append(repo)

    return selected[:2]


def fetch_github_data(username: str, token: str) -> dict:
    """Fetch 1-year contributions, weekly totals, streaks, languages, stars, PRs, and repos."""
    payload = json.dumps({"query": QUERY, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "github-profile-ui-sync",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    if "errors" in data:
        raise RuntimeError(f"GitHub GraphQL error: {data['errors']}")

    user = data["data"]["user"]
    repos = user["repositories"]
    nodes = repos["nodes"]
    pinned = [n for n in (user.get("pinnedItems") or {}).get("nodes", []) if n]
    stars = sum(node["stargazerCount"] for node in nodes)
    calendar = user["contributionsCollection"]["contributionCalendar"]
    commits = calendar["totalContributions"]
    prs = user["pullRequests"]["totalCount"]
    repo_count = repos["totalCount"]

    all_weeks = calendar["weeks"]
    all_days = [day for week in all_weeks for day in week["contributionDays"]]

    recent_weeks = all_weeks[-26:]
    weekly_totals = [
        sum(day["contributionCount"] for day in week["contributionDays"])
        for week in recent_weeks
    ]
    while len(weekly_totals) < 26:
        weekly_totals.insert(0, 0)

    return {
        "commits": commits,
        "stars": stars,
        "prs": prs,
        "repos": repo_count,
        "weekly_totals": weekly_totals,
        "streak": compute_streak_stats(all_days, commits),
        "languages": compute_language_breakdown(nodes),
        "top_repos": select_featured_repos(username, pinned, nodes),
        "collab_stars": {
            3: (data["data"].get("agentos") or {}).get("stargazerCount"),
            4: (data["data"].get("sevasetu") or {}).get("stargazerCount"),
        },
    }


def build_arcade_level_markup(weekly_totals: list[int]) -> str:
    """Render 26 contribution columns with gold coins marking the busiest weeks."""
    max_week = max(weekly_totals) if any(weekly_totals) else 1
    coin_threshold = max(1, int(max_week * 0.7))
    baseline_y = 354
    max_height = 108
    lines: list[str] = []

    for idx, total in enumerate(weekly_totals):
        x = 255 + idx * 15
        if total <= 0:
            lines.append(
                f'      <rect x="{x}" y="350" width="11" height="4" rx="1" fill="#1E293B" />'
            )
            continue

        height = max(24, int((total / max_week) * max_height))
        y = baseline_y - height
        lines.append(
            f'      <rect x="{x}" y="{y}" width="11" height="{height}" rx="1.5" fill="url(#pillarGrad)" />'
        )
        lines.append(
            f'      <rect x="{x}" y="{y}" width="11" height="4" rx="1" fill="#FDBA74" />'
        )
        if total >= coin_threshold:
            coin_y = y - 22
            delay = round((idx % 4) * 0.3, 1)
            lines.append("      <g>")
            lines.append(
                f'        <rect x="{x + 3}" y="{coin_y}" width="5" height="9" rx="2" fill="#FACC15" />'
            )
            lines.append(
                f'        <animateTransform attributeName="transform" type="translate" '
                f'values="0,0; 0,-5; 0,0" dur="1.4s" begin="{delay}s" repeatCount="indefinite" />'
            )
            lines.append("      </g>")

    return "\n".join(lines)


def update_element_text(content: str, elem_id: str, value: str, svg_path: Path) -> str:
    """Replace inner text of a <text> or <tspan> element matching id."""
    pattern = rf'(<(?:text|tspan)[^>]*\bid="{re.escape(elem_id)}"[^>]*>)([^<]*)(</(?:text|tspan)>)'
    updated, count = re.subn(pattern, rf"\g<1>{value}\g<3>", content, count=1)
    if count == 0:
        raise ValueError(f"Could not find element id='{elem_id}' in {svg_path}")
    return updated


def update_arcade_svg(data: dict) -> None:
    """Update SCORE and the 26-week level inside assets/arcade-cabinet.svg."""
    content = ARCADE_SVG.read_text(encoding="utf-8")
    content = update_element_text(content, "arcade-score", f"{data['commits']:,}", ARCADE_SVG)

    level_markup = build_arcade_level_markup(data["weekly_totals"])
    level_pattern = r'(<g\s+id="arcade-level">)([\s\S]*?)(</g>\s*\n\s*<!-- Animated 8-Bit Runner)'
    updated, count = re.subn(
        level_pattern,
        rf"\g<1>\n{level_markup}\n    \g<3>",
        content,
        count=1,
    )
    if count == 0:
        raise ValueError(f"Could not find <g id='arcade-level'> block in {ARCADE_SVG}")
    ARCADE_SVG.write_text(updated, encoding="utf-8")


def update_stats_svg(data: dict) -> None:
    """Update telemetry counters and language breakdown inside assets/bento-stats.svg."""
    content = STATS_SVG.read_text(encoding="utf-8")
    mapping = {
        "stat-commits": f"{data['commits']:,}",
        "stat-stars": f"{data['stars']:,}",
        "stat-prs": f"{data['prs']:,}",
        "stat-repos": f"{data['repos']:,}",
    }
    for elem_id, value in mapping.items():
        content = update_element_text(content, elem_id, value, STATS_SVG)

    langs = data["languages"]
    total_pct = sum(pct for _, pct, _ in langs) or 100
    bar_lines: list[str] = []
    legend_lines: list[str] = []
    cur_x = 24
    max_x = 416
    legend_step = 98

    for idx, (label, pct, color) in enumerate(langs):
        if idx == len(langs) - 1:
            seg_w = max(4, max_x - cur_x)
        else:
            seg_w = max(6, int((pct / total_pct) * 392) - 2)
        bar_lines.append(
            f'    <rect x="{cur_x}" y="176" width="{seg_w}" height="6" fill="{color}" />'
        )
        cur_x = min(max_x, cur_x + seg_w + 2)

        lx = 28 + idx * legend_step
        legend_lines.append(f'    <circle cx="{lx}" cy="197" r="3" fill="{color}" />')
        legend_lines.append(
            f'    <text x="{lx + 8}" y="200">{html.escape(label)} {pct}%</text>'
        )

    bar_pattern = r'(<g\s+id="lang-bar"[^>]*>)([\s\S]*?)(</g>)'
    content = re.sub(
        bar_pattern,
        r"\g<1>" + "\n" + "\n".join(bar_lines) + "\n  " + r"\g<3>",
        content,
        count=1,
    )

    legend_pattern = r'(<g\s+id="lang-legend"[^>]*>)([\s\S]*?)(</g>)'
    content = re.sub(
        legend_pattern,
        r"\g<1>" + "\n" + "\n".join(legend_lines) + "\n  " + r"\g<3>",
        content,
        count=1,
    )
    STATS_SVG.write_text(content, encoding="utf-8")


def update_streak_svg(streak_data: dict[str, str]) -> None:
    """Update streak counters and date ranges inside assets/bento-streak.svg."""
    content = STREAK_SVG.read_text(encoding="utf-8")
    for elem_id, value in streak_data.items():
        content = update_element_text(content, elem_id, html.escape(value), STREAK_SVG)
    STREAK_SVG.write_text(content, encoding="utf-8")


def update_project_svgs(username: str, top_repos: list[dict]) -> None:
    """Populate project-1.svg, project-2.svg, and matching README links."""
    readme = README_PATH.read_text(encoding="utf-8") if README_PATH.exists() else ""

    for idx, svg_path in enumerate(PROJECT_SVGS):
        if idx >= len(top_repos):
            continue
        repo = top_repos[idx]
        num = idx + 1
        raw_name = repo["name"]
        display_name = raw_name[:24] + ("..." if len(raw_name) > 24 else "")
        desc1, desc2 = wrap_description(repo.get("description"))
        lang = (repo.get("primaryLanguage") or {}).get("name") or "Code"

        content = svg_path.read_text(encoding="utf-8")
        content = update_element_text(content, f"proj-{num}-name", html.escape(display_name), svg_path)
        content = update_element_text(
            content, f"proj-{num}-stars", f"★ {repo['stargazerCount']}  ↗", svg_path
        )
        content = update_element_text(content, f"proj-{num}-desc-1", desc1, svg_path)
        content = update_element_text(content, f"proj-{num}-desc-2", desc2, svg_path)
        content = update_element_text(content, f"proj-{num}-lang", html.escape(lang), svg_path)
        svg_path.write_text(content, encoding="utf-8")

        if readme:
            link_pattern = rf'(<a\s+href=")[^"]*(">\s*<img\s+src="\./assets/project-{num}\.svg")'
            readme = re.sub(
                link_pattern,
                rf'\g<1>https://github.com/{username}/{raw_name}\g<2>',
                readme,
                count=1,
            )

    if readme:
        README_PATH.write_text(readme, encoding="utf-8")


def update_collab_svgs(collab_stars: dict[int, int | None]) -> None:
    """Sync live star counts for collaborator project cards (project-3/4.svg)."""
    for _, _, svg_path, num in COLLAB_REPOS:
        stars = collab_stars.get(num)
        if stars is None or not svg_path.exists():
            continue
        content = svg_path.read_text(encoding="utf-8")
        content = update_element_text(content, f"proj-{num}-stars", f"★ {stars}  ↗", svg_path)
        svg_path.write_text(content, encoding="utf-8")


def main() -> None:
    token = os.environ.get("GITHUB_TOKEN")
    username = os.environ.get("GITHUB_USERNAME") or os.environ.get("GITHUB_REPOSITORY_OWNER")
    if not token or not username:
        raise SystemExit("GITHUB_TOKEN and GITHUB_USERNAME environment variables are required.")

    data = fetch_github_data(username, token)
    update_stats_svg(data)
    update_arcade_svg(data)
    update_streak_svg(data["streak"])
    update_project_svgs(username, data["top_repos"])
    update_collab_svgs(data["collab_stars"])
    print(f"Synced arcade level, streak table, telemetry & projects for @{username}")


if __name__ == "__main__":
    main()
