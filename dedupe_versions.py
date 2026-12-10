"""识别“同一份课程资料的新版本”，把 ILIAS 下载的旧版移到回收站，并记录取代关系。

判定（两条都满足才算同一份资料）：
  1. 文件名相近：去掉 v2 / final / neu / update / 日期 / (1) 等版本标记后，名称相似度 ≥ NAME_MIN，且其中的编号一致；
     或两者内容完全相同（sha256 一致）。
  2. 内容高度重叠：旧版文本按 5 词 shingle 计算，≥ CONTAIN_MIN 包含在新版中（新版只是增补）。
     文本取自 PDF（pypdf）、PPTX（python-pptx，含备注）、DOCX（document.xml）。扫描版/无文字的文件不判定。

动作（不加 --dry-run 时）：
  - 只对 ILIAS 来源（<folder>\\_ILIAS\\ 下、由 PFERD 下载的文件）：旧版移到 Windows 回收站（可还原，不永久删除），
    并写入 superseded.json；build_config.py 据此给 PFERD 加忽略规则，ILIAS 上旧版仍在也不会再被下载。
  - Nextcloud（bwSync 等共享同步目录）来源：绝不删除（删除会同步到服务器、影响全组），只记录“已被取代”。
  - 不读也不动 _ILIAS / watch_dir 以外的任何文件（用户自己的文件）。
  - 为新版写增量提示 <folder>\\_course\\versions\\<日期>_<新文件名>.md（哪些页是新增/修改、新增的文字行），
    讲解时只写增量笔记；并在 <folder>\\_course\\VERSIONS.md 追加一行记录。
  - 把今天的结果写入 dedupe_today.json，make_inbox.py 会把它并入 run_status.json 和今日更新汇总。

用法：
  python dedupe_versions.py             # 只检查今天的新文件（未登记在 state.sqlite 或大小/时间变了的）
  python dedupe_versions.py --all       # 检查课程里所有文件两两之间
  python dedupe_versions.py --all --dry-run   # 只报告会命中哪些版本对，不移动、不写任何文件
"""
import argparse
import ctypes
import datetime as dt
import difflib
import hashlib
import json
import os
import re
import sqlite3
import sys
import zipfile
import zlib
from pathlib import Path

import logging

import yaml

logging.getLogger("pypdf").setLevel(logging.ERROR)   # 字体编码警告不影响文字比对
HERE = Path(__file__).resolve().parent
from settings import WORK_DIR  # noqa: E402
DB = WORK_DIR / "state.sqlite"
SUPERSEDED = WORK_DIR / "superseded.json"     # 长期记录：build_config.py 读取，生成 PFERD 忽略规则
TODAY_FILE = WORK_DIR / "dedupe_today.json"   # 今天的结果：make_inbox.py 并入 run_status.json

NAME_MIN = 0.6        # 文件名相似度下限（去掉版本标记后）
CONTAIN_MIN = 0.8     # 旧版 shingle 被新版包含的比例下限
MIN_SHINGLES = 30     # 文字太少（扫描版、纯图片）不判定
SHINGLE = 5
TEXT_TYPES = {".pdf", ".pptx", ".docx"}
FILE_ATTRIBUTE_OFFLINE = 0x1000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000

VERSION_TOKENS = re.compile(
    r"\b(v|ver|version|rev|r)\s*\d+(\.\d+)*\b|\b(final|finale?|neu|new|newest|latest|update[d]?|aktualisiert|"
    r"überarbeitet|ueberarbeitet|korrigiert|corrected|revised|draft|entwurf|copy|kopie|version|endfassung|"
    r"stand)\b|\(\d+\)|\b\d{4}[-. ]\d{1,2}[-. ]\d{1,2}\b|\b\d{1,2}[-. ]\d{1,2}[-. ]\d{2,4}\b|\b\d{6,8}\b",
    re.I)


def norm_name(p: Path) -> str:
    s = p.stem.lower().replace("_", " ")
    s = VERSION_TOKENS.sub(" ", s).replace("-", " ")
    return re.sub(r"\s+", " ", s).strip()


