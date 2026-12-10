"""为每门课生成 _course\\INDEX.md（分层上下文），并在 MEMORY.md 超过上限时把术语表移到 GLOSSARY.md。

思路（借鉴 OpenViking 的 L0/L1/L2 分层，但不装任何服务、不调用任何模型）：
  L0 = 每篇笔记一句话摘要（笔记开头 front matter 的 summary；没有就取 Kernaussage 的中文句）
  L1 = 每篇笔记的小节标题（## 级）+ 关键词
  L2 = 笔记全文，只在需要时由 AI 打开（最好先 grep 小节标题，只读相关小节）
AI 每次只需读 INDEX.md + MEMORY.md，就知道这门课已有哪些内容、该打开哪篇笔记的哪一节。

只写 <课程>\\_course\\ 下的 INDEX.md / GLOSSARY.md / .backup\\，不碰课件和用户自己的文件。
修改 MEMORY.md 前先备份到 _course\\.backup\\；内容只移动、不删除。

用法：
  python build_index.py                 # 全部课程
  python build_index.py --config X.yaml # 指定课程配置（默认同目录 courses.yaml）
  结束时自动运行 build_reader.py 更新离线笔记阅读页（--no-reader 可关闭）
"""
import argparse
import datetime as dt
import re
import shutil
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
DEFAULT_CAP_KB = 4          # MEMORY.md 软上限（KB）；可在 courses.yaml 里用 memory_cap_kb 覆盖
GLOSSARY_HEADING = "## 核心概念"
MAX_SUMMARY = 160           # L0 摘要最多字符数
MAX_HEADING = 70            # 每个小节标题最多字符数


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8-sig") if p.exists() else ""


def front_matter(text: str) -> tuple[dict, str]:
    """返回 (front matter 字典, 去掉 front matter 后的正文)。"""
    if text.startswith("---"):
        m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
        if m:
            try:
                data = yaml.safe_load(m.group(1)) or {}
                if isinstance(data, dict):
                    return data, text[m.end():]
            except yaml.YAMLError:
                pass
    return {}, text


