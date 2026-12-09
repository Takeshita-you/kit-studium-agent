"""集中配置：所有路径都来自 agent.yaml 或环境变量 KIT_AGENT_ROOT，不写死在代码里。"""
import os
from pathlib import Path

import yaml

ROOT = Path(os.environ.get("KIT_AGENT_ROOT", Path(__file__).resolve().parent))
_cfg_file = ROOT / "agent.yaml"
CFG = yaml.safe_load(_cfg_file.read_text(encoding="utf-8")) if _cfg_file.exists() else {}

DATA_DIR = Path(CFG.get("data_dir") or ROOT / "data")
WORK_DIR = Path(CFG.get("work_dir") or DATA_DIR / "work")
OUTPUT_DIR = Path(CFG.get("output_dir") or DATA_DIR / "outputs")
CACHE_DIR = Path(CFG.get("cache_dir") or DATA_DIR / "cache")
BROWSER_PROFILE = CACHE_DIR / "browser-profile"
KEYRING_NAME = CFG.get("keyring_name", "PFERD-KIT-ILIAS")

STATUS_FILE = WORK_DIR / "run_status.json"
TFA_FLAG = WORK_DIR / "tfa_timeout.flag"
DISCOVER_DIR = WORK_DIR / "pferd-discover"
FOUND_LINKS = WORK_DIR / "ilias_course_links.json"
SUMMARY_FILE = OUTPUT_DIR / CFG.get("summary_name", "daily_update.md")

for _d in (WORK_DIR, OUTPUT_DIR, CACHE_DIR):
    _d.mkdir(parents=True, exist_ok=True)
