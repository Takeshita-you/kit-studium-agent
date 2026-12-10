"""生成离线笔记阅读页（单个 HTML，双击即可在浏览器打开，不联网）。

扫描每门课 <folder>\\_course\\notes\\*.md，用 markdown-it 渲染（表格、加粗、列表），写成一个 HTML：
  左侧：按课程分组的目录（日期 + 标题 + front matter 的 summary；最近 7 天新写的标 🆕）
  右侧：笔记全文；顶部搜索框（纯前端过滤 + 高亮）
  每篇附 file:/// 链接：打开原 .md、打开课件、打开课件所在文件夹（路径已 URL 编码）
默认显示最新一篇；地址栏 #<id> 可直接定位某篇。只读笔记，只写这一个 HTML。

用法：
  python build_reader.py                  # 生成阅读页
  python build_reader.py --uri <文件>     # 只打印该文件的 file:/// 链接（给卡片用，编码正确）
"""
import argparse
import datetime as dt
import hashlib
import html
import re
import sys
from pathlib import Path

import yaml
from markdown_it import MarkdownIt

from build_index import front_matter, note_date, read, strip_md

HERE = Path(__file__).resolve().parent
NEW_DAYS = 7

try:                                   # 通用版：路径来自 settings.py / agent.yaml
    from settings import CFG, OUTPUT_DIR
    DEFAULT_OUT = OUTPUT_DIR / CFG.get("reader_name", "course_notes.html")
except ImportError:                    # 本机版：<claude>\outputs\kit-agent\课程笔记.html
    DEFAULT_OUT = HERE.parents[1] / "outputs" / "kit-agent" / "课程笔记.html"

MD = MarkdownIt("commonmark", {"breaks": True, "html": False}).enable(["table", "strikethrough"])


def uri(p: Path) -> str:
    """Windows 路径 → file:///D:/... ，空格和中文等按 UTF-8 百分号编码。"""
    return Path(p).resolve().as_uri()


def created(p: Path) -> dt.datetime:
    st = p.stat()
    return dt.datetime.fromtimestamp(getattr(st, "st_birthtime", st.st_mtime))


def note_title(body: str, stem: str) -> str:
    m = re.search(r"^# (.+)$", body, re.M)
    return strip_md(m.group(1)) if m else stem


def render(body: str) -> str:
    out = MD.render(body)
    return out.replace("<table>", '<div class="tbl"><table>').replace("</table>", "</table></div>")


def collect(cfg_path: Path) -> list[dict]:
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    now = dt.datetime.now()
    groups = []
    for c in cfg.get("courses", []):
        root = Path(c["folder"])
        course_dir = root / "_course"
        notes_dir = course_dir / "notes"
        items = []
        for p in sorted(notes_dir.glob("*.md")) if notes_dir.exists() else []:
            meta, body = front_matter(read(p))
            src = meta.get("source")
            src_path = (root / str(src)) if src else None
            if src_path and not src_path.exists() and Path(str(src)).is_absolute():
                src_path = Path(str(src))
            kw = meta.get("keywords") or []
            born = created(p)
            items.append({
                "id": "n" + hashlib.md5(str(p).lower().encode("utf-8")).hexdigest()[:10],
                "title": note_title(body, p.stem),
                "date": note_date(p, meta),
                "summary": str(meta.get("summary") or ""),
                "keywords": ", ".join(map(str, kw)) if isinstance(kw, list) else str(kw),
                "new": (now - born).days < NEW_DAYS,
                "born": born,
                "md": uri(p),
                "src": uri(src_path) if src_path and src_path.exists() else "",
                "src_dir": uri(src_path.parent) if src_path and src_path.parent.exists() else "",
                "src_name": src_path.name if src_path else "",
                "html": render(body),
            })
        items.sort(key=lambda n: (n["date"].rstrip("*"), n["born"]), reverse=True)
        links = [(name, uri(course_dir / name)) for name in ("MEMORY.md", "INDEX.md", "GLOSSARY.md")
                 if (course_dir / name).exists()]
        groups.append({"title": c.get("title", root.name), "items": items, "links": links})
    return groups


