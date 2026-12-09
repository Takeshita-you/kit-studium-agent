"""PFERD 包装器。

用法：
  python pferd_run.py discover   # 用 PFERD 的登录读取“我的课程和小组”，把课程 ref_id 写入 courses.yaml
  python pferd_run.py sync       # 生成 pferd.cfg 并同步所有已知 ref_id 的课程

discover 借用 PFERD 的 [crawl:discover]（target = desktop），但把“抓取个人桌面”替换成
“只读取课程列表页并记录链接”，不下载任何东西。登录 cookie 保存在 discover 目录，
share_cookies 使后续课程同步无需再次输入 2FA。
"""
import json
import re
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
from settings import DISCOVER_DIR, FOUND_LINKS as FOUND
MEMBERSHIP = "https://ilias.studium.kit.edu/ilias.php?baseClass=ilmembershipoverviewgui"
REF_RE = re.compile(r"(?:crs[/_]|ref_id=)(\d+)")


def patch_discover() -> None:
    from PFERD.crawl.ilias.ilias_web_crawler import IliasWebCrawler

    async def _discover(self) -> None:
        soup = await self._get_page(MEMBERSHIP, root_page_allowed=True)
        found = []
        for a in soup.soup.find_all("a", href=True):
            text = " ".join(a.get_text(" ").split())
            m = REF_RE.search(a["href"])
            if re.match(r"^\d{7}", text) and m:
                found.append({"title": text, "href": a["href"], "ref_id": int(m.group(1))})
        FOUND.write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"[discover] 找到 {len(found)} 个课程链接 -> {FOUND}")

    IliasWebCrawler._crawl_desktop = _discover


def update_courses_yaml() -> int:
    path = HERE / "courses.yaml"
    text = path.read_text(encoding="utf-8")
    cfg = yaml.safe_load(text)
    found = json.loads(FOUND.read_text(encoding="utf-8-sig")) if FOUND.exists() else []
    n = 0
    for c in cfg["courses"]:
        hit = next((f for f in found if f["title"].startswith(str(c["module"]))), None)
        if hit:
            new = f"https://ilias.studium.kit.edu/goto.php/crs/{hit['ref_id']}"
            text = re.sub(rf"(module: {c['module']}\n(?:.*\n)*?\s*ref_id:) *\S*", rf"\g<1> {hit['ref_id']}", text, count=1)
            text = re.sub(rf"(module: {c['module']}\n(?:.*\n)*?\s*ilias_url:) *.*", rf"\g<1> {new}", text, count=1)
            n += 1
        else:
            print(f"[discover] 未找到 {c['module']} {c['title']}")
    path.write_text(text, encoding="utf-8")
    print(f"[discover] courses.yaml 已更新 {n}/{len(cfg['courses'])} 门课")
    return n


from settings import TFA_FLAG
PROMPT_TIMEOUT_S = 600


def patch_prompt_timeouts() -> None:
    """2FA 码/密码提示 10 分钟无人输入就放弃当天同步（写 tfa_timeout.flag，退出码 3）。不存储任何 TOTP 密钥。"""
    import asyncio
    import os

    import PFERD.auth.keyring as kr
    import PFERD.auth.tfa as tfa
    from PFERD.logging import log
    from PFERD.utils import agetpass, ainput

    async def timed(coro_fn, prompt, what):
        try:
            return await asyncio.wait_for(coro_fn(prompt), PROMPT_TIMEOUT_S)
        except asyncio.TimeoutError:
            TFA_FLAG.parent.mkdir(parents=True, exist_ok=True)
            TFA_FLAG.write_text(what, encoding="utf-8")
            print(f"\n[run] 10 分钟内未输入{what}，今天跳过同步。", flush=True)
            os._exit(3)

    async def tfa_password(self) -> str:
        async with log.exclusive_output():
            return await timed(ainput, "TFA code (2FA 6 位码): ", "2FA 码")

    async def kr_getpass(prompt: str) -> str:
        return await timed(agetpass, prompt, "KIT 密码")

    tfa.TfaAuthenticator.password = tfa_password
    kr.agetpass = kr_getpass


def run_pferd(args: list[str]) -> int:
    from PFERD.__main__ import main
    patch_prompt_timeouts()
    sys.argv = ["pferd", "--config", str(HERE / "pferd.cfg"), *args]
    try:
        main()
    except SystemExit as e:
        return int(e.code or 0)
    return 0


if __name__ == "__main__":
    import build_config  # noqa: F401  生成 pferd.cfg
    mode = sys.argv[1] if len(sys.argv) > 1 else "sync"
    if mode == "discover":
        patch_discover()
        rc = run_pferd(["--crawler", "discover"])
        if rc == 0:
            update_courses_yaml()
        sys.exit(rc)
    sys.exit(run_pferd(["--skip", "discover"]))
