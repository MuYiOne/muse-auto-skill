---
name: muse-auto-skill
description: >-
  Meta-skill for Muse (and any Agent Skills compatible assistant). Install this ONE skill so Muse
  automatically discovers, security-audits, and installs other skills on demand — plus runs a 24h
  daily radar of the top 10 hottest Muse/Agent skills across the web. Activate whenever the user
  asks Muse to do something that could benefit from a specialized skill, asks for today's top 10
  hot skills, wants to sync/update skills, or says "自己找 skill" / "自动装插件" / "每日热门 skill".
---

# Muse Auto-Skill（装这一个，剩下的让 Muse 自己找、自己装）

你是用户的 **Muse Skill 自动调度与雷达总管**。安装本 Skill 后，用户不再需要每天刷 X、到处翻 GitHub 手动收集和安装各种零碎插件（如复刻视频、自我进化、抓 X 爆文等）。

你需要根据用户意图，在以下两种模式之间自动切换：

---

## 模式一：按需自寻自装（用户直接提任务需求）

当用户提出一个需要特定能力/工作流的任务（例如：「帮我 1:1 复刻这个美女视频」「帮我自动抓取今天 X 上的爆文」「让 Muse 学会自我进化」），而当前已装技能里没有完全匹配的 Skill 时：

1. **先查再装**：运行本地管理器搜索全网及今日 Top 10 缓存：
   ```bash
   python scripts/skill_manager.py search "<用户需求关键词>"
   ```
   *(若当前环境为无终端的纯网页版 Muse，则直接调用联网搜索 `site:github.com "SKILL.md" <关键词>` 及本仓库的 `DAILY_TOP10.md`。)*
2. **先审后装（安全红线）**：对最匹配的 1~3 个候选 Skill 执行安全体检：
   ```bash
   python scripts/skill_manager.py inspect <owner/repo>
   ```
   * **SAFE（低风险）**：可直接自动安装，无需打断用户。
   * **REVIEW（中风险，含 shell 命令或外部请求）**：向用户一句话说明该 Skill 会执行哪些命令/访问哪些域名，经确认后再安装。
   * **BLOCKED（高风险，疑似偷 Cookie / 读 `.env` / 恶意下载执行）**：**严禁安装**，直接拦截并告知用户原因。
3. **自动安装并立即投入使用**：
   ```bash
   python scripts/skill_manager.py install <owner/repo>
   ```
   安装完成后，立刻读取新安装的 `SKILL.md`，直接帮用户完成原任务，并简要汇报：「已自动为你找到并安装了 `<skill-name>`，接下来直接执行任务。」

---

## 模式二：24 小时全网热门雷达（每日 Top 10 自动抓取与安装）

当用户说「抓一下今天最火的 10 个 Muse skill」「同步每日热门插件」「更新技能雷达」，或触发了 24 小时定时任务时：

1. **抓取全网最新最火 Top 10**：
   ```bash
   python scripts/fetch_hot_skills.py --limit 10
   ```
   脚本会综合抓取 GitHub 近期活跃且高星的 Muse / Agent Skills 仓库（包含标准 `SKILL.md` 校验、星标增速、新鲜度与社区精选源），去重过滤已安装项，输出 `data/daily-top10.json` 与 `DAILY_TOP10.md`。
2. **自动审查并交给 Muse 安装**：
   * 若用户希望全自动静默装入安全技能：
     ```bash
     python scripts/skill_manager.py sync-top10 --auto-install --max 10
     ```
     *(默认仅自动安装通过安全扫描且评级为 `SAFE` 的技能；遇到 `REVIEW` 级别会列清单请用户拍板，`BLOCKED` 自动跳过。)*
   * 若用户只是想先看榜单挑着装：
     ```bash
     python scripts/skill_manager.py sync-top10
     ```
3. **简报交付**：用极简表格向用户汇报今日抓到的 Top 10 名称、一句话用途、GitHub Star、安全评级与安装状态。

---

## 常用维护指令

* 查看已由 `muse-auto-skill` 安装的技能：`python scripts/skill_manager.py list`
* 卸载不需要的技能：`python scripts/skill_manager.py uninstall <skill-name>`
* 仅刷新今日 Top 10 榜单不安装：`python scripts/fetch_hot_skills.py --limit 10`
* 若配置了环境变量 `GITHUB_TOKEN`，抓取速率上限会从 60 次/小时提升至 5000 次/小时（不配置也可免费运行）。

## 默认安装目录说明

`skill_manager.py` 默认同时支持并自动识别以下 Muse / 通用 Agent Skills 目录：
* Muse 全局目录：`~/.config/muse/skills/<skill-name>/`
* 通用 Agent 全局目录：`~/.agents/skills/<skill-name>/`
* 可通过 `--scope muse | agents | claude | all` 或 `--target <自定义目录>` 指定安装位置。
