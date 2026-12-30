#!/usr/bin/env python3
"""Unified CLI for muse-auto-skill: 24h Top 10 radar, on-demand search, security audit, and auto-install.

Zero external dependencies (Python 3 standard library only).
Works cleanly even without GITHUB_TOKEN or git installed.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent
DATA_DIR = ROOT_DIR / "data"
DAILY_JSON_PATH = DATA_DIR / "daily-top10.json"
INSTALLED_JSON_PATH = DATA_DIR / "installed.json"
SOURCES_PATH = ROOT_DIR / "references" / "sources.json"

sys.path.insert(0, str(SCRIPT_DIR))
import fetch_hot_skills  # noqa: E402
import security_audit  # noqa: E402

USER_AGENT = "Mozilla/5.0 (compatible; muse-auto-skill/1.0)"


def resolve_target_dirs(scope: str, custom_target: Optional[str]) -> List[Path]:
    if custom_target:
        return [Path(custom_target).expanduser().resolve()]
    home = Path.home()
    mapping = {
        "muse": [home / ".config" / "muse" / "skills"],
        "agents": [home / ".agents" / "skills"],
        "claude": [home / ".claude" / "skills"],
        "all": [
            home / ".config" / "muse" / "skills",
            home / ".agents" / "skills",
        ],
    }
    return mapping.get(scope, mapping["muse"])


def load_installed() -> Dict[str, Any]:
    if INSTALLED_JSON_PATH.exists():
        try:
            return json.loads(INSTALLED_JSON_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"skills": {}}


def save_installed(record: Dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    INSTALLED_JSON_PATH.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


def normalize_repo(spec: str) -> str:
    spec = spec.strip()
    m = re.match(r"https?://github\.com/([^/]+/[^/]+?)(?:\.git|/|$)", spec)
    if m:
        return m.group(1)
    if spec.endswith(".git"):
        spec = spec[:-4]
    return spec.strip("/")


def download_repo_zip(repo: str, branch: Optional[str] = None) -> Tuple[Path, str]:
    """Download GitHub repository archive to a temporary directory without needing git."""
    repo = normalize_repo(repo)
    branches = [branch] if branch else []
    if not branches:
        meta = fetch_hot_skills.github_request(f"https://api.github.com/repos/{repo}", timeout=12, quiet=True)
        if meta and meta.get("default_branch"):
            branches.append(str(meta["default_branch"]))
        for fallback in ("main", "master"):
            if fallback not in branches:
                branches.append(fallback)

    headers = {"User-Agent": USER_AGENT}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token.strip()}"

    last_err: Optional[Exception] = None
    for br in branches:
        url = f"https://codeload.github.com/{repo}/zip/refs/heads/{urllib.parse.quote(br)}"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
            tmp_dir = Path(tempfile.mkdtemp(prefix="muse_skill_"))
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                zf.extractall(tmp_dir)
            roots = [p for p in tmp_dir.iterdir() if p.is_dir()]
            if not roots:
                shutil.rmtree(tmp_dir, ignore_errors=True)
                raise RuntimeError("Empty archive extracted.")
            return roots[0], br
        except Exception as e:
            last_err = e
            continue

    raise RuntimeError(f"Failed to download {repo}: {last_err}")


def discover_skill_dirs(repo_root: Path) -> List[Tuple[str, Path]]:
    """Find every directory containing a SKILL.md inside an extracted repo."""
    found: List[Tuple[str, Path]] = []
    for skill_md in sorted(repo_root.rglob("SKILL.md")):
        if any(part.startswith(".git") or part == "node_modules" for part in skill_md.parts):
            continue
        skill_dir = skill_md.parent
        rel = "." if skill_dir == repo_root else str(skill_dir.relative_to(repo_root)).replace("\\", "/")
        found.append((rel, skill_dir))
    return found


def parse_skill_frontmatter(skill_md: Path) -> Dict[str, str]:
    text = skill_md.read_text(encoding="utf-8", errors="ignore")
    meta: Dict[str, str] = {}
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            fm = parts[1]
            for key in ("name", "description"):
                m = re.search(rf"^{key}:\s*(.+)$", fm, re.M)
                if m:
                    meta[key] = m.group(1).strip().strip('"').strip("'")
    return meta


def safe_folder_name(raw: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", raw.strip()).strip("-.")
    return cleaned.lower() or "muse-skill"


def expand_query_terms(query: str) -> List[str]:
    terms = [query.strip()]
    if SOURCES_PATH.exists():
        cfg = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
        aliases = cfg.get("keyword_aliases", {})
        for zh_key, en_list in aliases.items():
            if zh_key in query:
                terms.extend(en_list[:4])
    seen = set()
    out = []
    for t in terms:
        tl = t.lower()
        if tl and tl not in seen:
            seen.add(tl)
            out.append(t)
    return out


def cmd_radar(args: argparse.Namespace) -> int:
    payload = fetch_hot_skills.fetch_top_skills(limit=args.limit)
    fetch_hot_skills.save_outputs(payload)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    print(f"=== Muse 全网最火 Top {payload['count']} Skills ({payload['date']}) ===")
    for idx, item in enumerate(payload["items"], start=1):
        heat = f"+{item['daily_24h']:,}/24h" if item.get("daily_24h") else f"{item.get('installs',0):,} installs"
        skill_flag = f" --skill {item['skill_id']}" if item.get("skill_id") else ""
        print(f"{idx:2d}. {item['name']} ({item['repo']})  [{heat}, ★{item.get('stars',0)}]")
        print(f"    {item.get('description','')[:100]}")
        print(f"    安装: python scripts/skill_manager.py install {item['repo']}{skill_flag}")
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    query = args.query.strip()
    expanded = expand_query_terms(query)
    results: Dict[str, Dict[str, Any]] = {}

    # 1. Instant real-time search via skills.sh Algolia API (no rate limit / no API key!)
    en_terms = [t for t in expanded if re.search(r"[a-zA-Z0-9]", t)]
    search_queries = en_terms[:3] if en_terms else [query]
    for sq in search_queries:
        hits = fetch_hot_skills.search_skills_sh(sq, limit=args.limit)
        for h in hits:
            key = f"{h['repo'].lower()}::{h['skill_id'].lower()}"
            if key not in results or h["installs"] > results[key]["installs"]:
                results[key] = {
                    "repo": h["repo"],
                    "skill_id": h["skill_id"],
                    "name": h["name"],
                    "installs": h["installs"],
                    "url": h["skills_sh_url"],
                    "source": "skills.sh",
                }

    # 2. Also match local Top 10 cache
    if DAILY_JSON_PATH.exists():
        try:
            cache = json.loads(DAILY_JSON_PATH.read_text(encoding="utf-8"))
            for item in cache.get("items", []):
                hay = f"{item.get('repo','')} {item.get('name','')} {item.get('description','')}".lower()
                if any(t.lower() in hay for t in expanded):
                    key = f"{item['repo'].lower()}::{item.get('skill_id','').lower()}"
                    if key not in results:
                        results[key] = {
                            "repo": item["repo"],
                            "skill_id": item.get("skill_id", ""),
                            "name": item.get("name", item["repo"].split("/")[-1]),
                            "installs": int(item.get("installs") or 0),
                            "url": item.get("skills_sh_url") or item.get("url", ""),
                            "source": "daily-top10-cache",
                        }
        except Exception:
            pass

    ranked = sorted(results.values(), key=lambda x: x["installs"], reverse=True)[:args.limit]
    if args.json:
        print(json.dumps({"query": query, "expanded_terms": expanded, "results": ranked}, ensure_ascii=False, indent=2))
        return 0

    if not ranked:
        print(f"未找到与「{query}」直接匹配的开源 Skill。建议换一个英文关键词重试。")
        return 0

    print(f"搜索「{query}」(扩展词: {', '.join(expanded[:5])}) 找到 {len(ranked)} 个可用 Skill：")
    for idx, r in enumerate(ranked, start=1):
        sf = f" --skill {r['skill_id']}" if r.get("skill_id") else ""
        print(f"{idx:2d}. {r['name']}  ({r['repo']})  安装量: {r['installs']:,}  [{r['source']}]")
        print(f"    体检: python scripts/skill_manager.py inspect {r['repo']}{sf}")
        print(f"    安装: python scripts/skill_manager.py install {r['repo']}{sf}")
    return 0


def _select_skill_dirs(
    skill_dirs: List[Tuple[str, Path]],
    skill_filter: Optional[str],
    max_per_repo: int,
) -> List[Tuple[str, Path]]:
    if not skill_dirs:
        return []
    if skill_filter:
        sf = skill_filter.strip().lower()
        exact = []
        fuzzy = []
        for rel, path in skill_dirs:
            fm_name = parse_skill_frontmatter(path / "SKILL.md").get("name", "").lower()
            if sf in (rel.lower(), path.name.lower(), fm_name):
                exact.append((rel, path))
            elif sf in rel.lower() or sf in fm_name:
                fuzzy.append((rel, path))
        return (exact or fuzzy)[:max_per_repo]
    return skill_dirs[:max_per_repo]


def cmd_inspect(args: argparse.Namespace) -> int:
    repo = normalize_repo(args.repo)
    repo_root, branch = download_repo_zip(repo, args.branch)
    tmp_parent = repo_root.parent
    try:
        skill_dirs = discover_skill_dirs(repo_root)
        selected = _select_skill_dirs(skill_dirs, args.skill, max_per_repo=20)
        if not selected:
            report = security_audit.audit_directory(repo_root)
            out = {
                "repo": repo,
                "branch": branch,
                "has_skill_md": False,
                "skills": [],
                "audit": report.to_dict(),
            }
        else:
            skills_info = []
            overall_levels = set()
            all_findings = []
            total_scanned = 0
            for rel, sdir in selected:
                fm = parse_skill_frontmatter(sdir / "SKILL.md")
                rep = security_audit.audit_directory(sdir)
                overall_levels.add(rep.risk_level)
                total_scanned += rep.scanned_files
                all_findings.extend(rep.findings)
                skills_info.append({
                    "path": rel,
                    "name": fm.get("name") or (repo.split("/")[-1] if rel == "." else sdir.name),
                    "description": fm.get("description", ""),
                    "risk_level": rep.risk_level,
                    "findings_count": len(rep.findings),
                })
            overall = "BLOCKED" if "BLOCKED" in overall_levels else ("REVIEW" if "REVIEW" in overall_levels else "SAFE")
            out = {
                "repo": repo,
                "branch": branch,
                "has_skill_md": True,
                "skill_count": len(skill_dirs),
                "skills": skills_info,
                "audit": {
                    "risk_level": overall,
                    "scanned_files": total_scanned,
                    "findings": [
                        {"level": f.level, "file": f.file, "rule": f.rule, "snippet": f.snippet}
                        for f in all_findings[:20]
                    ],
                },
            }

        if args.json:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        else:
            print(f"=== 安全体检报告：{repo} (branch: {branch}) ===")
            print(f"标准 SKILL.md：{'是' if out['has_skill_md'] else '否'} | 综合风险评级：{out['audit']['risk_level']}")
            if out["skills"]:
                print(f"包含 Skill（展示 {len(out['skills'])} / 共 {out.get('skill_count', len(out['skills']))} 个）：")
                for s in out["skills"][:10]:
                    print(f"  - {s['name']} [{s['path']}] -> {s['risk_level']}")
            if out["audit"]["findings"]:
                print("风险项明细：")
                for f in out["audit"]["findings"][:10]:
                    print(f"  [{f['level']}] {f['file']} : {f['rule']} ({f['snippet']})")
        return 0
    finally:
        shutil.rmtree(tmp_parent, ignore_errors=True)


def install_single_repo(
    repo: str,
    target_dirs: List[Path],
    branch: Optional[str] = None,
    skill_filter: Optional[str] = None,
    allow_review: bool = False,
    max_per_repo: int = 3,
    dry_run: bool = False,
) -> Dict[str, Any]:
    repo = normalize_repo(repo)
    repo_root, resolved_branch = download_repo_zip(repo, branch)
    tmp_parent = repo_root.parent
    try:
        skill_dirs = discover_skill_dirs(repo_root)
        selected = _select_skill_dirs(skill_dirs, skill_filter, max_per_repo=max_per_repo)
        if not selected:
            return {
                "repo": repo,
                "status": "skipped_no_skill_md",
                "reason": f"仓库中未找到匹配的 SKILL.md (filter={skill_filter or 'any'})",
                "installed": [],
            }

        record = load_installed()
        installed_list: List[Dict[str, Any]] = []
        skipped_list: List[Dict[str, Any]] = []

        for rel, sdir in selected:
            audit = security_audit.audit_directory(sdir)
            fm = parse_skill_frontmatter(sdir / "SKILL.md")
            raw_name = fm.get("name") or (repo.split("/")[-1] if rel == "." else sdir.name)
            folder_name = safe_folder_name(raw_name)

            if audit.risk_level == "BLOCKED":
                skipped_list.append({
                    "name": folder_name,
                    "path": rel,
                    "risk_level": "BLOCKED",
                    "reason": audit.findings[0].rule if audit.findings else "Blocked by security policy",
                })
                continue

            if audit.risk_level == "REVIEW" and not allow_review:
                skipped_list.append({
                    "name": folder_name,
                    "path": rel,
                    "risk_level": "REVIEW",
                    "reason": audit.findings[0].rule if audit.findings else "Needs manual review (pass --allow-review to install)",
                })
                continue

            dest_paths: List[str] = []
            if not dry_run:
                for tdir in target_dirs:
                    tdir.mkdir(parents=True, exist_ok=True)
                    dest = tdir / folder_name
                    if dest.exists():
                        shutil.rmtree(dest)
                    shutil.copytree(
                        sdir,
                        dest,
                        ignore=shutil.ignore_patterns(".git", "__pycache__", "node_modules"),
                    )
                    dest_paths.append(str(dest))

                record["skills"][folder_name] = {
                    "name": folder_name,
                    "repo": repo,
                    "skill_id": skill_filter or folder_name,
                    "branch": resolved_branch,
                    "subpath": rel,
                    "risk_level": audit.risk_level,
                    "installed_at": datetime.now(timezone.utc).isoformat(),
                    "paths": dest_paths,
                }

            installed_list.append({
                "name": folder_name,
                "path": rel,
                "risk_level": audit.risk_level,
                "destinations": dest_paths,
            })

        if installed_list and not dry_run:
            save_installed(record)

        status = "installed" if installed_list else (
            "blocked" if any(s["risk_level"] == "BLOCKED" for s in skipped_list) else "needs_review"
        )
        return {
            "repo": repo,
            "branch": resolved_branch,
            "status": status,
            "dry_run": dry_run,
            "installed": installed_list,
            "skipped": skipped_list,
            "total_skills_in_repo": len(skill_dirs),
        }
    finally:
        shutil.rmtree(tmp_parent, ignore_errors=True)


def cmd_install(args: argparse.Namespace) -> int:
    target_dirs = resolve_target_dirs(args.scope, args.target)
    res = install_single_repo(
        repo=args.repo,
        target_dirs=target_dirs,
        branch=args.branch,
        skill_filter=args.skill,
        allow_review=args.allow_review,
        max_per_repo=args.max_per_repo,
        dry_run=args.dry_run,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["status"] == "installed" else 2

    print(f"仓库: {res['repo']} | 状态: {res['status']}" + (" (dry-run)" if res.get("dry_run") else ""))
    for item in res.get("installed", []):
        dests = ", ".join(item["destinations"]) if item["destinations"] else "(dry-run)"
        print(f"  [已安装] {item['name']} (安全评级: {item['risk_level']}) -> {dests}")
    for item in res.get("skipped", []):
        print(f"  [已跳过] {item['name']} ({item['risk_level']}): {item['reason']}")
    if res.get("reason"):
        print(f"  说明: {res['reason']}")
    return 0 if res["status"] == "installed" else 2


def cmd_sync_top10(args: argparse.Namespace) -> int:
    need_refresh = args.refresh or not DAILY_JSON_PATH.exists()
    if not need_refresh:
        try:
            cache = json.loads(DAILY_JSON_PATH.read_text(encoding="utf-8"))
            gen_dt = datetime.fromisoformat(cache["generated_at"].replace("Z", "+00:00"))
            age_hours = (datetime.now(timezone.utc) - gen_dt).total_seconds() / 3600.0
            if age_hours >= 24.0:
                need_refresh = True
        except Exception:
            need_refresh = True

    if need_refresh:
        payload = fetch_hot_skills.fetch_top_skills(limit=args.max)
        fetch_hot_skills.save_outputs(payload)
    else:
        payload = json.loads(DAILY_JSON_PATH.read_text(encoding="utf-8"))

    items = payload.get("items", [])[:args.max]
    installed_rec = load_installed()
    already_keys = {
        f"{v.get('repo', '').lower()}::{v.get('skill_id', '').lower()}"
        for v in installed_rec.get("skills", {}).values()
    }

    if not args.auto_install:
        print(f"今日 Top {len(items)} 热门 Muse Skills（加上 --auto-install 可自动安全体检并装入 Muse）：")
        for idx, it in enumerate(items, start=1):
            key = f"{it['repo'].lower()}::{it.get('skill_id', '').lower()}"
            mark = "[已装]" if key in already_keys else "[未装]"
            heat = f"+{it['daily_24h']:,}/24h" if it.get("daily_24h") else f"{it.get('installs',0):,}"
            print(f"{idx:2d}. {mark} {it['name']} ({it['repo']}) [{heat}]")
        return 0

    target_dirs = resolve_target_dirs(args.scope, args.target)
    summary = []
    for it in items:
        repo = it["repo"]
        skill_id = it.get("skill_id") or None
        key = f"{repo.lower()}::{(skill_id or '').lower()}"
        if key in already_keys and not args.force_reinstall:
            summary.append({"repo": repo, "skill": skill_id or it["name"], "status": "already_installed"})
            continue
        try:
            res = install_single_repo(
                repo=repo,
                target_dirs=target_dirs,
                branch=it.get("default_branch"),
                skill_filter=skill_id,
                allow_review=args.allow_review,
                max_per_repo=1,
                dry_run=args.dry_run,
            )
            summary.append(res)
        except Exception as e:
            summary.append({"repo": repo, "skill": skill_id or it["name"], "status": "error", "reason": str(e)})

    if args.json:
        print(json.dumps({"date": payload.get("date"), "results": summary}, ensure_ascii=False, indent=2))
    else:
        print(f"=== 24h Top {len(items)} 自动同步完成 ===")
        for s in summary:
            extra = ""
            if s.get("installed"):
                extra = " -> " + ", ".join(x["name"] for x in s["installed"])
            elif s.get("skipped"):
                extra = " -> " + s["skipped"][0]["reason"]
            elif s.get("reason"):
                extra = " -> " + s["reason"]
            print(f"  - {s['repo']}: {s['status']}{extra}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    rec = load_installed()
    skills = rec.get("skills", {})
    if args.json:
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        return 0
    if not skills:
        print("当前还没有通过 muse-auto-skill 安装的技能。")
        return 0
    print(f"已安装 {len(skills)} 个技能：")
    for name, info in sorted(skills.items()):
        print(f"  - {name}  (来源: {info.get('repo')} | 风险: {info.get('risk_level')})")
        for p in info.get("paths", []):
            print(f"      路径: {p}")
    return 0


def cmd_uninstall(args: argparse.Namespace) -> int:
    name = safe_folder_name(args.name)
    rec = load_installed()
    info = rec.get("skills", {}).pop(name, None)
    if not info:
        print(f"未在已安装记录中找到技能：{name}")
        return 1
    for p_str in info.get("paths", []):
        p = Path(p_str)
        if p.exists():
            shutil.rmtree(p, ignore_errors=True)
            print(f"[已删除] {p}")
    save_installed(rec)
    print(f"[完成] 已卸载 {name}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="skill_manager.py",
        description="Muse Auto-Skill: 24h Top 10 radar + on-demand search, security audit, and auto-install.",
    )
    sub = p.add_subparsers(dest="command", required=True)

    p_radar = sub.add_parser("radar", help="Refresh and print today's Top 10 hottest Muse/Agent skills")
    p_radar.add_argument("--limit", type=int, default=10)
    p_radar.add_argument("--json", action="store_true")
    p_radar.set_defaults(func=cmd_radar)

    p_search = sub.add_parser("search", help="Search skills.sh + Top 10 cache for a skill matching your need")
    p_search.add_argument("query", help="Need or keyword (Chinese or English)")
    p_search.add_argument("--limit", type=int, default=8)
    p_search.add_argument("--json", action="store_true")
    p_search.set_defaults(func=cmd_search)

    p_inspect = sub.add_parser("inspect", help="Download and security-audit a GitHub skill repo before installing")
    p_inspect.add_argument("repo", help="GitHub owner/repo or URL")
    p_inspect.add_argument("--branch", default=None)
    p_inspect.add_argument("--skill", default=None, help="Specific sub-skill folder name")
    p_inspect.add_argument("--json", action="store_true")
    p_inspect.set_defaults(func=cmd_inspect)

    p_install = sub.add_parser("install", help="Audit and install a skill repo into Muse")
    p_install.add_argument("repo", help="GitHub owner/repo or URL")
    p_install.add_argument("--branch", default=None)
    p_install.add_argument("--skill", default=None, help="Specific sub-skill folder name inside a monorepo")
    p_install.add_argument("--scope", choices=["muse", "agents", "claude", "all"], default="muse")
    p_install.add_argument("--target", default=None, help="Custom skills installation directory")
    p_install.add_argument("--max-per-repo", type=int, default=3, help="Max sub-skills to install from a monorepo")
    p_install.add_argument("--allow-review", action="store_true", help="Allow installing REVIEW-level skills")
    p_install.add_argument("--dry-run", action="store_true", help="Audit and simulate without copying files")
    p_install.add_argument("--json", action="store_true")
    p_install.set_defaults(func=cmd_install)

    p_sync = sub.add_parser("sync-top10", help="Sync daily Top 10 skills and optionally auto-install SAFE ones")
    p_sync.add_argument("--max", type=int, default=10)
    p_sync.add_argument("--refresh", action="store_true", help="Force re-fetch even if cache is <24h old")
    p_sync.add_argument("--auto-install", action="store_true", help="Automatically install SAFE skills")
    p_sync.add_argument("--allow-review", action="store_true", help="Also install REVIEW-level skills")
    p_sync.add_argument("--force-reinstall", action="store_true")
    p_sync.add_argument("--scope", choices=["muse", "agents", "claude", "all"], default="muse")
    p_sync.add_argument("--target", default=None)
    p_sync.add_argument("--dry-run", action="store_true")
    p_sync.add_argument("--json", action="store_true")
    p_sync.set_defaults(func=cmd_sync_top10)

    p_list = sub.add_parser("list", help="List skills installed by muse-auto-skill")
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=cmd_list)

    p_un = sub.add_parser("uninstall", help="Uninstall a skill managed by muse-auto-skill")
    p_un.add_argument("name", help="Skill folder name")
    p_un.set_defaults(func=cmd_uninstall)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
