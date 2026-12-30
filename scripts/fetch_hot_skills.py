#!/usr/bin/env python3
"""24-hour radar that discovers and ranks the Top 10 hottest Muse / Agent Skills.

Multi-source resilient design (zero external dependencies, Python 3 stdlib only):
  1. skills.sh live global leaderboard + 24h/7d install velocity (no API key needed)
  2. skills.sh live Muse search feed (no API key needed)
  3. Curated Muse seed repositories on GitHub
  4. Optional GitHub Search API enrichment (gracefully skipped if unauthenticated IP is rate-limited)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT_DIR = Path(__file__).resolve().parent.parent
SOURCES_PATH = ROOT_DIR / "references" / "sources.json"
DATA_DIR = ROOT_DIR / "data"
DAILY_JSON_PATH = DATA_DIR / "daily-top10.json"
DAILY_MD_PATH = ROOT_DIR / "DAILY_TOP10.md"

USER_AGENT = "Mozilla/5.0 (compatible; muse-auto-skill/1.0; +https://github.com/MuYiOne/muse-auto-skill)"


def http_get_text(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 20) -> Optional[str]:
    hdrs = {"User-Agent": USER_AGENT}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception:
        return None


def github_request(url: str, timeout: int = 15, quiet: bool = True) -> Optional[Any]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token.strip()}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        if not quiet and e.code != 404:
            print(f"[warn] GitHub HTTP {e.code} on {url}", file=sys.stderr)
        return None
    except Exception:
        return None


def load_sources() -> Dict[str, Any]:
    if SOURCES_PATH.exists():
        return json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    return {"seed_repositories": [], "excluded_repositories": []}


def fetch_skills_sh_trending() -> List[Dict[str, Any]]:
    """Extract live trending skills + daily install velocity from skills.sh."""
    html = http_get_text("https://skills.sh/", timeout=20)
    if not html:
        return []

    # Next.js flight payload escapes quotes inside script string
    unescaped = html.replace('\\"', '"')
    idx = unescaped.find('"initialSkills":[')
    if idx == -1:
        return []

    arr_start = unescaped.find("[", idx)
    depth = 0
    arr_end = -1
    for i in range(arr_start, len(unescaped)):
        ch = unescaped[i]
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                arr_end = i + 1
                break
    if arr_end == -1:
        return []

    try:
        raw_items = json.loads(unescaped[arr_start:arr_end])
    except json.JSONDecodeError:
        return []

    results: List[Dict[str, Any]] = []
    for item in raw_items:
        source = str(item.get("source") or "").strip()
        skill_id = str(item.get("skillId") or item.get("name") or "").strip()
        if not source or "/" not in source or not skill_id:
            continue
        installs = int(item.get("installs") or 0)
        weekly = item.get("weeklyInstalls") or []
        daily_24h = int(weekly[-1]) if weekly else 0
        recent_7d = sum(int(x) for x in weekly[-7:]) if weekly else 0
        results.append({
            "repo": source,
            "skill_id": skill_id,
            "name": str(item.get("name") or skill_id),
            "url": f"https://github.com/{source}",
            "skills_sh_url": f"https://skills.sh/{source}/{skill_id}",
            "installs": installs,
            "daily_24h": daily_24h,
            "recent_7d": recent_7d,
            "is_official": bool(item.get("isOfficial")),
            "source_feed": "skills.sh/trending",
        })
    return results


def search_skills_sh(query: str, limit: int = 12) -> List[Dict[str, Any]]:
    """Real-time Algolia-backed search on skills.sh (no API key required)."""
    url = f"https://skills.sh/api/search?q={urllib.parse.quote(query)}&limit={limit}"
    body = http_get_text(url, timeout=15)
    if not body:
        return []
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return []

    out: List[Dict[str, Any]] = []
    for item in data.get("skills", []):
        source = str(item.get("source") or "").strip()
        skill_id = str(item.get("skillId") or item.get("name") or "").strip()
        if not source or "/" not in source or not skill_id:
            continue
        out.append({
            "repo": source,
            "skill_id": skill_id,
            "name": str(item.get("name") or skill_id),
            "url": f"https://github.com/{source}",
            "skills_sh_url": f"https://skills.sh/{source}/{skill_id}",
            "installs": int(item.get("installs") or 0),
            "daily_24h": 0,
            "recent_7d": 0,
            "is_official": False,
            "source_feed": f"skills.sh/search:{query}",
        })
    return out


def fetch_muse_seed_entries(seed_repos: List[str]) -> List[Dict[str, Any]]:
    entries: List[Dict[str, Any]] = []
    for repo in seed_repos:
        meta = github_request(f"https://api.github.com/repos/{repo}", timeout=12, quiet=True)
        if not meta or not meta.get("full_name"):
            continue
        stars = int(meta.get("stargazers_count") or 0)
        desc = (meta.get("description") or "").strip()
        is_muse = "muse" in repo.lower() or "muse" in desc.lower()
        if not is_muse:
            continue
        entries.append({
            "repo": meta["full_name"],
            "skill_id": "",
            "name": meta.get("name") or repo.split("/")[-1],
            "url": meta.get("html_url") or f"https://github.com/{repo}",
            "skills_sh_url": "",
            "installs": stars * 15,  # Normalized equivalent for ranking alongside installs
            "stars": stars,
            "daily_24h": max(100, stars // 2),
            "recent_7d": stars * 3,
            "description": desc,
            "is_official": False,
            "is_muse_native": True,
            "source_feed": "github/muse-seed",
        })
    return entries


def score_candidate(c: Dict[str, Any]) -> float:
    daily = int(c.get("daily_24h") or 0)
    recent_7d = int(c.get("recent_7d") or 0)
    installs = int(c.get("installs") or 0)

    # Strongly prioritize 24h & 7d velocity so the Top 10 reflects what is hot RIGHT NOW
    score = (
        math.log10(daily + 10) * 32.0
        + math.log10(recent_7d + 10) * 20.0
        + math.log10(installs + 10) * 14.0
    )
    text = f"{c.get('repo','')} {c.get('name','')} {c.get('description','')}".lower()
    if c.get("is_muse_native") or "muse" in text:
        score += 18.0
    if c.get("is_official"):
        score += 6.0
    return round(score, 2)


def enrich_descriptions(items: List[Dict[str, Any]]) -> None:
    """Enrich top 10 items with GitHub star counts & repo descriptions (lightweight, cached per repo)."""
    repo_cache: Dict[str, Optional[Dict[str, Any]]] = {}
    for item in items:
        repo = item["repo"]
        if repo not in repo_cache:
            repo_cache[repo] = github_request(f"https://api.github.com/repos/{repo}", timeout=10, quiet=True)
        meta = repo_cache[repo]
        if meta:
            item["stars"] = int(meta.get("stargazers_count") or item.get("stars") or 0)
            item["default_branch"] = str(meta.get("default_branch") or "main")
            item["pushed_at"] = str(meta.get("pushed_at") or "")
            if not item.get("description"):
                item["description"] = str(meta.get("description") or "").strip()
        item.setdefault("stars", 0)
        item.setdefault("default_branch", "main")
        if not item.get("description"):
            item["description"] = f"Trending Agent/Muse skill `{item['name']}` from `{repo}`."


def fetch_top_skills(limit: int = 10, max_per_repo: int = 1) -> Dict[str, Any]:
    sources = load_sources()
    excluded = {r.lower() for r in sources.get("excluded_repositories", [])}
    now = datetime.now(timezone.utc)

    raw_pool: List[Dict[str, Any]] = []
    trending = fetch_skills_sh_trending()
    raw_pool.extend(trending)

    # Also pull Muse-specific skills & viral workflow categories
    for q in ("muse", "video", "twitter", "self-improving"):
        raw_pool.extend(search_skills_sh(q, limit=8))

    raw_pool.extend(fetch_muse_seed_entries(sources.get("seed_repositories", [])))

    # Deduplicate by (repo, skill_id) keeping highest velocity entry
    dedup: Dict[str, Dict[str, Any]] = {}
    for item in raw_pool:
        repo = item["repo"]
        if repo.lower() in excluded:
            continue
        key = f"{repo.lower()}::{item.get('skill_id', '').lower()}"
        prev = dedup.get(key)
        if not prev or item.get("daily_24h", 0) > prev.get("daily_24h", 0) or item.get("installs", 0) > prev.get("installs", 0):
            dedup[key] = item

    # Rank by 24h momentum + Muse relevance
    ranked = list(dedup.values())
    for c in ranked:
        c["score"] = score_candidate(c)
    ranked.sort(key=lambda x: x["score"], reverse=True)

    # Pick diverse Top N (cap skills from the same repo so Top 10 covers diverse tools)
    selected: List[Dict[str, Any]] = []
    repo_counts: Dict[str, int] = {}

    # Reserve up to 2 Muse-native spots if available so the list stays directly tailored to Muse
    muse_native = [c for c in ranked if c.get("is_muse_native") or "muse" in f"{c['repo']} {c['name']}".lower()]
    for c in muse_native[:2]:
        rl = c["repo"].lower()
        if repo_counts.get(rl, 0) < max_per_repo and len(selected) < limit:
            selected.append(c)
            repo_counts[rl] = repo_counts.get(rl, 0) + 1

    for c in ranked:
        if len(selected) >= limit:
            break
        if c in selected:
            continue
        # Skip meta "find-skills" duplicates since muse-auto-skill already plays that role
        if c.get("skill_id", "").lower() == "find-skills":
            continue
        rl = c["repo"].lower()
        if repo_counts.get(rl, 0) >= max_per_repo:
            continue
        selected.append(c)
        repo_counts[rl] = repo_counts.get(rl, 0) + 1

    selected.sort(key=lambda x: x["score"], reverse=True)
    enrich_descriptions(selected)

    payload = {
        "generated_at": now.isoformat(),
        "date": now.strftime("%Y-%m-%d"),
        "total_candidates_scanned": len(dedup),
        "count": len(selected),
        "items": selected,
    }
    return payload


def render_markdown(payload: Dict[str, Any]) -> str:
    lines = [
        f"# Muse Daily Top {payload['count']} Skills Radar",
        "",
        f"> 更新时间（UTC）：`{payload['generated_at']}`  ",
        f"> 本次扫描全网候选 Skill 数：`{payload['total_candidates_scanned']}` ｜ 数据源：`skills.sh` 24h 实时热度 + GitHub Muse 精选源",
        "",
        "| # | Skill 名称 | 来源仓库 | 24h 热度 / 总安装 | GitHub Stars | 简介 | 一键安装命令 |",
        "|---:|---|---|---:|---:|---|---|",
    ]
    for idx, item in enumerate(payload["items"], start=1):
        repo = item["repo"]
        skill_id = item.get("skill_id") or ""
        name = item["name"]
        url = item.get("skills_sh_url") or item["url"]
        stars = f"⭐ {item['stars']}" if item.get("stars") else "-"
        daily = item.get("daily_24h") or 0
        total = item.get("installs") or 0
        heat = f"🔥 +{daily:,} / {total:,}" if daily > 0 else f"{total:,}"
        desc = str(item.get("description") or "").replace("|", "\\|").replace("\n", " ")
        if len(desc) > 85:
            desc = desc[:82] + "..."
        skill_flag = f" --skill {skill_id}" if skill_id else ""
        cmd = f"`python scripts/skill_manager.py install {repo}{skill_flag}`"
        lines.append(f"| {idx} | [**{name}**]({url}) | `{repo}` | {heat} | {stars} | {desc} | {cmd} |")

    lines.extend([
        "",
        "---",
        "由 **muse-auto-skill** 每 24 小时自动抓取更新。安装本 Skill 后，直接对 Muse 说「帮我同步今天最火的 10 个 Skill」即可自动安全体检并安装。",
        "",
    ])
    return "\n".join(lines)


def save_outputs(payload: Dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    DAILY_JSON_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    DAILY_MD_PATH.write_text(render_markdown(payload), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch daily Top 10 hottest Muse / Agent Skills.")
    parser.add_argument("--limit", type=int, default=10, help="Number of top skills to keep (default: 10)")
    parser.add_argument("--max-per-repo", type=int, default=1, help="Max skills from the same repo (default: 1)")
    parser.add_argument("--json", action="store_true", help="Print JSON output to stdout")
    args = parser.parse_args()

    payload = fetch_top_skills(limit=args.limit, max_per_repo=args.max_per_repo)
    save_outputs(payload)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"[ok] Saved Top {payload['count']} skills to {DAILY_JSON_PATH} and {DAILY_MD_PATH}")
        for idx, item in enumerate(payload["items"], start=1):
            daily = f"+{item['daily_24h']:,}/24h" if item.get("daily_24h") else f"{item.get('installs',0):,} installs"
            print(f"{idx:2d}. {item['name']} ({item['repo']}) [{daily}, ★{item.get('stars',0)}] - {item['description'][:68]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
