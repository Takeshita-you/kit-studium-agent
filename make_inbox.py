"""比较每门课 _ILIAS\\ 中新增/修改的文件，生成 INBOX.md、COURSE.md、MEMORY.md 与今日更新汇总。

只在 _course\\ 下新建/追加文件，以及写 outputs\\kit-agent\\今日更新.md；
不移动、不覆盖、不删除课程文件夹里已有的任何文件（COURSE.md / MEMORY.md 已存在则不动）。
"""
import datetime as dt
import hashlib
import sqlite3
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
from settings import WORK_DIR
DB = WORK_DIR / "state.sqlite"
from settings import STATUS_FILE as STATUS, SUMMARY_FILE as SUMMARY
DEDUPE_TODAY = WORK_DIR / "dedupe_today.json"   # dedupe_versions.py 今天的结果
IGNORE_NAMES = {".cookies", ".report", "desktop.ini", "thumbs.db", ".nextcloudsync.log"}
from settings import TFA_FLAG


def ignored(p: Path) -> bool:
    n = p.name.lower()
    return (n in IGNORE_NAMES or n.startswith(".pferd") or n.startswith(".sync_")
            or n.startswith("~$") or ".~lock" in n or n.endswith(".tmp"))

MEMORY_TEMPLATE = """# {title} — 课程记忆

## 核心概念（中/英/德）

## 已讲内容

## 任务台账（已做 / 进行中）— 发现新任务时先查这里

## 作业与截止

## 未决问题
"""

