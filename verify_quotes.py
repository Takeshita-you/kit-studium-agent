"""核对讲解笔记里的德语引文（„…“）是否与课件原文一字不差。

用法：python verify_quotes.py <笔记.md> <课件.pptx|.pdf> [更多课件…]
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


def norm(s: str) -> str:
    s = re.sub(r"[/…„“”\"✅❌⚪➡→•▪\--]", " ", s)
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
    return out


def main() -> int:
    note = Path(sys.argv[1]).read_text(encoding="utf-8")
    src = norm("\n".join(source_text(Path(p)) for p in sys.argv[2:]))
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
