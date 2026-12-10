# kit-studium-agent

**中文简介。** 一个给 KIT 学生用的 Windows 小工具：每天自动从 KIT ILIAS（通过 [PFERD](https://github.com/Garmelon/PFERD)）和本地 bwSync&Share/Nextcloud 文件夹同步课件，为每门课生成新文件/改动文件清单（INBOX），并且只在有新内容时，让你选用的 AI 代理（Claude、Codex、Gemini CLI 等）写双语讲解笔记：德语课件 → 中德对照，英语课件 → 中英对照，原文逐字引用并由脚本核对；遇到作业说明时，还会整理任务要求、截止日期和一份解题草稿（需你自己审阅改写）。没有新文件就不运行 AI，不消耗额度。

**免责声明。** 本项目不是 KIT 官方工具，与 KIT 无关联，也未获 KIT 认可。请遵守 KIT 的 IT 使用规定和课件版权（仅供个人学习，不要再分发）。账号密码只保存在你自己的电脑上（Windows 凭据管理器），只用于登录 KIT 本身。本工具只读：不会报名课程、加入小组或提交任何东西。使用风险自负；许可证见 [LICENSE](LICENSE)（MIT）。

**English summary.** A small Windows toolkit for KIT students: it syncs course files from KIT ILIAS (via [PFERD](https://github.com/Garmelon/PFERD)) and from local bwSync&Share/Nextcloud folders once a day, builds a per-course INBOX of new or changed files, and lets an AI agent of your choice (Claude, Codex, Gemini CLI, …) write bilingual study notes only when there is something new: German slides → German–Chinese, English slides → English–Chinese, with the original wording quoted verbatim and checked by a script. No new files means no AI run.

**Disclaimer.** This is not an official KIT tool and is not affiliated with or endorsed by KIT. Use it in accordance with the KIT IT usage regulations and the copyright of course materials (personal study only, no redistribution). Credentials stay on your own machine (Windows Credential Manager) and are only used for KIT's own login. The tool is read-only: it never registers for courses, joins groups or submits anything. Use at your own risk; see [LICENSE](LICENSE) (MIT).

## 功能
- **同步**：用 [PFERD](https://github.com/Garmelon/PFERD) 下载 ILIAS 课程文件（不下视频和论坛，单线程限速，本地改动优先；除下面“资料新版本”外从不删除本地文件）。
- **课程发现**：`pferd_run.py discover` 借 PFERD 的登录读取「Meine Kurse und Gruppen」，按模块号自动填写 `courses.yaml` 里的 ILIAS ref_id。
- **INBOX**：`make_inbox.py` 比对新增/修改文件（SQLite 记录），写入 `<课程>\_course\INBOX.md`，首次生成 `COURSE.md` 和 `MEMORY.md` 模板，并输出 `run_status.json`（AI 任务的“闸门”）。
- **Nextcloud 来源**：只监控本地同步目录中指定的子文件夹，只比较大小和修改时间，不会触发“仅在线”文件的下载。
- **2FA**：需要 2FA 时会在窗口里提示输入 6 位码；10 分钟无人输入则当天跳过 ILIAS 同步。不存储 TOTP 密钥。
- **讲解笔记标准**：`NOTE_STYLE.md`（**自学深度标准**：笔记要能当自学材料——开头 30 秒版与学习路线，按 ⭐⭐⭐/⭐⭐/⭐ 分轻重，核心概念按“原文定义 → 大白话 → 机制 → 例子 → 易混点 → 联系”展开，讲论证主线和图表，结尾带参考答案的自测题；按课件语言切换：德语 → 中德对照，英语 → 中英对照；原文一字不改并加粗）；`verify_quotes.py` 逐字核对德语 „…“ 和英语 **"…"** 引文，`verify_quotes.py --lang <课件>` 判断课件语言，`bold_quotes.py` 自动加粗德语引文。
- **分层上下文（省额度）**：`build_index.py` 为每门课生成 `_course\INDEX.md`——每篇笔记一句话摘要（L0，取自笔记开头的 front matter）+ 小节目录和关键词（L1）。AI 先读 INDEX + MEMORY，只在需要时打开旧笔记的相关小节（L2），不必整篇重读。MEMORY.md 超过上限（默认 4 KB）时，术语表原样移到 `GLOSSARY.md`（先备份），旧细节由 AI 原样移到 `MEMORY_ARCHIVE.md`。思路借鉴 [OpenViking](https://github.com/volcengine/OpenViking) 的 L0/L1/L2 分层，但不需要任何服务、数据库或 API key。
- **离线笔记阅读页**：`build_reader.py` 把所有课程笔记渲染成一个离线 HTML（`data\outputs\course_notes.html`）：按课程分组的目录（日期、标题、摘要，最近 7 天的标 🆕）、全文搜索与高亮、表格样式，每篇附“打开原 .md / 课件 / 课件所在文件夹”的 file:/// 链接。`build_index.py` 结束时和 `run_sync.ps1` 第 5 步自动更新；`build_reader.py --uri <文件>` 打印编码正确的链接，供每日卡片使用。
- **资料新版本**：`dedupe_versions.py` 在同步后识别“同一份资料的新版本”（去掉 v2/final/日期等标记后文件名相近，且旧版文字 ≥ 80% 包含在新版中；PDF/PPTX/DOCX）。ILIAS 下载的旧版移到 Windows 回收站（可还原）并写入 PFERD 忽略规则，第二天不会被重新下载；Nextcloud 等共享同步目录只标记、不删除。新版附增量提示（哪些页是新增/修改），AI 只写增量笔记。先用 `python dedupe_versions.py --all --dry-run` 看会命中哪些文件。
- **任务与记忆**：发现作业/汇报要求时先查 `course_threads.yaml`（课程 ↔ 你以前的 AI 对话）和 MEMORY.md 的任务台账，已做过只报告差异；未做过只写任务分析，之后由你引导完成。记忆只追加新内容；跨学期项目课维护“项目时间线”。学术写作时可调用你已安装的学术研究/润色类技能（见 NOTE_STYLE.md 第 0c 条）。
- **AI 无关的提示词**：`prompts/daily_explain.md`，可交给 Claude、Codex、Gemini CLI 等任何能读写文件、运行 Python 的代理。

## 安装（Windows）
1. 安装 [uv](https://docs.astral.sh/uv/)，然后在本目录运行：
   ```powershell
   uv sync
   ```
2. 复制配置并填写：
   ```powershell
   Copy-Item courses.example.yaml courses.yaml
   Copy-Item agent.example.yaml agent.yaml   # 可选，用来指定数据目录
   ```
3. 保存 KIT 密码（只需一次，二选一）：
   - 控制面板 → 凭据管理器 → Windows 凭据 → 添加普通凭据：地址 `PFERD-KIT-ILIAS`，用户名 = 你的 KIT 账号，密码 = KIT 密码；或
   - 第一次运行 `run_sync.ps1` 时按提示输入（输入时不显示字符）。
4. 第一次手动运行（会自动发现课程 ref_id、下载课件、生成 INBOX）：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\run_sync.ps1
   ```
5. 注册每日任务（默认每天 17:00，仅在你登录时运行，不需要管理员）：
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\register_task.ps1
   ```
6. 在你的 AI 工具里创建一个每天在同步之后运行的定时任务，提示词用 `prompts/daily_explain.md`（替换其中的路径占位符）。

## 目录约定
```
<课程文件夹>\
  _ILIAS\        ← 下载的课件（PFERD 管理）
  _course\
    INBOX.md     ← 新文件清单（☐ 待处理 / ☑ 已处理）
    COURSE.md    ← 课程信息
    INDEX.md     ← 自动生成的分层总览（AI 先读它）
    MEMORY.md    ← 已讲内容（每课一行）、作业与截止、未决问题；≤ 4 KB
    GLOSSARY.md  ← 术语表（中/英/德，MEMORY 超限后移出）
    MEMORY_ARCHIVE.md ← 归档的旧细节（按需读）
    VERSIONS.md  ← 资料版本记录（旧版 → 新版、处理方式）
    versions\    ← 新版本的增量提示
    notes\       ← AI 写的讲解笔记
<数据目录>\work\run_status.json   ← 今天有几个新文件（AI 任务先读它），含 superseded 列表
<数据目录>\work\superseded.json   ← 已移到回收站的旧版（PFERD 忽略规则来源）
<数据目录>\outputs\daily_update.md
```

## 可选：浏览器登录测试
`probe_login.py` 用 Playwright 打开一个独立浏览器窗口，供你手动登录 ILIAS / campus.studium.kit.edu 并保存页面文字，用来检查账号能否访问。需要先 `uv run playwright install chromium`。

## 注意
- 请遵守 KIT 的使用规定和课件版权：下载内容仅供个人学习，不要再分发。
- AI 生成的作业草稿只能作为思路参考，提交前必须自己改写，遵守学术诚信。

## 许可证
MIT，见 [LICENSE](LICENSE)。
