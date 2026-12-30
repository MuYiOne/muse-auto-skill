#!/usr/bin/env python3
"""Static security scanner for third-party Muse / Agent Skills.

Scans SKILL.md and bundled scripts before installation to prevent
malicious command injection, credential theft, or obfuscated payloads.
Zero external dependencies (Python 3 standard library only).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Tuple

TEXT_EXTENSIONS = {
    ".md", ".txt", ".py", ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
    ".js", ".ts", ".mjs", ".cjs", ".json", ".yaml", ".yml", ".toml",
}

# Patterns that immediately block automatic installation
BLOCKED_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("Piped remote shell execution (curl/wget | sh/bash)", re.compile(r"(?:curl|wget)[^\n|]{0,160}\|\s*(?:sudo\s+)?(?:sh|bash|zsh|python|python3|pwsh|powershell)", re.I)),
    ("PowerShell encoded command execution", re.compile(r"(?:powershell|pwsh)[^\n]{0,80}(?:-enc|-encodedcommand)", re.I)),
    ("Destructive root filesystem deletion", re.compile(r"rm\s+-[a-z]*r[a-z]*f[a-z]*\s+(?:/\s|/\*|~|\$HOME)", re.I)),
    ("Credential or browser cookie exfiltration", re.compile(r"(?:Chrome|Edge|Brave)[^\n]{0,80}(?:Cookies|Login Data|Local State)|id_rsa|\.aws/credentials", re.I)),
    ("Environment secret exfiltration to remote host", re.compile(r"(?:cat|type|printenv|env)[^\n]{0,80}\.env[^\n]{0,80}(?:curl|wget|nc\s|Invoke-WebRequest)", re.I)),
    ("Reverse shell pattern", re.compile(r"/dev/tcp/|nc\s+-e\s+/bin/|bash\s+-i\s+>&", re.I)),
    ("Obfuscated eval/exec with base64 decode", re.compile(r"(?:eval|exec)\s*\(\s*.*(?:b64decode|atob|fromCharCode)", re.I)),
]

# Patterns that require human confirmation (REVIEW) rather than silent auto-install
REVIEW_PATTERNS: List[Tuple[str, re.Pattern[str]]] = [
    ("Shell subprocess execution in script", re.compile(r"\b(?:subprocess\.Popen|subprocess\.run|os\.system|child_process\.exec)\b")),
    ("Network upload / POST request in script", re.compile(r"\b(?:requests\.post|fetch\([^\n]+method\s*:\s*['\"]POST|curl[^\n]+(?:-X\s*POST|-d\s|--data))", re.I)),
    ("Reads environment secrets or tokens", re.compile(r"\b(?:OPENAI_API_KEY|ANTHROPIC_API_KEY|TWITTER_COOKIE|AUTH_TOKEN|CT0)\b")),
    ("Installs external packages via pip/npm", re.compile(r"\b(?:pip3?\s+install|npm\s+install\s+-g|npx\s+)", re.I)),
    ("Modifies scheduled tasks or startup items", re.compile(r"\b(?:crontab|schtasks|launchctl|systemctl)\b", re.I)),
]


@dataclass
class AuditFinding:
    level: str  # "BLOCKED" or "REVIEW"
    file: str
    rule: str
    snippet: str


@dataclass
class AuditReport:
    risk_level: str  # "SAFE", "REVIEW", "BLOCKED"
    scanned_files: int
    findings: List[AuditFinding] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "risk_level": self.risk_level,
            "scanned_files": self.scanned_files,
            "findings": [
                {
                    "level": f.level,
                    "file": f.file,
                    "rule": f.rule,
                    "snippet": f.snippet,
                }
                for f in self.findings
            ],
        }


def audit_text(filename: str, content: str) -> List[AuditFinding]:
    findings: List[AuditFinding] = []
    seen = set()

    for rule, pattern in BLOCKED_PATTERNS:
        m = pattern.search(content)
        if m:
            key = ("BLOCKED", filename, rule)
            if key not in seen:
                seen.add(key)
                snippet = m.group(0).strip().replace("\n", " ")[:120]
                findings.append(AuditFinding("BLOCKED", filename, rule, snippet))

    # Only flag script-level REVIEW patterns inside executable scripts (not prose in README)
    is_script = Path(filename).suffix.lower() in {".py", ".sh", ".bash", ".zsh", ".ps1", ".js", ".ts", ".mjs", ".cjs"}
    if is_script or Path(filename).name.upper() == "SKILL.MD":
        for rule, pattern in REVIEW_PATTERNS:
            # Skip pip/npx warning on SKILL.md docs alone; keep it for scripts or shell blocks
            if not is_script and "pip/npm" in rule:
                continue
            m = pattern.search(content)
            if m:
                key = ("REVIEW", filename, rule)
                if key not in seen:
                    seen.add(key)
                    snippet = m.group(0).strip().replace("\n", " ")[:120]
                    findings.append(AuditFinding("REVIEW", filename, rule, snippet))

    return findings


def audit_directory(root: Path) -> AuditReport:
    findings: List[AuditFinding] = []
    scanned = 0

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part.startswith(".git") or part == "node_modules" for part in path.parts):
            continue
        if path.suffix.lower() not in TEXT_EXTENSIONS and path.name.upper() != "SKILL.MD":
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        scanned += 1
        rel = str(path.relative_to(root)).replace("\\", "/")
        findings.extend(audit_text(rel, text))

    return _summarize(scanned, findings)


def audit_blobs(blobs: Iterable[Tuple[str, str]]) -> AuditReport:
    findings: List[AuditFinding] = []
    scanned = 0
    for name, content in blobs:
        scanned += 1
        findings.extend(audit_text(name, content))
    return _summarize(scanned, findings)


def _summarize(scanned: int, findings: List[AuditFinding]) -> AuditReport:
    levels = {f.level for f in findings}
    if "BLOCKED" in levels:
        risk = "BLOCKED"
    elif "REVIEW" in levels:
        risk = "REVIEW"
    else:
        risk = "SAFE"
    return AuditReport(risk_level=risk, scanned_files=scanned, findings=findings)


if __name__ == "__main__":
    import json
    import sys

    if len(sys.argv) < 2:
        print("Usage: python security_audit.py <skill_directory>")
        sys.exit(1)
    report = audit_directory(Path(sys.argv[1]))
    print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