def clip(s: str, n: int) -> str:
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def strip_md(s: str) -> str:
    s = re.sub(r"\*\*|__|`", "", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    return s.strip()


def section(body: str, prefix: str) -> str:
    """取以 prefix 开头的 ## 小节正文（到下一个 ## 为止）。"""
    m = re.search(rf"^{re.escape(prefix)}.*?$\n(.*?)(?=^## |\Z)", body, re.M | re.S)
    return m.group(1) if m else ""


def l0_summary(meta: dict, body: str) -> str:
    if meta.get("summary"):
        return clip(str(meta["summary"]), MAX_SUMMARY)
    kern = section(body, "## Kernaussage")
    for line in kern.splitlines():
        if line.strip().startswith("🇨🇳"):
            return clip(strip_md(line.strip()[2:]), MAX_SUMMARY)
    # 退路：第一段不是标题/列表/引用的正文
    for line in body.splitlines():
        t = line.strip()
        if len(t) >= 15 and not t.startswith(("#", "-", ">", "|", "*", "🇩🇪", "---")):
            return clip(strip_md(t), MAX_SUMMARY)
    return "（无摘要）"


def l1_headings(body: str) -> list[str]:
    out = []
    for m in re.finditer(r"^## (.+)$", body, re.M):
        h = strip_md(m.group(1))
        if "｜" in h:                       # “德/英标题｜中文标题（S. x）” → 保留原文标题 + 页码
            left, right = h.split("｜", 1)
            pages = re.search(r"[（(]\s*(S\.|p\.|pp\.)[^）)]*[）)]", right)
            h = left.strip() + (pages.group(0) if pages and pages.group(0) not in left else "")
        out.append(clip(h, MAX_HEADING))
    return out


def note_date(p: Path, meta: dict) -> str:
    if meta.get("date"):
        return str(meta["date"])
    m = re.match(r"(\d{4}-\d{2}-\d{2})", p.name)
    return m.group(1) if m else dt.date.fromtimestamp(p.stat().st_mtime).isoformat() + "*"


def split_glossary(course_dir: Path, title: str, cap: int, log: list[str]) -> None:
    """MEMORY.md 超过上限时，把“核心概念”表格原样移到 GLOSSARY.md，MEMORY.md 里留一行指引。"""
    mem = course_dir / "MEMORY.md"
    text = read(mem)
    if not text:
        return
    glossary = course_dir / "GLOSSARY.md"
    m = re.search(rf"^({re.escape(GLOSSARY_HEADING)}.*?$\n)(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not m:
        return
    body = m.group(2)
    rows = [l for l in body.splitlines() if l.strip().startswith("|")]
    data_rows = [l for l in rows if not re.match(r"^\|\s*:?-{3,}", l.strip())]
    over = len(text.encode("utf-8")) > cap
    if glossary.exists():
        # 已拆分过：MEMORY 里又出现的新表格行（AI 写错位置时）补进 GLOSSARY
        header_like = [l for l in data_rows if "中文" in l and "Deutsch" in l]
        new_rows = [l for l in data_rows if l not in header_like]
        if not new_rows:
            return
        existing = read(glossary)
        add = [l for l in new_rows if l not in existing]
        if add:
            with glossary.open("a", encoding="utf-8") as f:
                f.write("\n".join(add) + "\n")
    elif over and len(data_rows) >= 2:
        glossary.write_text(
            f"# {title} — 术语表 GLOSSARY（中/英/德）\n\n"
            f"{dt.date.today().isoformat()} 从 MEMORY.md 原样移来（MEMORY.md 超过 {cap // 1024} KB）。"
            "新术语追加到本表末尾。\n\n" + body.strip() + "\n",
            encoding="utf-8")
        add = data_rows[1:] if data_rows and "中文" in data_rows[0] else data_rows
    else:
        return
    backup = course_dir / ".backup"
    backup.mkdir(exist_ok=True)
    shutil.copy2(mem, backup / f"MEMORY_{dt.datetime.now():%Y%m%d_%H%M%S}.md")
    n = sum(1 for l in read(glossary).splitlines()
            if l.strip().startswith("|") and not re.match(r"^\|\s*:?-{3,}", l.strip())) - 1
    pointer = f"\n术语表已移到 [GLOSSARY.md](GLOSSARY.md)（{max(n, 0)} 条）。新术语直接追加到 GLOSSARY.md。\n\n"
    mem.write_text(text[: m.start(2)] + pointer + text[m.end(2):], encoding="utf-8")
    log.append(f"{title}: 术语表 → GLOSSARY.md（+{len(add)} 行），MEMORY.md 已备份到 .backup\\")


def build(course: dict, cap: int, log: list[str]) -> Path | None:
    root = Path(course["folder"])
    course_dir = root / "_course"
    if not course_dir.exists():
        return None
    title = course["title"]
    split_glossary(course_dir, title, cap, log)

    notes_dir = course_dir / "notes"
    notes = sorted(notes_dir.glob("*.md")) if notes_dir.exists() else []
    mem_size = (course_dir / "MEMORY.md").stat().st_size if (course_dir / "MEMORY.md").exists() else 0
    pending = sum(1 for l in read(course_dir / "INBOX.md").splitlines()
                  if l.startswith("|") and l.rstrip().endswith("☐ |"))
    gl = course_dir / "GLOSSARY.md"
    archive = course_dir / "MEMORY_ARCHIVE.md"

    status = [f"MEMORY.md {mem_size / 1024:.1f} KB / 上限 {cap // 1024} KB"
              + (" ⚠ 超限：请按指令把截止已过 7 天以上的作业、已解决问题、较早课次细节原样移到 MEMORY_ARCHIVE.md" if mem_size > cap else "")]
    if gl.exists():
        status.append("GLOSSARY.md 有")
    if archive.exists():
        status.append("MEMORY_ARCHIVE.md 有")
    status.append(f"笔记 {len(notes)} 篇")
    status.append(f"INBOX 未处理 {pending} 条")

    lines = [
        f"# {title} — INDEX",
        "",
        f"> 自动生成（build_index.py，{dt.datetime.now():%Y-%m-%d %H:%M}），请勿手改；改笔记本身后重新运行即可。",
        f"> {'｜'.join(status)}",
        "",
        "## 读取顺序（给 AI，省额度）",
        "1. 先读本文件，再读 `MEMORY.md`。",
        "2. 需要衔接旧内容时，只打开下表中相关笔记的**相关小节**（先按小节标题定位），不要整篇读。",
        "3. `GLOSSARY.md` 只在查术语时读；`MEMORY_ARCHIVE.md` 只在需要旧细节时读；`.backup\\` 不读。",
        "",
        "## 笔记总览（L0）",
        "",
        "| 日期 | 笔记 | 一句话 |",
        "|---|---|---|",
    ]
    details = ["", "## 笔记小节（L1）", ""]
    for p in notes:
        text = read(p)
        meta, body = front_matter(text)
        lines.append(f"| {note_date(p, meta)} | [{p.stem}](notes/{p.name.replace(' ', '%20')}) | {l0_summary(meta, body).replace('|', '/')} |")
        details.append(f"### {p.stem}（{len(text.encode('utf-8')) / 1024:.0f} KB）")
        if meta.get("source"):
            details.append(f"- 来源：`{meta['source']}`")
        kw = meta.get("keywords")
        if kw:
            details.append("- 关键词：" + (", ".join(map(str, kw)) if isinstance(kw, list) else str(kw)))
        hs = l1_headings(body)
        if hs:
            details.append("- 小节：" + "；".join(hs))
        details.append("")
    if not notes:
        lines.append("| – | （还没有笔记） | – |")
    out = course_dir / "INDEX.md"
    out.write_text("\n".join(lines + details).rstrip() + "\n", encoding="utf-8")
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(HERE / "courses.yaml"))
    ap.add_argument("--no-reader", action="store_true", help="不更新笔记阅读页（run_sync.ps1 会单独调用 build_reader.py）")
    args = ap.parse_args()
    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    cap = int(float(cfg.get("memory_cap_kb", DEFAULT_CAP_KB)) * 1024)
    log: list[str] = []
    for c in cfg["courses"]:
        out = build(c, cap, log)
        print(f"INDEX: {out}" if out else f"跳过（无 _course）：{c['title']}")
    for l in log:
        print(l)
    if not args.no_reader:              # 顺带更新离线笔记阅读页（课程笔记.html）；失败不影响 INDEX
        try:
            import build_reader
            print(f"阅读页：{build_reader.build_reader(args.config)}")
        except Exception as e:  # noqa: BLE001
            print(f"阅读页生成失败：{e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