def page(groups: list[dict]) -> str:
    e = html.escape
    all_items = [n for g in groups for n in g["items"]]
    latest = max(all_items, key=lambda n: (n["date"].rstrip("*"), n["born"]))["id"] if all_items else ""
    nav, arts = [], []
    for g in groups:
        links = " · ".join(f'<a href="{e(u)}">{e(n)}</a>' for n, u in g["links"])
        nav.append(f'<section class="grp"><h2>{e(g["title"])} <span class="cnt">{len(g["items"])}</span></h2>'
                   + (f'<div class="glinks">{links}</div>' if links else ""))
        if not g["items"]:
            nav.append('<p class="empty">还没有笔记</p>')
        for n in g["items"]:
            nav.append(
                f'<a class="item" href="#{n["id"]}" data-id="{n["id"]}">'
                f'<span class="meta">{e(n["date"])}{" <b class=new>🆕</b>" if n["new"] else ""}</span>'
                f'<span class="t">{e(n["title"])}</span>'
                + (f'<span class="s">{e(n["summary"])}</span>' if n["summary"] else "")
                + (f'<span class="k">{e(n["keywords"])}</span>' if n["keywords"] else "")
                + "</a>")
            bar = [f'<a href="{e(n["md"])}">📄 打开原 .md</a>']
            if n["src"]:
                bar.append(f'<a href="{e(n["src"])}" title="{e(n["src_name"])}">📑 打开课件</a>')
            if n["src_dir"]:
                bar.append(f'<a href="{e(n["src_dir"])}">📁 打开课件所在文件夹</a>')
            arts.append(
                f'<article id="{n["id"]}" hidden>'
                f'<div class="head"><span class="course">{e(g["title"])}</span> · {e(n["date"])}'
                f'{" · 🆕 最近 7 天新写" if n["new"] else ""}</div>'
                f'<div class="bar">{" ".join(bar)}</div>'
                + (f'<p class="sum">{e(n["summary"])}</p>' if n["summary"] else "")
                + f'<div class="md">{n["html"]}</div></article>')
        nav.append("</section>")
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    empty = "" if all_items else '<p class="empty big">还没有任何笔记。每日讲解任务写出笔记后，这里会自动更新。</p>'
    return TEMPLATE.replace("{{STAMP}}", stamp).replace("{{COUNT}}", str(len(all_items))) \
        .replace("{{LATEST}}", latest).replace("{{NAV}}", "\n".join(nav)) \
        .replace("{{ARTICLES}}", empty + "\n".join(arts))


def build_reader(cfg_path: Path | str = HERE / "courses.yaml", out: Path | str = DEFAULT_OUT) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page(collect(Path(cfg_path))), encoding="utf-8")
    return out


TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>KIT 课程笔记</title>
<style>
:root{--bg:#f6f7f9;--panel:#fff;--line:#e3e6eb;--ink:#1d2330;--mute:#6b7280;--acc:#1f5fbf;--accbg:#e8f0fc;--q:#0f2f66}
*{box-sizing:border-box}
html,body{margin:0;height:100%}
body{font-family:"Microsoft YaHei UI","Microsoft YaHei","PingFang SC","Noto Sans CJK SC","Segoe UI",system-ui,sans-serif,"Segoe UI Emoji","Apple Color Emoji";
 color:var(--ink);background:var(--bg);display:grid;grid-template-rows:auto 1fr;grid-template-columns:340px 1fr;
 grid-template-areas:"top top" "nav main"}
header{grid-area:top;display:flex;align-items:center;gap:16px;padding:10px 18px;background:var(--panel);border-bottom:1px solid var(--line)}
header h1{font-size:17px;margin:0;white-space:nowrap}
header .info{color:var(--mute);font-size:12px;white-space:nowrap}
#q{flex:1;max-width:520px;padding:7px 12px;border:1px solid var(--line);border-radius:8px;font:inherit;font-size:14px}
#q:focus{outline:2px solid var(--accbg);border-color:var(--acc)}
#hits{color:var(--mute);font-size:12px;white-space:nowrap}
nav{grid-area:nav;overflow-y:auto;background:var(--panel);border-right:1px solid var(--line);padding:6px 0 30px}
.grp h2{font-size:13px;margin:14px 14px 4px;color:var(--mute);letter-spacing:.02em}
.cnt{font-weight:400;background:var(--bg);border-radius:9px;padding:0 7px;margin-left:4px}
.glinks{font-size:12px;margin:0 14px 6px}.glinks a{color:var(--mute)}
.item{display:block;padding:8px 14px 9px;margin:2px 6px;border-radius:8px;color:inherit;text-decoration:none;border:1px solid transparent}
.item:hover{background:var(--bg)}
.item.on{background:var(--accbg);border-color:#c9dbf7}
.item .meta{display:block;font-size:12px;color:var(--mute)}
.item .t{display:block;font-weight:600;font-size:14px;line-height:1.35;margin:2px 0}
.item .s{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;font-size:12.5px;color:#444;line-height:1.45}
.item .k{display:block;font-size:11.5px;color:var(--mute);margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.new{font-weight:400}
.empty{color:var(--mute);font-size:13px;margin:4px 20px}.empty.big{font-size:15px;margin:40px}
main{grid-area:main;overflow-y:auto}
article{max-width:960px;margin:0 auto;padding:22px 34px 80px}
.head{font-size:13px;color:var(--mute)}.course{color:var(--acc);font-weight:600}
.bar{margin:8px 0 4px;display:flex;flex-wrap:wrap;gap:8px}
.bar a{font-size:13px;padding:4px 10px;border:1px solid var(--line);border-radius:7px;background:var(--panel);color:var(--ink);text-decoration:none}
.bar a:hover{border-color:var(--acc);color:var(--acc)}
.sum{background:var(--panel);border-left:4px solid var(--acc);padding:8px 12px;border-radius:0 8px 8px 0;font-size:14px;color:#333}
.md{font-size:15.5px;line-height:1.75}
.md h1{font-size:24px;line-height:1.35;margin:18px 0 12px}
.md h2{font-size:19px;margin:30px 0 10px;padding-bottom:5px;border-bottom:1px solid var(--line)}
.md h3{font-size:16.5px;margin:22px 0 8px}
.md strong{color:var(--q);font-weight:700}
.md blockquote{margin:12px 0;padding:6px 14px;background:#fbf8ee;border-left:4px solid #e2c766;color:#4a4330;border-radius:0 6px 6px 0}
.md blockquote p{margin:4px 0}
.md code{background:#eef0f3;padding:1px 5px;border-radius:4px;font-size:.9em;font-family:Consolas,"Cascadia Mono",monospace;word-break:break-all}
.md pre{background:#eef0f3;padding:10px 14px;border-radius:8px;overflow-x:auto}.md pre code{background:none;padding:0}
.md ul,.md ol{padding-left:1.6em}.md li{margin:3px 0}
.md hr{border:0;border-top:1px solid var(--line);margin:24px 0}
.md a{color:var(--acc)}
.tbl{overflow-x:auto;margin:12px 0}
.md table{border-collapse:collapse;width:100%;font-size:14px;line-height:1.55;background:var(--panel)}
.md th,.md td{border:1px solid #d5d9e0;padding:6px 10px;vertical-align:top;text-align:left}
.md th{background:#eef2f8;font-weight:700}
.md tr:nth-child(even) td{background:#fafbfc}
mark{background:#ffe58a;color:inherit;border-radius:2px}
@media (max-width:820px){body{grid-template-columns:1fr;grid-template-rows:auto 40vh 1fr;grid-template-areas:"top" "nav" "main"}
 header{flex-wrap:wrap}article{padding:16px}}
@media print{header,nav{display:none}body{display:block}main{overflow:visible}}
</style></head>
<body>
<header><h1>📚 KIT 课程笔记</h1>
<input id="q" type="search" placeholder="搜索标题、摘要、关键词、全文…（Ctrl+K）" autocomplete="off">
<span id="hits"></span><span class="info">{{COUNT}} 篇 · 更新于 {{STAMP}}</span></header>
<nav id="nav">
{{NAV}}
</nav>
<main id="main">
{{ARTICLES}}
</main>
<script>
(function(){
  var LATEST = "{{LATEST}}";
  var items = Array.prototype.slice.call(document.querySelectorAll('.item'));
  var text = {};
  items.forEach(function(a){
    var art = document.getElementById(a.dataset.id);
    text[a.dataset.id] = (a.textContent + ' ' + (art ? art.textContent : '')).toLowerCase();
  });
  var cur = null, q = document.getElementById('q'), hits = document.getElementById('hits');
  function show(id){
    var art = document.getElementById(id);
    if(!art) return false;
    if(cur && cur !== art) cur.hidden = true;
    art.hidden = false; cur = art;
    items.forEach(function(a){ a.classList.toggle('on', a.dataset.id === id); });
    var on = document.querySelector('.item.on'); if(on) on.scrollIntoView({block:'nearest'});
    document.getElementById('main').scrollTop = 0;
    highlight();
    return true;
  }
  function route(){ var id = location.hash.slice(1); if(!show(id) && LATEST) show(LATEST); }
  function terms(){ return q.value.toLowerCase().split(/\s+/).filter(Boolean); }
  function unmark(root){
    Array.prototype.slice.call(root.querySelectorAll('mark')).forEach(function(m){
      m.replaceWith(document.createTextNode(m.textContent));
    });
    root.normalize();
  }
  function highlight(){
    if(!cur) return;
    unmark(cur);
    var ts = terms(); if(!ts.length) return;
    var re = new RegExp('(' + ts.map(function(t){return t.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');}).join('|') + ')', 'gi');
    var walk = document.createTreeWalker(cur, NodeFilter.SHOW_TEXT, null), nodes = [], n;
    while((n = walk.nextNode())) if(re.test(n.nodeValue)) nodes.push(n);
    var first = null;
    nodes.forEach(function(node){
      var frag = document.createDocumentFragment(), parts = node.nodeValue.split(re);
      parts.forEach(function(p, i){
        if(i % 2){ var m = document.createElement('mark'); m.textContent = p; frag.appendChild(m); if(!first) first = m; }
        else if(p) frag.appendChild(document.createTextNode(p));
      });
      node.parentNode.replaceChild(frag, node);
    });
    if(first) first.scrollIntoView({block:'center'});
  }
  function filter(){
    var ts = terms(), shown = 0;
    items.forEach(function(a){
      var ok = ts.every(function(t){ return text[a.dataset.id].indexOf(t) >= 0; });
      a.style.display = ok ? '' : 'none'; if(ok) shown++;
    });
    Array.prototype.slice.call(document.querySelectorAll('.grp')).forEach(function(g){
      g.style.display = (!ts.length || g.querySelector('.item:not([style*="none"])')) ? '' : 'none';
    });
    hits.textContent = ts.length ? ('找到 ' + shown + ' 篇') : '';
    if(ts.length && shown && (!cur || items.every(function(a){ return a.dataset.id !== cur.id || a.style.display === 'none'; }))){
      var firstHit = items.filter(function(a){ return a.style.display !== 'none'; })[0];
      if(firstHit){ location.hash = firstHit.dataset.id; return; }
    }
    highlight();
  }
  var timer; q.addEventListener('input', function(){ clearTimeout(timer); timer = setTimeout(filter, 150); });
  q.addEventListener('keydown', function(e){ if(e.key === 'Escape'){ q.value = ''; filter(); } });
  document.addEventListener('keydown', function(e){
    if((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k'){ e.preventDefault(); q.focus(); q.select(); }
  });
  window.addEventListener('hashchange', route);
  route();
})();
</script>
</body></html>
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(HERE / "courses.yaml"))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--uri", nargs="+", help="只打印这些文件的 file:/// 链接，不生成阅读页")
    args = ap.parse_args()
    if args.uri:
        for f in args.uri:
            print(uri(Path(f)))
        return 0
    out = build_reader(args.config, args.out)
    print(f"阅读页：{out}")
    print(f"链接：{uri(out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
