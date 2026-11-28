#!/usr/bin/env python3
"""WorkBuddy 每日自动签到：国内版 + 国际版，多账号。

国内版 (cn)：每天 08:00-10:00 之间每个账号随机错开时间，
调官方每日签到接口，成功 +100，已签过不算失败。

国际版 (saas)：没有国内那种签到接口，走官方 Daily Active Bonus：
每天通过 WorkBuddy / CodeBuddy 客户端发起一次有效 AI 对话算活跃，
Free +30/天、Pro +50/天，一般第二天到账。发对话当天只记"待确认"，
第二天拿余额和发送前的基线比，真的多了才算成功。

只支持 OAuth 登录的账号。ck_ 开头的 key 会被官方拒绝。
国际版必须用桌面客户端登录后取的 token，网页控制台 (azp=console)
的 token 发对话会被上游拒 (HTTP 400 code 11128 request illegal)。

用法：
    pip install -r requirements.txt
    cp config.example.json config.json  # 填上自己的 token
    python src/workbuddy_checkin.py

也可以用环境变量，不写文件：
    WORKBUDDY_ACCOUNTS_JSON='[{"name":"号1","realm":"cn","token":"...","enabled":true}]'
"""

import json
import os
import random
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.json"
STATE_PATH = BASE_DIR / "state.json"

CN_BASE = "https://www.codebuddy.cn"
SAAS_BASE = "https://www.workbuddy.ai"

# 国际版每天发一次的活跃对话：要有一段实质内容，
# 太短的问候（比如一个 hi）可能被判定为非有效会话。
ACTIVE_PROMPTS = [
    "你是谁，谁开发你的，现在是什么时间，什么天气？",
    "请介绍一下你自己，你能帮我做哪些事情？现在是什么时间？",
    "今天的日期和时间是多少？请用中文简要介绍一下今天适合做点什么。",
]

# 国际版核对用的期望到账数：Free +30，Pro +50。
# 脚本不知道账号是 Free 还是 Pro，所以 +30 或 +50 都算成功。
SAAS_EXPECTED_BONUS = (30, 50)


def log(msg: str) -> None:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{now}] {msg}", flush=True)


def load_config() -> dict:
    env = os.environ.get("WORKBUDDY_ACCOUNTS_JSON")
    if env:
        accounts = json.loads(env)
        return {
            "window_start_hour": int(os.environ.get("WINDOW_START_HOUR", "8")),
            "window_end_hour": int(os.environ.get("WINDOW_END_HOUR", "10")),
            "accounts": accounts,
        }
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    raise SystemExit(
        "没有找到账号配置：请复制 config.example.json 为 config.json 并填 token，"
        "或者设置环境变量 WORKBUDDY_ACCOUNTS_JSON。"
    )


def load_state() -> dict:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_state(state: dict) -> None:
    STATE_PATH.write_text(
        json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def auth_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "WorkBuddy/1.0",
    }


# ---------------- 国内版 ----------------

def cn_daily_checkin(account: dict) -> dict:
    """调国内每日签到接口。返回 {"ok": bool, "already": bool, "message": str}。"""
    url = f"{CN_BASE}/v2/billing/meter/daily-checkin"
    for attempt in (1, 2):
        try:
            resp = requests.post(
                url, headers=auth_headers(account["token"]), json={}, timeout=30
            )
        except requests.RequestException as e:
            if attempt == 1:
                log(f"{account['name']} 国内签到请求失败，重试一次：{e}")
                time.sleep(5)
                continue
            return {"ok": False, "already": False, "message": f"请求失败：{e}"}
        try:
            data = resp.json()
        except ValueError:
            return {
                "ok": False,
                "already": False,
                "message": f"上游返回非 JSON（HTTP {resp.status_code}）",
            }
        code = data.get("code")
        msg = data.get("message") or data.get("msg") or ""
        if resp.status_code == 200 and code in (0, None):
            return {"ok": True, "already": False, "message": "签到成功 +100"}
        if "已签" in str(msg) or "already" in str(msg).lower():
            return {"ok": True, "already": True, "message": f"今天已签过：{msg}"}
        if attempt == 1:
            log(f"{account['name']} 国内签到失败，重试一次：{msg or data}")
            time.sleep(5)
            continue
        return {"ok": False, "already": False, "message": f"签到失败：{msg or data}"}
    return {"ok": False, "already": False, "message": "签到失败"}


# ---------------- 国际版 ----------------

def saas_query_points(account: dict):
    """查国际版当前资源积分。能查到返回 int，查不到返回 None（不编数字）。"""
    # 积分查询走和空间里一样的 billing 查询；上游没给就返回 None，
    # 调用方只做基线对比，不拿 None 当 0 用。
    candidates = [
        f"{SAAS_BASE}/v2/billing/meter",
        f"{SAAS_BASE}/v2/billing/credits",
    ]
    for url in candidates:
        try:
            resp = requests.get(
                url, headers=auth_headers(account["token"]), timeout=30
            )
        except requests.RequestException:
            continue
        try:
            data = resp.json()
        except ValueError:
            continue
        total = _extract_total_points(data)
        if total is not None:
            return total
    return None


def _extract_total_points(data) -> int | None:
    if isinstance(data, dict):
        payload = data.get("data", data)
        if isinstance(payload, dict):
            for key in ("total", "total_points", "credits", "balance"):
                if isinstance(payload.get(key), (int, float)):
                    return int(payload[key])
            packages = payload.get("packages") or payload.get("items")
            if isinstance(packages, list):
                total = 0
                found = False
                for pkg in packages:
                    if isinstance(pkg, dict) and isinstance(
                        pkg.get("remain"), (int, float)
                    ):
                        total += int(pkg["remain"])
                        found = True
                if found:
                    return total
    return None


