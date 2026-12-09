"""第 0 阶段：登录实测（只读）。

打开一个独立的 Chromium 窗口，由用户本人登录 KIT（含 2FA）。
登录状态只保存在 D 盘的浏览器配置目录里，本脚本不读取、不保存任何密码。
只打开页面、读取可见文本，不点击任何报名/加入/提交按钮。
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from settings import BROWSER_PROFILE as PROFILE, WORK_DIR
OUT = WORK_DIR / "probe"

ILIAS_LOGIN = "https://ilias.studium.kit.edu/login.php?cmd=force_login"
ILIAS_MEMBERSHIP = "https://ilias.studium.kit.edu/ilias.php?baseClass=ilmembershipoverviewgui"
ILIAS_DASHBOARD = "https://ilias.studium.kit.edu/ilias.php?baseClass=ildashboardgui"
# campus.kit.edu (CAS) 自 2026-09 起仅限 KIT 内网；学生服务在 campus.studium.kit.edu
CAMPUS = "https://campus.studium.kit.edu/"

TIMEOUT_S = 600
HINT = "【请在此窗口登录 KIT 账号】"

TITLE_SCRIPT = """
(() => {
  const hint = %r;
  const fix = () => { if (!document.title.startsWith(hint)) document.title = hint + ' ' + document.title; };
  setInterval(fix, 1000);
  document.addEventListener('DOMContentLoaded', fix);
})();
""" % HINT


def say(msg: str) -> None:
    print(msg, flush=True)


def ilias_logged_in(context) -> bool:
    try:
        r = context.request.get(ILIAS_DASHBOARD, timeout=30000)
    except Exception:
        return False
    final = r.url
    if not (r.ok and "ilias.studium.kit.edu" in final and "login.php" not in final):
        return False
    body = r.text()
    return "force_login" not in body and "Lokale ILIAS-Anmeldung" not in body


def visible_text(page) -> str:
    for sel in ("main", "#il_center_col", "body"):
        loc = page.locator(sel)
        if loc.count():
            return loc.first.inner_text(timeout=15000)
    return ""


def save(name: str, text: str) -> None:
    p = OUT / name
    p.write_text(text, encoding="utf-8")
    say(f"  已保存 {p}（{len(text)} 字符）")


def wait_campus_login(page) -> bool:
    deadline = time.time() + TIMEOUT_S
    stable = 0
    while time.time() < deadline:
        url = page.url
        on_campus = url.startswith("https://campus.studium.kit.edu")
        has_pw = False
        try:
            has_pw = page.locator("input[type=password]").count() > 0
        except Exception:
            pass
        stable = stable + 1 if (on_campus and not has_pw) else 0
        if stable >= 3:
            return True
        time.sleep(2)
    return False


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    PROFILE.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        context = pw.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE), headless=False, locale="de-DE",
            viewport={"width": 1280, "height": 900},
        )
        context.add_init_script(TITLE_SCRIPT)
        page = context.pages[0] if context.pages else context.new_page()

        # ---- ILIAS ----
        if ilias_logged_in(context):
            say("ILIAS：配置里已有有效登录状态。")
        else:
            page.goto(ILIAS_LOGIN)
            say("=" * 60)
            say(HINT + " ILIAS：请在弹出的 Chromium 窗口里登录（含 2FA），最多等待 10 分钟。")
            say("=" * 60)
            deadline = time.time() + TIMEOUT_S
            while not ilias_logged_in(context):
                if time.time() > deadline:
                    say("超时：10 分钟内未检测到 ILIAS 登录。")
                    context.close()
                    return 2
                time.sleep(5)
            say("ILIAS：已检测到登录。")

        for name, url in (("ilias_membership.txt", ILIAS_MEMBERSHIP),
                          ("ilias_dashboard.txt", ILIAS_DASHBOARD)):
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_load_state("networkidle", timeout=30000)
            save(name, f"URL: {page.url}\nTITLE: {page.title()}\n\n" + visible_text(page))

        # ---- KIT Campus ----
        page.goto(CAMPUS, wait_until="domcontentloaded")
        say("=" * 60)
        say(HINT + " Campus：如果窗口要求登录，请在窗口里登录；无需登录则会自动继续。")
        say("=" * 60)
        if not wait_campus_login(page):
            say("超时：Campus 未能进入首页。")
            context.close()
            return 3
        try:
            page.wait_for_load_state("networkidle", timeout=30000)
        except Exception:
            pass
        save("campus_home.txt", f"URL: {page.url}\nTITLE: {page.title()}\n\n" + visible_text(page))

        links = page.evaluate("""() => {
          const pick = (root) => Array.from(root.querySelectorAll('a[href]'));
          let navs = Array.from(document.querySelectorAll('nav, header, [role=navigation], .navigation, #navigation, .menu'));
          let anchors = navs.flatMap(pick);
          const scope = anchors.length ? 'nav' : 'all';
          if (!anchors.length) anchors = pick(document);
          const seen = new Set(); const out = [];
          for (const a of anchors) {
            const t = (a.innerText || a.title || '').replace(/\\s+/g, ' ').trim();
            const k = t + '\\t' + a.href;
            if (!seen.has(k)) { seen.add(k); out.push(k); }
          }
          return {scope, out};
        }""")
        save("campus_links.txt",
             f"# scope: {links['scope']}  (文字<TAB>URL)\n" + "\n".join(links["out"]) + "\n")

        context.close()
    say("完成。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
