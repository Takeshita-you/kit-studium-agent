"""由 courses.yaml 生成 PFERD 配置 pferd.cfg（不含任何密码）。"""
from pathlib import Path

import json

import yaml

HERE = Path(__file__).resolve().parent
from settings import DISCOVER_DIR, KEYRING_NAME, WORK_DIR
SUPERSEDED = WORK_DIR / "superseded.json"
cfg = yaml.safe_load((HERE / "courses.yaml").read_text(encoding="utf-8"))
s = cfg["sync"]
# dedupe_versions.py 已移到回收站的旧版本：让 PFERD 忽略它们，ILIAS 上旧版仍在也不会再下载
superseded = json.loads(SUPERSEDED.read_text(encoding="utf-8")) if SUPERSEDED.exists() else []

lines = [
    "# 由 build_config.py 生成，请改 courses.yaml 后重新生成",
    "[DEFAULT]",
    f"working_dir = {HERE}",
    "share_cookies = yes",
    "check_for_updates = no",
    "",
    "[auth:kit]",
    "type = keyring",
    f"keyring_name = {KEYRING_NAME}",
]
if cfg.get("kit_username"):
    lines.append(f"username = {cfg['kit_username']}")
lines += [
    "",
    "# 只读取课程列表（pferd_run.py discover 会替换其抓取逻辑），同时保存登录 cookie 供其他课程共享",
    "[crawl:discover]",
    "type = kit-ilias-web",
    "auth = auth:kit",
    "target = desktop",
    f"output_dir = {DISCOVER_DIR}",
    "videos = no",
    "forums = no",
    "",
]

for c in cfg["courses"]:
    if not c.get("ref_id"):
        continue
    lines += [
        f"[crawl:{c['module']}]",
        "type = kit-ilias-web",
        "auth = auth:kit",
        f"target = {c['ref_id']}",
        f"output_dir = {Path(c['folder']) / '_ILIAS'}",
        "videos = no",
        "forums = no",
        "links = internet-shortcut",
        f"tasks = {s['tasks']}",
        f"downloads = {s['downloads']}",
        f"task_delay = {s['task_delay']}",
        "redownload = never-smart",
        "on_conflict = local-first",
        "windows_paths = yes",
    ]
    ignore = sorted({x["old"].split("/", 1)[1] for x in superseded
                     if str(x.get("course")) == str(c["module"]) and x.get("recycled") and x["old"].startswith("_ILIAS/")})
    if ignore:
        # 路径相对 _ILIAS；json.dumps 生成 PFERD 可解析的带引号字符串
        lines.append("transform =")
        lines += [f"  {json.dumps(r, ensure_ascii=False)} -exact-> !" for r in ignore]
    lines.append("")

(HERE / "pferd.cfg").write_text("\n".join(lines), encoding="utf-8")
print("已生成", HERE / "pferd.cfg")