COURSE_TEMPLATE = """# {title}

- 模块号：{module}
- 课程名：{title}
- ILIAS：{ilias}
- 学期：{semester}
- 教师：
- 时间/地点：
- 考核方式：
- 学分：
- 备注：
"""


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def main() -> int:
    cfg = yaml.safe_load((HERE / "courses.yaml").read_text(encoding="utf-8"))
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS files(
        module TEXT, relpath TEXT, size INTEGER, mtime REAL, sha256 TEXT, first_seen TEXT, last_change TEXT,
        PRIMARY KEY(module, relpath))""")
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    import json
    dedupe = json.loads(DEDUPE_TODAY.read_text(encoding="utf-8")) if DEDUPE_TODAY.exists() else {}
    superseded = dedupe.get("superseded", []) if dedupe.get("date") == dt.date.today().isoformat() else []
    by_new = {(str(x["course"]), x["new"]): x for x in superseded}
    summary = [f"# 今日更新 — {now}", ""]
    total = 0
    status_items = []

    for c in cfg["courses"]:
        module, title = str(c["module"]), c["title"]
        root = Path(c["folder"])
        # source: ilias（默认，监控 <folder>\_ILIAS）或 nextcloud（监控 watch_dir，即 Nextcloud 本地同步目录，不复制文件）
        ilias_dir = Path(c["watch_dir"]) if c.get("watch_dir") else root / "_ILIAS"
        course_dir = root / "_course"
        course_dir.mkdir(parents=True, exist_ok=True)

        if not (course_dir / "COURSE.md").exists():
            (course_dir / "COURSE.md").write_text(COURSE_TEMPLATE.format(
                title=title, module=module, ilias=c.get("ilias_url") or c.get("watch_dir", ""), semester=cfg.get("semester", "")),
                encoding="utf-8")
        if not (course_dir / "MEMORY.md").exists():
            (course_dir / "MEMORY.md").write_text(MEMORY_TEMPLATE.format(title=title), encoding="utf-8")

        entries = []
        if ilias_dir.exists():
            for p in sorted(ilias_dir.rglob("*")):
                if not p.is_file() or ignored(p):
                    continue
                rel = p.relative_to(root).as_posix() if p.is_relative_to(root) else str(p)
                st = p.stat()
                row = con.execute("SELECT size, mtime, sha256 FROM files WHERE module=? AND relpath=?",
                                  (module, rel)).fetchone()
                if row and row[0] == st.st_size and row[1] == st.st_mtime:
                    continue
                # Nextcloud 虚拟文件（仅在线占位）读内容会触发下载，所以 nextcloud 来源只比较大小和修改时间
                digest = "" if c.get("source") == "nextcloud" else sha256(p)
                if row and digest and row[2] == digest:
                    con.execute("UPDATE files SET size=?, mtime=? WHERE module=? AND relpath=?",
                                (st.st_size, st.st_mtime, module, rel))
                    continue
                kind = "新增" if row is None else "修改"
                con.execute("""INSERT INTO files VALUES(?,?,?,?,?,?,?)
                    ON CONFLICT(module, relpath) DO UPDATE SET size=excluded.size, mtime=excluded.mtime,
                    sha256=excluded.sha256, last_change=excluded.last_change""",
                            (module, rel, st.st_size, st.st_mtime, digest, now, now))
                ext = p.suffix.lower().lstrip(".") or "-"
                sup = by_new.get((module, rel))
                if sup and sup.get("identical"):
                    continue   # 重复副本：保留的是已登记的较早一份，无需讲解
                kind2 = f"{kind}（新版，取代 `{sup['old']}`）" if sup else kind
                entries.append(f"| {now} | {kind2} | `{rel}` | {ext} | {human(st.st_size)} | ☐ |")
                item = {"course": module, "title": title, "folder": str(root), "kind": kind, "path": rel}
                if sup:
                    item.update({"supersedes": sup["old"], "version_hint": sup.get("hint"),
                                 "contained": sup["contained"], "added_frac": sup["added_frac"]})
                status_items.append(item)

        # 已被新版取代的旧文件：INBOX 里尚未处理的条目直接标为“已取代”，讲解任务不再处理它
        inbox = course_dir / "INBOX.md"
        olds = [x for x in superseded if str(x["course"]) == module]
        if olds and inbox.exists():
            text = inbox.read_text(encoding="utf-8")
            for x in olds:
                text = "\n".join(l.replace("| ☐ |", f"| ☑ 已被 `{x['new']}` 取代 |")
                                 if l.count("|") >= 7 and l.split("|")[3].strip() == f"`{x['old']}`" else l
                                 for l in text.split("\n"))
            inbox.write_text(text, encoding="utf-8")
        if entries:
            if not inbox.exists():
                inbox.write_text(f"# {title} — INBOX\n\n待处理的新课件。处理完把 ☐ 改成 ☑。\n\n"
                                 "| 日期 | 类型 | 路径 | 文件类型 | 大小 | 已处理 |\n|---|---|---|---|---|---|\n",
                                 encoding="utf-8")
            with inbox.open("a", encoding="utf-8") as f:
                f.write("\n".join(entries) + "\n")
        total += len(entries)
        summary.append(f"## {module} {title} — {len(entries)} 个新/改文件")
        for e in entries:
            cols = [x.strip() for x in e.strip("|").split("|")]
            summary.append(f"- {cols[1]} {cols[2]}（{cols[4]}）")
        summary.append("")

    con.commit()
    con.close()
    SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    summary.insert(2, f"共 {total} 个新/改文件。\n")
    if TFA_FLAG.exists():
        what = TFA_FLAG.read_text(encoding="utf-8")
        summary.insert(2, f"⚠ 需要 2FA，未同步 ILIAS（10 分钟内未输入{what}）。下面只含 Nextcloud 等本地来源的变化。\n")
    if superseded:
        summary.append("## 资料新版本（旧版处理）")
        for x in superseded:
            act = ("旧版已移到回收站" if x.get("recycled")
                   else "仅标记，共享目录不删除" if x.get("source") == "nextcloud" else "未能移动，仍保留")
            what = "重复副本" if x.get("identical") else f"旧版 {x['contained']:.0%} 包含在新版中"
            summary.append(f"- {x['course']} `{x['old']}` → `{x['new']}`（{what}；{act}）")
        summary.append("")
    SUMMARY.write_text("\n".join(summary), encoding="utf-8")
    # 给每日 Claude 讲解任务的“闸门”：new_count == 0 时讲解任务立即结束，不消耗额度
    STATUS.write_text(json.dumps({
        "date": dt.date.today().isoformat(), "time": now, "new_count": total,
        "tfa_skipped": TFA_FLAG.exists(), "new_files": status_items, "new_notes": [],
        "superseded": [{k: x.get(k) for k in ("course", "old", "new", "contained", "added_frac", "identical",
                                              "source", "recycled", "hint")} for x in superseded],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"INBOX 新条目共 {total} 个；汇总：{SUMMARY}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