def name_sim(a: Path, b: Path) -> float:
    x, y = norm_name(a), norm_name(b)
    if not x or not y:
        return 0.0
    if re.findall(r"\d+", x) != re.findall(r"\d+", y):
        return 0.0   # 编号不同（Sitzung 4 / Sitzung 5、Lecture 6 / Lecture 7）是不同的课，不是新版本
    if x == y:
        return 1.0
    return difflib.SequenceMatcher(None, x, y).ratio()


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def is_placeholder(p: Path) -> bool:
    """Nextcloud/OneDrive“仅在线”文件：读取会触发下载，跳过。"""
    attrs = getattr(p.stat(), "st_file_attributes", 0)
    return bool(attrs & (FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_RECALL_ON_OPEN | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS))


# ---------- 文本提取（带缓存） ----------
def extract_pages(p: Path) -> list[str]:
    ext = p.suffix.lower()
    pages: list[str] = []
    try:
        if ext == ".pdf":
            from pypdf import PdfReader
            for page in PdfReader(str(p)).pages[:400]:
                try:
                    pages.append(page.extract_text() or "")
                except Exception:
                    pages.append("")
        elif ext == ".pptx":
            from pptx import Presentation
            for slide in Presentation(str(p)).slides:
                parts = []
                for shape in slide.shapes:
                    if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                        parts.append(shape.text_frame.text)
                    if getattr(shape, "has_table", False) and shape.has_table:
                        for row in shape.table.rows:
                            parts.append(" | ".join(c.text for c in row.cells))
                if slide.has_notes_slide:
                    parts.append(slide.notes_slide.notes_text_frame.text)
                pages.append("\n".join(parts))
        elif ext == ".docx":
            with zipfile.ZipFile(p) as z:
                xml = z.read("word/document.xml").decode("utf-8", "ignore")
            paras = [re.sub(r"<[^>]+>", "", x) for x in xml.split("</w:p>")]
            pages = ["\n".join(x for x in paras if x.strip())]
    except Exception as e:  # 损坏/加密文件：不判定
        print(f"[dedupe] 无法读取 {p.name}：{type(e).__name__}")
        return []
    return pages


class TextCache:
    def __init__(self, con: sqlite3.Connection, readonly: bool):
        self.con, self.readonly = con, readonly
        if not readonly:
            con.execute("CREATE TABLE IF NOT EXISTS text_cache(key TEXT PRIMARY KEY, data BLOB)")

    def pages(self, p: Path) -> list[str]:
        st = p.stat()
        key = f"{p}|{st.st_size}|{st.st_mtime}"
        try:
            row = self.con.execute("SELECT data FROM text_cache WHERE key=?", (key,)).fetchone()
        except sqlite3.OperationalError:   # 干跑且缓存表尚未建立
            row = None
        if row:
            return json.loads(zlib.decompress(row[0]).decode("utf-8"))
        pages = extract_pages(p)
        if not self.readonly:
            self.con.execute("INSERT OR REPLACE INTO text_cache VALUES(?,?)",
                             (key, zlib.compress(json.dumps(pages, ensure_ascii=False).encode("utf-8"))))
        return pages


def tokens(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def shingles(text: str) -> set[str]:
    t = tokens(text)
    return {" ".join(t[i:i + SHINGLE]) for i in range(max(0, len(t) - SHINGLE + 1))}


def norm_line(line: str) -> str:
    return " ".join(tokens(line))


# ---------- 回收站 ----------
class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [("hwnd", ctypes.c_void_p), ("wFunc", ctypes.c_uint), ("pFrom", ctypes.c_wchar_p),
                ("pTo", ctypes.c_wchar_p), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", ctypes.c_int),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", ctypes.c_wchar_p)]


def to_recycle_bin(p: Path) -> bool:
    if os.name != "nt":
        return False
    FO_DELETE, FOF_SILENT, FOF_NOCONFIRMATION, FOF_ALLOWUNDO, FOF_NOERRORUI = 3, 0x4, 0x10, 0x40, 0x400
    op = SHFILEOPSTRUCTW(None, FO_DELETE, str(p.resolve()) + "\0", None,
                         FOF_SILENT | FOF_NOCONFIRMATION | FOF_ALLOWUNDO | FOF_NOERRORUI, 0, None, None)
    rc = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return rc == 0 and not op.fAnyOperationsAborted and not p.exists()


# ---------- 主逻辑 ----------
def scan(c: dict) -> tuple[Path, Path, bool]:
    root = Path(c["folder"])
    nextcloud = c.get("source") == "nextcloud"
    base = Path(c["watch_dir"]) if c.get("watch_dir") else root / "_ILIAS"
    return root, base, nextcloud


