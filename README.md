# muse-auto-skill

> **只装这一个 Skill，剩下的让 Muse 自己全网找、自己体检、自己装。**

每天刷 X 总能看到一堆零碎的 Muse 插件：今天一个「1:1 复刻美女视频」，明天一个「自我进化」，后天一个「自动读取 X 爆文」……收藏夹堆满，真干活时还是得自己满世界翻、手动装。

**`muse-auto-skill`** 把「人找插件」改成「Muse 自己找插件」：

1. **24 小时全网雷达（Daily Top 10）**：每天自动抓取全网最新最火、适用于 Muse / Agent Skills 标准的 **Top 10 Skill**（自带 GitHub Actions 每日定时更新 `DAILY_TOP10.md`，也支持本地一键刷新）。
2. **按需自寻自装**：直接对 Muse 说你想干什么，它会先查今日 Top 10 缓存与全网 GitHub 仓库，找到最匹配的开源 Skill 自动装好并立刻干活。
3. **内置安全体检（防投毒红线）**：安装任何第三方 Skill 前自动静态扫描 `SKILL.md` 与脚本：
   * `SAFE`：无危险行为，直接自动安装；
   * `REVIEW`：含子进程执行/外部上传/敏感环境变量，先向你说明再等你确认；
   * `BLOCKED`：疑似 `curl | bash`、偷浏览器 Cookie、窃取 `.env`、反弹 Shell 或混淆执行，**强制拦截**。
4. **零依赖纯 Python 标准库**：不用 `pip install`，不强制要求 `git`，Windows / macOS / Linux / Muse 沙盒开箱即用。

---

## 一键安装（3 种方式任选）

### 方式 1：Muse Code / Claude Code / Codex（推荐）

直接复制到 Muse 全局技能目录（或用 `npx skills`）：

```bash
# macOS / Linux
git clone https://github.com/MuYiOne/muse-auto-skill.git ~/.config/muse/skills/muse-auto-skill

# Windows PowerShell
git clone https://github.com/MuYiOne/muse-auto-skill.git "$env:USERPROFILE\.config\muse\skills\muse-auto-skill"
```

也可以用通用 CLI 安装：
```bash
npx skills add MuYiOne/muse-auto-skill
```

### 方式 2：Meta Muse 网页 / App 版（无终端）

直接复制本仓库里的 [`SKILL.md`](./SKILL.md) 内容发给 Muse，说一句：
> 「把这段 Skill 记住，以后我缺插件或让你同步每日 Top 10 Skill 时按这个执行。」

---

## 怎么用

装完之后，直接用自然语言跟 Muse 说话就行：

* **按需自动找插件**：
  > 「帮我找一个 1:1 复刻短视频 / 自动抓 X 爆文 / 自我进化的 Muse skill，安全的话直接帮我装上。」
* **同步今日全网最火 Top 10**：
  > 「帮我抓一下今天全网最火的 10 个 Muse skill，安全的自动装上，需要审核的列清单给我看。」

### 也可以直接命令行运行

```bash
# 1. 抓取今日全网最火 Top 10 Muse Skills（输出到 DAILY_TOP10.md 和 data/daily-top10.json）
python scripts/fetch_hot_skills.py --limit 10

# 2. 按中文或英文需求搜索全网 Skill
python scripts/skill_manager.py search "自我进化"
python scripts/skill_manager.py search "复刻视频"

# 3. 安装前先安全体检
python scripts/skill_manager.py inspect win4r/MuseAI-Skills

# 4. 自动体检并安装到 Muse（默认仅自动装 SAFE，加 --allow-review 可装需审核项）
python scripts/skill_manager.py install win4r/MuseAI-Skills --skill muse-early-access

# 5. 一键同步今日 Top 10（全自动把 SAFE 的装进 Muse）
python scripts/skill_manager.py sync-top10 --auto-install --max 10

# 6. 查看已安装 / 卸载
python scripts/skill_manager.py list
python scripts/skill_manager.py uninstall <skill-name>
```

> 可选：设置环境变量 `GITHUB_TOKEN` 可将 GitHub API 抓取上限从 60 次/小时提升至 5000 次/小时（不设置也能直接用）。

---

## 24 小时自动抓取配置

* **云端免费自动更新（推荐）**：Fork 或 Push 到你的 GitHub 仓库后，内置的 [`.github/workflows/daily-radar.yml`](./.github/workflows/daily-radar.yml) 每天北京时间 08:00 自动运行一次，刷新 [`DAILY_TOP10.md`](./DAILY_TOP10.md) 与 [`data/daily-top10.json`](./data/daily-top10.json)。
* **本地 24 小时定时同步**：
  * macOS / Linux (`crontab -e`)：
    ```cron
    0 9 * * * python3 ~/.config/muse/skills/muse-auto-skill/scripts/skill_manager.py sync-top10 --refresh --auto-install --max 10
    ```
  * Windows（任务计划程序）：每天触发 `python %USERPROFILE%\.config\muse\skills\muse-auto-skill\scripts\skill_manager.py sync-top10 --refresh --auto-install --max 10`。

---

## 项目结构

```text
muse-auto-skill/
├── SKILL.md                          # 核心 Skill 说明书（Muse 直接读取执行）
├── DAILY_TOP10.md                    # 24h 自动更新的全网 Top 10 榜单
├── scripts/
│   ├── fetch_hot_skills.py           # 24h 热门 Skill 抓取与打分引擎
│   ├── skill_manager.py              # 统一 CLI：search / inspect / install / sync-top10 / uninstall
│   └── security_audit.py             # 第三方 Skill 静态安全体检器（SAFE / REVIEW / BLOCKED）
├── references/
│   └── sources.json                  # 检索源、精选种子仓库与中英文需求词映射
├── data/
│   └── daily-top10.json              # 结构化每日 Top 10 数据
└── .github/workflows/
    └── daily-radar.yml               # GitHub Actions 免费每日定时任务
```

## License

MIT