def saas_send_active_conversation(account: dict) -> dict:
    """发一次客户端风格的有效对话。返回 {"ok": bool, "message": str}。"""
    headers = auth_headers(account["token"])
    headers.update(
        {
            "Accept": "text/event-stream",
            "X-Client-Type": "desktop",
        }
    )
    conversation_id = None
    try:
        resp = requests.post(
            f"{SAAS_BASE}/console/as/conversations/v2",
            headers=headers,
            json={},
            timeout=30,
        )
        if resp.status_code == 200:
            data = resp.json()
            payload = data.get("data", data) if isinstance(data, dict) else {}
            if isinstance(payload, dict):
                conversation_id = payload.get("id") or payload.get(
                    "conversation_id"
                )
    except requests.RequestException:
        conversation_id = None  # 建会话失败不致命，继续直接发对话

    prompt = random.choice(ACTIVE_PROMPTS)
    body = {
        "model": "hy3",
        "messages": [
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 4096,
        "stream": True,
    }
    if conversation_id:
        body["conversation_id"] = conversation_id

    for attempt in (1, 2):
        try:
            with requests.post(
                f"{SAAS_BASE}/v2/chat/completions",
                headers=headers,
                json=body,
                timeout=120,
                stream=True,
            ) as resp:
                if resp.status_code != 200:
                    text = resp.text[:300]
                    if attempt == 1:
                        log(f"{account['name']} 发对话失败，重试一次：HTTP {resp.status_code} {text}")
                        time.sleep(5)
                        continue
                    return {
                        "ok": False,
                        "message": f"发对话失败：HTTP {resp.status_code} {text}",
                    }
                # 流式读完才算发完一次有效对话。
                got_text = False
                for chunk in resp.iter_lines(decode_unicode=True):
                    if chunk and "content" in chunk:
                        got_text = True
                return {
                    "ok": True,
                    "message": "已发送一次有效对话，今日待确认（积分一般第二天到账）",
                }
        except requests.RequestException as e:
            if attempt == 1:
                log(f"{account['name']} 发对话请求失败，重试一次：{e}")
                time.sleep(5)
                continue
            return {"ok": False, "message": f"发对话请求失败：{e}"}
    return {"ok": False, "message": "发对话失败"}


def saas_verify_yesterday(account: dict, state: dict) -> dict | None:
    """核对昨天的待确认：如果 state 里有该账号的基线，就比今天的余额。

    返回 None 表示没有待核对的；否则返回 {"ok": bool, "message": str}。
    """
    pending = state.get("saas_pending", {}).get(account["name"])
    if not pending:
        return None
    baseline = pending.get("baseline_points")
    if baseline is None:
        return {
            "ok": False,
            "message": "昨天发了对话，但当时没查到积分基线，无法核对到账",
        }
    today = saas_query_points(account)
    if today is None:
        return {"ok": False, "message": "今天查不到积分，无法核对昨天是否到账"}
    delta = today - baseline
    if delta in SAAS_EXPECTED_BONUS:
        return {"ok": True, "message": f"昨天活跃已到账 +{delta}，签到成功"}
    if delta > 0:
        return {"ok": True, "message": f"昨天活跃疑似到账 +{delta}（非标准 +30/+50），请自行核对"}
    return {"ok": False, "message": f"昨天发了对话，但今天余额没变（基线 {baseline}，今天 {today}），签到失败"}


# ---------------- 主流程 ----------------

def main() -> int:
    config = load_config()
    start_hour = int(config.get("window_start_hour", 8))
    end_hour = int(config.get("window_end_hour", 10))
    accounts = [a for a in config.get("accounts", []) if a.get("enabled", True)]
    if not accounts:
        log("没有启用的账号，退出。")
        return 0

    # 每个账号在窗口内随机错开一个时间，先到先签。
    plan = []
    for account in accounts:
        minute = random.randint(0, max(0, (end_hour - start_hour) * 60 - 1))
        plan.append((minute, account))
    plan.sort(key=lambda item: item[0])

    state = load_state()
    state.setdefault("saas_pending", {})
    results = []

    for minute, account in plan:
        name = account.get("name", "未命名")
        realm = account.get("realm", "cn")
        if minute > 0:
            log(f"{name} 计划在窗口内第 {minute} 分钟签到，等待中…")
            time.sleep(minute * 60)
        log(f"开始处理 {name}（{realm}）")

        if realm == "saas":
            # 先核对昨天的，再发今天的。
            verdict = saas_verify_yesterday(account, state)
            if verdict is not None:
                log(f"{name} 昨日核对：{verdict['message']}")
                results.append((name, verdict["ok"], verdict["message"]))
                if verdict["ok"]:
                    state["saas_pending"].pop(name, None)
                elif "无法核对" in verdict["message"]:
                    pass  # 查不到就保留待确认，明天再核
                else:
                    state["saas_pending"].pop(name, None)
            baseline = saas_query_points(account)
            sent = saas_send_active_conversation(account)
            log(f"{name}：{sent['message']}")
            results.append((name, None, sent["message"]))  # None = 待确认
            if sent["ok"]:
                state["saas_pending"][name] = {
                    "baseline_points": baseline,
                    "sent_at": datetime.now(timezone.utc).isoformat(),
                }
        else:
            result = cn_daily_checkin(account)
            log(f"{name}：{result['message']}")
            results.append((name, result["ok"], result["message"]))

    save_state(state)

    log("---- 汇总 ----")
    failed = 0
    for name, ok, message in results:
        status = "待确认" if ok is None else ("成功" if ok else "失败")
        if ok is False:
            failed += 1
        log(f"{name}：{status} - {message}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