def rel_of(p: Path, root: Path) -> str:
    return p.relative_to(root).as_posix() if p.is_relative_to(root) else str(p)


def page_diff(old_pages: list[str], new_pages: list[str]) -> list[dict]:
    old_sh = set().union(*(shingles(x) for x in old_pages)) if old_pages else set()
    old_lines = {norm_line(l) for x in old_pages for l in x.splitlines() if norm_line(l)}
    out = []
    for i, text in enumerate(new_pages, 1):
        sh = shingles(text)
        new_lines = [l.strip() for l in text.splitlines()
                     if len(norm_line(l)) >= 12 and norm_line(l) not in old_lines]
        if sh:
            frac = len(sh - old_sh) / len(sh)
        else:
            frac = 1.0 if new_lines else 0.0
        if frac >= 0.15 or new_lines:
            out.append({"page": i, "new_frac": round(frac, 2), "lines": new_lines[:8]})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="课程内所有文件两两比较（默认只看今天的新文件）")
    ap.add_argument("--dry-run", action="store_true", help="只报告，不移动、不写文件")
    ap.add_argument("--config", default=str(HERE / "courses.yaml"))
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS files(
        module TEXT, relpath TEXT, size INTEGER, mtime REAL, sha256 TEXT, first_seen TEXT, last_change TEXT,
        PRIMARY KEY(module, relpath))""")
    cache = TextCache(con, args.dry_run)
    today = dt.date.today().isoformat()
    results = []

    for c in cfg["courses"]:
        module, title = str(c["module"]), c["title"]
        root, base, nextcloud = scan(c)
        if not base.exists():
            continue
        files = [p for p in sorted(base.rglob("*"))
                 if p.is_file() and not p.name.startswith((".", "~$")) and "_course" not in p.parts]
        info = {}
        for p in files:
            st = p.stat()
            rel = rel_of(p, root)
            row = con.execute("SELECT size, mtime, first_seen FROM files WHERE module=? AND relpath=?",
                              (module, rel)).fetchone()
            fresh = row is None or row[0] != st.st_size or row[1] != st.st_mtime
            info[p] = {"rel": rel, "mtime": st.st_mtime, "size": st.st_size, "fresh": fresh,
                       "first_seen": row[2] if row else None,
                       "placeholder": nextcloud and is_placeholder(p)}
        candidates = files if args.all else [p for p in files if info[p]["fresh"]]
        if not candidates:
            continue

        def newer(a: Path, b: Path) -> bool:
            """a 是否比 b 新：已登记的文件更旧；都登记/都没登记时比较修改时间。"""
            fa, fb = info[a]["first_seen"], info[b]["first_seen"]
            if (fa is None) != (fb is None):
                return fa is None
            return info[a]["mtime"] > info[b]["mtime"]

        seen_pairs, superseded_here = set(), set()
        for n in candidates:
            for o in files:
                if o == n or frozenset((o, n)) in seen_pairs:
                    continue
                seen_pairs.add(frozenset((o, n)))
                if info[o]["placeholder"] or info[n]["placeholder"]:
                    continue
                if o.suffix.lower() != n.suffix.lower():
                    continue
                new, old = (n, o) if newer(n, o) else (o, n)
                if old in superseded_here:
                    continue
                ns = name_sim(old, new)
                identical = (not nextcloud and info[old]["size"] == info[new]["size"]
                             and sha256(old) == sha256(new))
                if not identical and (ns < NAME_MIN or new.suffix.lower() not in TEXT_TYPES):
                    continue
                if identical:
                    # 完全相同的重复副本：保留较早的一份（旧笔记引用的是它），移走较晚出现的副本
                    old, new = new, old
                    contain, added, diff = 1.0, 0.0, []
                else:
                    op, np_ = cache.pages(old), cache.pages(new)
                    so = set().union(*(shingles(x) for x in op)) if op else set()
                    sn = set().union(*(shingles(x) for x in np_)) if np_ else set()
                    if len(so) < MIN_SHINGLES or not sn:
                        continue
                    contain = len(so & sn) / len(so)
                    if contain < CONTAIN_MIN:
                        continue
                    added = len(sn - so) / len(sn)
                    diff = page_diff(op, np_)
                superseded_here.add(old)
                results.append({
                    "course": module, "title": title, "folder": str(root),
                    "old": info[old]["rel"], "new": info[new]["rel"],
                    "name_sim": round(ns, 2), "contained": round(contain, 3), "added_frac": round(added, 3),
                    "identical": identical, "source": "nextcloud" if nextcloud else "ilias",
                    "old_size": info[old]["size"], "_old": old, "_new": new, "_diff": diff,
                })

    # ---------- 报告 / 动作 ----------
    if args.dry_run:
        print(f"[dedupe] 干跑：命中 {len(results)} 对（未移动、未写任何文件）")
        for r in results:
            act = ("仅标记（Nextcloud 共享目录，不删除）" if r["source"] == "nextcloud"
                   else ("较晚的副本 → 回收站" if r["identical"] else "旧版 → 回收站"))
            print(f"- {r['course']} {r['title']}\n    移走：{r['old']}\n    保留：{r['new']}\n"
                  f"    名称相似 {r['name_sim']}｜旧版被包含 {r['contained']:.0%}｜新版新增 {r['added_frac']:.0%}"
                  f"{'｜内容完全相同（重复副本，保留较早的一份）' if r['identical'] else ''}｜{act}")
        con.commit()
        con.close()
        return 0

    long_term = json.loads(SUPERSEDED.read_text(encoding="utf-8")) if SUPERSEDED.exists() else []
    known = {(x["course"], x["old"]) for x in long_term}
    today_items = []
    for r in results:
        old, new, root = r.pop("_old"), r.pop("_new"), Path(r["folder"])
        diff = r.pop("_diff")
        recycled = False
        if r["source"] == "ilias" and old.is_relative_to(root / "_ILIAS"):
            recycled = to_recycle_bin(old)
        r["recycled"] = recycled
        r["date"] = today
        course_dir = root / "_course"
        vdir = course_dir / "versions"
        vdir.mkdir(parents=True, exist_ok=True)
        hint = vdir / f"{today}_{new.stem}.md"
        lines = [f"# 新版本增量提示：{new.name}", "",
                 f"- 取代：`{r['old']}`（{'已移到回收站' if recycled else '未删除'}）",
                 f"- 旧版文字 {r['contained']:.0%} 包含在新版中；新版约 {r['added_frac']:.0%} 是新内容。",
                 "- 讲解只写相对旧版新增/修改的内容；引用原文仍须从新版课件逐字摘录并跑 verify_quotes.py。", ""]
        if r["identical"]:
            lines.append("两份内容完全相同（重复上传），保留较早的一份，无需新笔记。")
        for d in diff:
            tag = "新增/大改页" if d["new_frac"] >= 0.5 else "部分修改"
            lines.append(f"## S./p. {d['page']}｜{tag}（新内容约 {d['new_frac']:.0%}）")
            lines += [f"- {l[:200]}" for l in d["lines"]]
            lines.append("")
        hint.write_text("\n".join(lines), encoding="utf-8")
        r["hint"] = str(hint)
        vlog = course_dir / "VERSIONS.md"
        if not vlog.exists():
            vlog.write_text("# 资料版本记录\n\n| 日期 | 旧版 | 新版 | 旧版被包含 | 处理 |\n|---|---|---|---|---|\n",
                            encoding="utf-8")
        act = "旧版已移到回收站" if recycled else ("仅标记（共享目录不删除）" if r["source"] == "nextcloud" else "未能移动，仍保留")
        with vlog.open("a", encoding="utf-8") as f:
            f.write(f"| {today} | `{r['old']}` | `{r['new']}` | {r['contained']:.0%} | {act} |\n")
        if r["source"] == "ilias" and (r["course"], r["old"]) not in known:
            long_term.append({k: r[k] for k in ("course", "old", "new", "date", "contained", "recycled")})
            known.add((r["course"], r["old"]))
        today_items.append(r)
        print(f"[dedupe] {r['course']}：{r['old']} → {r['new']}（{r['contained']:.0%}，{act}）")

    SUPERSEDED.write_text(json.dumps(long_term, ensure_ascii=False, indent=1), encoding="utf-8")
    TODAY_FILE.write_text(json.dumps({"date": today, "superseded": today_items}, ensure_ascii=False, indent=1),
                          encoding="utf-8")
    con.commit()
    con.close()
    print(f"[dedupe] 今天识别出 {len(today_items)} 个新版本")
    return 0


if __name__ == "__main__":
    sys.exit(main())
