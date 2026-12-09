"""核对讲解笔记里的原文引文是否与课件原文一字不差。

识别两种引文：德语 „…“，以及英语的加粗直引号 **"…"**。
用法：python verify_quotes.py <笔记.md> <课件.pptx|.pdf> [更多课件…]
      python verify_quotes.py --lang <课件.pptx|.pdf>   → 判断课件语言（de / en / mixed）
输出每条找不到的引文片段；最后一行给出总数。忽略大小写以外的一切差异都会被报告
（只对空白、“/”分隔符、项目符号和箭头做了归一化）。
"""
import re
import sys
from pathlib import Path


def source_text(path: Path) -> str:
    if path.suffix.lower() == ".pptx":
        from pptx import Presentation
        out = []
        for s in Presentation(str(path)).slides:
            for sh in s.shapes:
                if sh.has_text_frame:
                    out += [p.text for p in sh.text_frame.paragraphs]
                if getattr(sh, "has_table", False) and sh.has_table:
                    out += [c.text for r in sh.table.rows for c in r.cells]
            if s.has_notes_slide:
                out.append(s.notes_slide.notes_text_frame.text)
        return "\n".join(out)
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
    return path.read_text(encoding="utf-8")


def dehyphen(s: str) -> str:
    """PDF 断行连字符：Entlastungsflä-<换行>chen → Entlastungsflächen。"""
    return re.sub(r"(\w)-[ \t]*\n[ \t]*(\w)", r"\1\2", s)


def norm(s: str) -> str:
    s = s.replace("\ufb02", "fl").replace("\ufb01", "fi").replace("\u00ad", "")
    s = re.sub(r"[/…„“”\"«»‹›✅❌⚪➡→•▪\--]", " ", s)
    s = re.sub(r"(\w)- (\w)", r"\1\2", s)
    return re.sub(r"\s+", " ", s).strip()


def quotes(note: str) -> list[str]:
    out, depth, start = [], 0, 0
    for i, ch in enumerate(note):
        if ch == "„":
            if depth == 0:
                start = i + 1
            depth += 1
        elif ch == "“" and depth:
            depth -= 1
            if depth == 0:
                out.append(note[start:i])
    # 英语引文：**"…"**
    out += re.findall(r'\*\*"([^"\n]+)"\*\*', note)
    return out


DE = {"der", "die", "das", "und", "ist", "nicht", "mit", "für", "von", "zu", "den", "eine", "auf", "sich", "werden", "im", "dem", "des"}
EN = {"the", "and", "is", "of", "to", "in", "for", "with", "are", "that", "on", "by", "this", "be", "as", "from", "an", "which"}


def lang(text: str) -> str:
    words = re.findall(r"[a-zäöüß]+", text.lower())
    de = sum(w in DE for w in words)
    en = sum(w in EN for w in words)
    if de + en == 0:
        return "unknown"
    share = de / (de + en)
    return "de" if share >= 0.7 else "en" if share <= 0.3 else "mixed"


def main() -> int:
    if sys.argv[1] == "--lang":
        for p in sys.argv[2:]:
            print(f"{lang(source_text(Path(p)))}	{p}")
        return 0
    note = Path(sys.argv[1]).read_text(encoding="utf-8")
    raw = "\n".join(source_text(Path(p)) for p in sys.argv[2:])
    # 两种版本都比较：保留断行连字符 / 合并断行连字符
    src = norm(raw) + " ¦ " + norm(dehyphen(raw))
    qs, bad = quotes(note), 0
    for q in qs:
        for part in re.split(r"…|\.\.\.", q):
            if len(part.strip()) > 3 and norm(part) not in src:
                bad += 1
                print("NICHT GEFUNDEN / 未找到:", part.strip()[:200])
    print(f"{len(qs)} Zitate geprüft, {bad} Abweichungen")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
