#!/usr/bin/env python3
"""
⛏️ ATF Mining Bot — Full-featured auto mining & task bot for ATF Airdrop.

Features:
  - Auto mining claim + math captcha solver
  - Auto boost (extend mining freeze 24h)
  - Auto repeatable tasks (setiap 4 jam)
  - Auto one-time tasks (youtube, twitter, telegram)
  - Multi-akun support
  - Per-account proxy (SOCKS5)
  - Telegram notifications
  - Persistent state (resume setelah restart)

Setup:
  1. pip install -r requirements.txt
  2. Edit config/settings.yaml
  3. Login akun: python3 bot.py --setup
  4. Jalankan: python3 bot.py

Author: @xyro690
Referral: https://t.me/ATF_AIRDROP_bot?start=r_6700695201
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
import re
import time
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, parse_qs

import httpx
import yaml
from telethon import TelegramClient
from telethon.tl.functions.channels import JoinChannelRequest
from telethon.tl.functions.messages import RequestWebViewRequest
from telethon.tl.types import KeyboardButtonWebView

# ══════════════════════════════════════════════════════════════
#  CONFIG
# ══════════════════════════════════════════════════════════════

CONFIG_PATH = Path(__file__).parent / "config" / "settings.yaml"


def load_config():
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"Config tidak ditemukan: {CONFIG_PATH}\nSalin dari config/settings.yaml.example")
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


CFG = load_config()
API_ID = int(CFG["telegram"]["api_id"])
API_HASH = CFG["telegram"]["api_hash"]
BOT_USERNAME = CFG["bot"]["username"]
BASE_URL = CFG["bot"]["base_url"]
SESSIONS_DIR = Path(__file__).parent / "sessions"
DATA_DIR = Path(__file__).parent / "data"

REPEATABLE_TASKS = CFG["tasks"]["repeatable"]
ONE_TIME_TASKS = CFG["tasks"]["one_time"]
TELEGRAM_CHANNELS = CFG["tasks"].get("telegram_channels", {})
TASK_VERIFY_WAIT = CFG["cycle"]["task_verify_wait"]

# Devices (randomized per akun untuk anti-detection)
DEVICES = [
    ("Samsung Galaxy S22", "SM-S908B", "Android 13", "Chrome/120.0.0.0"),
    ("Samsung Galaxy S23", "SM-S916B", "Android 14", "Chrome/121.0.0.0"),
    ("Google Pixel 7", "Pixel 7", "Android 14", "Chrome/119.0.0.0"),
    ("OnePlus 11", "CPH2451", "Android 13", "Chrome/120.0.0.0"),
    ("Xiaomi 13", "2211133G", "Android 14", "Chrome/121.0.0.0"),
    ("Samsung Galaxy A54", "SM-A546B", "Android 13", "Chrome/118.0.0.0"),
    ("Google Pixel 8", "Pixel 8", "Android 14", "Chrome/122.0.0.0"),
    ("Samsung Galaxy S21", "SM-G991B", "Android 13", "Chrome/117.0.0.0"),
    ("Xiaomi 12", "2201123G", "Android 13", "Chrome/119.0.0.0"),
    ("OnePlus 10 Pro", "NE2213", "Android 13", "Chrome/120.0.0.0"),
    ("Samsung Galaxy Note 20", "SM-N986B", "Android 13", "Chrome/118.0.0.0"),
    ("Google Pixel 6", "Pixel 6", "Android 13", "Chrome/117.0.0.0"),
]


# ══════════════════════════════════════════════════════════════
#  PROXY HELPER
# ══════════════════════════════════════════════════════════════

def make_proxy_url(account_id: str, retry: int = 0) -> str | None:
    proxy_cfg = CFG.get("proxy", {})
    if not proxy_cfg or not proxy_cfg.get("enabled"):
        return None
    host = proxy_cfg.get("host", "us.1024proxy.io")
    port = proxy_cfg.get("port", 3000)
    base_user = proxy_cfg["base_user"]
    password = proxy_cfg["password"]
    seed = f"atf2026:{account_id}" if retry == 0 else f"atf2026:{account_id}:r{retry}"
    sid = hashlib.sha256(seed.encode()).hexdigest()[:8]
    username = f"{base_user}-region-Rand-sid-{sid}-t-5"
    proto = proxy_cfg.get("protocol", "socks5")
    return f"{proto}://{username}:{password}@{host}:{port}"


def get_user_agent(account_id: str) -> str:
    try:
        num = int(account_id.split("_")[-1])
    except (ValueError, IndexError):
        num = 0
    model, code, android, chrome = DEVICES[num % len(DEVICES)]
    return f"Mozilla/5.0 (Linux; {android}; {code}) AppleWebKit/537.36 (KHTML, like Gecko) {chrome} Mobile Safari/537.36"


# ══════════════════════════════════════════════════════════════
#  STATE MANAGER
# ══════════════════════════════════════════════════════════════

@dataclass
class AccountState:
    account_id: str
    last_mining_claim_ts: int = 0
    last_balance: float = 0.0
    last_level: int = 0
    one_time_done: list = field(default_factory=list)
    task_last_claim: dict = field(default_factory=dict)
    cycles_run: int = 0
    last_run_ts: int = 0


class StateManager:
    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def load(self, account_id: str) -> AccountState:
        p = self.base_dir / f"{account_id}.json"
        if p.exists():
            try:
                return AccountState(**json.loads(p.read_text()))
            except Exception:
                pass
        return AccountState(account_id=account_id)

    def save(self, state: AccountState):
        p = self.base_dir / f"{state.account_id}.json"
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(state), indent=2))
        tmp.replace(p)


# ══════════════════════════════════════════════════════════════
#  NOTIFIER (opsional)
# ══════════════════════════════════════════════════════════════

class Notifier:
    def __init__(self):
        self.cfg = CFG.get("notifier", {})
        self.enabled = self.cfg.get("enabled", False)
        if not self.enabled:
            return
        self.token = self.cfg["bot_token"]
        self.chat_id = self.cfg["chat_id"]
        self.http = httpx.AsyncClient(timeout=10)

    async def send(self, text: str):
        if not self.enabled:
            return
        try:
            await self.http.post(
                f"https://api.telegram.org/bot{self.token}/sendMessage",
                json={"chat_id": self.chat_id, "text": text, "parse_mode": "HTML"},
            )
        except Exception:
            pass

    async def notify_mining(self, account_id: str, amount: float, balance: float, level: int):
        await self.send(
            f"⛏️ <b>ATF Mining Claimed</b>\n"
            f"👤 {account_id}\n"
            f"💰 +{amount:.4f} → {balance:.2f} ATF\n"
            f"📊 Level {level}"
        )

    async def notify_tasks(self, account_id: str, tasks: list, balance: float):
        if not tasks:
            return
        lines = [f"✅ <b>ATF Tasks — {account_id}</b>"]
        for t in tasks:
            lines.append(f"• {t['task_id']}: +{t.get('reward', 0)}")
        lines.append(f"💰 Balance: {balance:.2f} ATF")
        await self.send("\n".join(lines))

    async def notify_error(self, account_id: str, error: str):
        await self.send(f"❌ ATF Error [{account_id}]: {error[:200]}")


# ══════════════════════════════════════════════════════════════
#  ATF CLIENT
# ══════════════════════════════════════════════════════════════

class ATFClient:
    """Authenticated HTTP client for ATF mini app."""

    def __init__(self, account_id: str, proxy_url: str | None = None):
        self.account_id = account_id
        self.proxy_url = proxy_url
        self.tg: TelegramClient | None = None
        self.http: httpx.AsyncClient | None = None
        self.init_data_raw: str | None = None
        self.user_obj: dict | None = None
        self.tg_id: int | None = None
        self.device_id: str = str(uuid.uuid4())
        self.tma_token: str | None = None
        self._proxy_retry: int = 0

    async def __aenter__(self):
        # Build Telethon proxy tuple
        proxy = None
        if self.proxy_url:
            import socks
            from urllib.parse import urlparse
            parsed = urlparse(self.proxy_url)
            proxy = (socks.SOCKS5, parsed.hostname, parsed.port, True, parsed.username, parsed.password)

        try:
            num = int(self.account_id.split("_")[-1])
        except (ValueError, IndexError):
            num = 0
        model, code, android, _ = DEVICES[num % len(DEVICES)]

        self.tg = TelegramClient(
            str(SESSIONS_DIR / self.account_id), API_ID, API_HASH,
            device_model=model, system_version=android,
            app_version="10.5.2", lang_code="en", system_lang_code="en-US",
            proxy=proxy,
        )

        # Connect with retry
        last_err = None
        for attempt in range(4):
            try:
                await self.tg.connect()
                last_err = None
                break
            except Exception as e:
                last_err = e
                if self.proxy_url and attempt < 3:
                    self._rotate_proxy()
                await asyncio.sleep(3 * (attempt + 1))
        if last_err:
            await self.tg.disconnect()
            raise RuntimeError(f"Connect failed: {last_err}")

        if not await self.tg.is_user_authorized():
            await self.tg.disconnect()
            raise RuntimeError(f"Session {self.account_id} expired — jalankan --setup")
        return self

    async def __aexit__(self, *args):
        if self.http:
            await self.http.aclose()
        if self.tg:
            await self.tg.disconnect()

    def _rotate_proxy(self):
        self._proxy_retry += 1
        self.proxy_url = make_proxy_url(self.account_id, self._proxy_retry)
        if self.http:
            try:
                loop = asyncio.get_event_loop()
                loop.create_task(self.http.aclose())
            except Exception:
                pass
            self.http = None

    async def fetch_initdata(self):
        bot = await self.tg.get_entity(BOT_USERNAME)

        def _find_webview(messages):
            for msg in messages:
                if not msg.reply_markup:
                    continue
                for row in msg.reply_markup.rows:
                    for btn in row.buttons:
                        if isinstance(btn, KeyboardButtonWebView):
                            return btn
            return None

        msgs = await self.tg.get_messages(bot, limit=20)
        start_btn = _find_webview(msgs) if msgs else None

        if start_btn is None:
            await self.tg.send_message(bot, "/start")
            await asyncio.sleep(2)
            msgs = await self.tg.get_messages(bot, limit=20)
            start_btn = _find_webview(msgs) if msgs else None

        if start_btn is None:
            raise RuntimeError("Tombol WebView tidak ditemukan — bot mungkin ganti UI")

        res = await self.tg(RequestWebViewRequest(
            peer=bot, bot=bot, platform="android",
            from_bot_menu=False, url=start_btn.url,
        ))
        fragment = res.url.split("#", 1)[1] if "#" in res.url else ""
        params = parse_qs(fragment)
        self.init_data_raw = unquote(params["tgWebAppData"][0])
        qs = parse_qs(self.init_data_raw)
        self.user_obj = json.loads(qs["user"][0])
        self.tg_id = self.user_obj["id"]
        self._referer = res.url[:300]
        return self.init_data_raw

    def _make_headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "X-Requested-With": "XMLHttpRequest",
            "X-Telegram-Init-Data": self.init_data_raw,
            "User-Agent": get_user_agent(self.account_id),
            "Origin": "https://atfminers.asloni.online",
            "Referer": getattr(self, "_referer", "https://atfminers.asloni.online/miner/index.html"),
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
        }

    def _body(self, extra: dict | None = None) -> dict:
        b = {"initData": self.init_data_raw, "request_id": str(uuid.uuid4()), "device_id": self.device_id}
        if extra:
            b.update(extra)
        return b

    async def _post(self, action: str, payload: dict | None = None) -> dict:
        url = f"{BASE_URL}/index.php?action={action}&t={int(time.time()*1000)}"
        if not self.http:
            kwargs = {"http2": True, "timeout": 25}
            if self.proxy_url:
                kwargs["proxy"] = self.proxy_url
            self.http = httpx.AsyncClient(**kwargs)

        for attempt in range(3):
            try:
                r = await self.http.post(url, json=self._body(payload), headers=self._make_headers())
                return r.json()
            except Exception as e:
                if attempt < 2:
                    if isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)) and self.proxy_url:
                        self._rotate_proxy()
                    try:
                        await self.http.aclose()
                    except Exception:
                        pass
                    kwargs = {"http2": True, "timeout": 25}
                    if self.proxy_url:
                        kwargs["proxy"] = self.proxy_url
                    self.http = httpx.AsyncClient(**kwargs)
                    await asyncio.sleep(3 * (attempt + 1))
                else:
                    return {"status": "error", "message": str(e), "_is_conn_err": True}
        return {"status": "error", "message": "max retries"}

    async def login(self) -> dict:
        for attempt in range(5):
            if attempt > 0:
                self.init_data_raw = None
                await asyncio.sleep(10 * attempt)
            if not self.init_data_raw:
                await self.fetch_initdata()
            data = await self._post("login", {"tg_id": self.tg_id, "username": self.user_obj.get("username", "")})
            if data.get("status") == "success":
                if data.get("tma_session_token"):
                    self.tma_token = data["tma_session_token"]
                return data
            last_err = data.get("message", "unknown")
            is_rate = "busy" in last_err.lower() or "wait" in last_err.lower()
            if is_rate and attempt < 4:
                await asyncio.sleep(8 * (attempt + 1) + random.uniform(0, 4))
                continue
            elif not data.get("_is_conn_err"):
                break
        raise RuntimeError(f"Login failed: {last_err}")

    # ── Mining ──

    async def claim_mining(self, preview: float) -> dict:
        return await self._post("claim", {"tg_id": self.tg_id, "claim_preview": round(preview, 4)})

    async def get_math_challenge(self, scope: str = "start_mine") -> dict:
        return await self._post("get_math_challenge", {"tg_id": self.tg_id, "scope": scope})

    async def start_mine(self, challenge_id: str, answer: str) -> dict:
        return await self._post("start_mine", {"tg_id": self.tg_id, "math_challenge_id": challenge_id, "math_answer": answer})

    async def activate_boost(self, display_preview: float = 0.0) -> dict:
        return await self._post("activate_boost", {"tg_id": self.tg_id, "display_preview": round(display_preview, 4)})

    async def claim_mining_with_restart(self, claim_preview: float) -> dict:
        claim = await self.claim_mining(claim_preview)
        if claim.get("status") != "success":
            return {"status": "error", "step": "claim", "data": claim}

        ch = await self.get_math_challenge("start_mine")
        if ch.get("status") != "success":
            return {"status": "error", "step": "get_math", "data": ch, "claim": claim}

        q = ch.get("question", "")
        m = re.match(r"\s*(-?\d+)\s*([+\-*x×])\s*(-?\d+)", q)
        if not m:
            return {"status": "error", "step": "parse_math", "question": q, "claim": claim}
        a, op, b = int(m.group(1)), m.group(2), int(m.group(3))
        ans = a + b if op == "+" else (a - b if op == "-" else a * b)

        sm = await self.start_mine(ch["challenge_id"], str(ans))
        if sm.get("status") != "success":
            return {"status": "error", "step": "start_mine", "data": sm, "claim": claim}
        return {"status": "success", "claim": claim, "start_mine": sm}

    async def start_mining_only(self) -> dict:
        ch = await self.get_math_challenge("start_mine")
        if ch.get("status") != "success":
            return {"status": "error", "step": "get_math", "data": ch}
        q = ch.get("question", "")
        m = re.match(r"\s*(-?\d+)\s*([+\-*x×])\s*(-?\d+)", q)
        if not m:
            return {"status": "error", "step": "parse_math", "question": q}
        a, op, b = int(m.group(1)), m.group(2), int(m.group(3))
        ans = a + b if op == "+" else (a - b if op == "-" else a * b)
        sm = await self.start_mine(ch["challenge_id"], str(ans))
        if sm.get("status") != "success":
            return {"status": "error", "step": "start_mine", "data": sm}
        return {"status": "success", "start_mine": sm}

    async def boost_until_target(self, target_hours: float = 24.0, max_boosts: int = 8) -> dict:
        result = {"boosts_done": 0, "target_reached": False, "errors": []}
        try:
            login = await self.login()
            user = login["user"]
        except Exception as e:
            result["errors"].append(f"login: {e}")
            return result

        last_start = int(user.get("last_mining_start") or 0)
        if last_start == 0:
            return result

        now = int(time.time())
        freezes_at = int(user.get("mining_freezes_at") or 0)
        if freezes_at > 0 and now >= freezes_at:
            return result
        target = now + int(target_hours * 3600)
        if freezes_at >= target:
            result["target_reached"] = True
            return result

        for i in range(max_boosts):
            preview = float(user.get("pending_reward", 0))
            resp = await self.activate_boost(preview)
            if resp.get("status") != "success":
                break
            result["boosts_done"] += 1
            new_freeze = int(resp.get("mining_freezes_at") or 0)
            aw = resp.get("abuse_watch")
            if aw and int(aw.get("temporary_ban_until") or 0) > 0:
                break
            if new_freeze >= target:
                result["target_reached"] = True
                break
            user = {**user, "pending_reward": resp.get("pending_reward", preview)}
            if i < max_boosts - 1:
                await asyncio.sleep(10)
        return result

    # ── Tasks ──

    async def start_task(self, task_id: str) -> dict:
        return await self._post("start_task", {"tg_id": self.tg_id, "task_id": task_id, "client_started_at": int(time.time())})

    async def claim_task(self, task_id: str) -> dict:
        return await self._post("claim_task", {"tg_id": self.tg_id, "task_id": task_id})

    async def join_channel(self, channel: str) -> bool:
        try:
            entity = await self.tg.get_entity(channel)
            await self.tg(JoinChannelRequest(entity))
            return True
        except Exception as e:
            if "already" in str(e).lower():
                return True
            return False


# ══════════════════════════════════════════════════════════════
#  ACCOUNT CYCLE
# ══════════════════════════════════════════════════════════════

async def run_account_cycle(
    account_id: str,
    state_mgr: StateManager,
    notifier: Notifier | None = None,
) -> dict:
    state = state_mgr.load(account_id)
    now = int(time.time())
    summary = {
        "account_id": account_id, "mining_claimed": False, "mining_amount": 0.0,
        "tasks_claimed": [], "tasks_failed": [], "errors": [],
        "balance_before": 0.0, "balance_after": 0.0, "level": 0,
    }

    try:
        proxy_url = make_proxy_url(account_id)
        async with ATFClient(account_id, proxy_url=proxy_url) as client:
            login = await client.login()
            user = login["user"]
            cooldowns = login.get("task_cooldowns", {}) or {}

            balance_before = float(user["mined_balance"])
            pending = float(user.get("pending_reward", 0))
            summary["balance_before"] = balance_before
            summary["level"] = int(user.get("miner_level", 0))

            print(f"\n[{account_id}] Balance: {balance_before:.2f} ATF | Pending: {pending:.2f} | L{summary['level']}")

            # ── Mining ──
            mining_freezes_at = int(user.get("mining_freezes_at") or login.get("mining_freezes_at") or 0)
            cycle_frozen = mining_freezes_at > 0 and now >= mining_freezes_at
            cycle_near_freeze = mining_freezes_at > 0 and (mining_freezes_at - now) <= 1800
            mining_never_started = mining_freezes_at == 0 and pending == 0
            should_claim = cycle_frozen or cycle_near_freeze or pending >= 5.0

            if mining_never_started and not should_claim:
                result = await client.start_mining_only()
                if result.get("status") == "success":
                    summary["mining_claimed"] = True
                    print(f"  ⛏️ Mining dimulai!")

            if should_claim:
                result = await client.claim_mining_with_restart(pending)
                if result.get("status") == "success":
                    summary["mining_claimed"] = True
                    summary["mining_amount"] = float(result["claim"].get("claimed_amount", 0))
                    state.last_mining_claim_ts = now
                    print(f"  ⛏️ Claimed: +{summary['mining_amount']:.4f} ATF")
                    if notifier:
                        await notifier.notify_mining(account_id, summary["mining_amount"], balance_before, summary["level"])
                else:
                    err = f"mining: {result}"
                    summary["errors"].append(err)
                    print(f"  ❌ Mining error: {result.get('step', '')}")

            # ── Boost ──
            if user.get("last_mining_start") and not cycle_frozen:
                if summary["mining_claimed"]:
                    refreshed = await client.login()
                    user = refreshed["user"]
                boost = await client.boost_until_target(
                    target_hours=CFG["cycle"]["boost_target_hours"],
                    max_boosts=CFG["cycle"]["max_boosts"],
                )
                if boost["boosts_done"] > 0:
                    print(f"  🔄 Boost: {boost['boosts_done']}x")

            # ── One-time tasks ──
            for task_id in ONE_TIME_TASKS:
                if task_id in state.one_time_done:
                    continue
                if task_id in TELEGRAM_CHANNELS:
                    await client.join_channel(TELEGRAM_CHANNELS[task_id])
                    await asyncio.sleep(2)
                start = await client.start_task(task_id)
                if start.get("status") == "busy":
                    continue
                await asyncio.sleep(TASK_VERIFY_WAIT)
                claim = await client.claim_task(task_id)
                msg = (claim.get("message") or "").lower()
                if claim.get("status") == "success":
                    state.one_time_done.append(task_id)
                    state.task_last_claim[task_id] = now
                    summary["tasks_claimed"].append({"task_id": task_id, "reward": claim.get("reward", 0)})
                    print(f"  ✅ Task {task_id}: +{claim.get('reward', 0)} ATF")
                elif "already" in msg or "invalid" in msg:
                    state.one_time_done.append(task_id)
                await asyncio.sleep(3)

            # ── Repeatable tasks ──
            wait_threshold = 12  # menit
            for task_id in REPEATABLE_TASKS:
                cd = cooldowns.get(task_id, 0)
                if cd > now:
                    mins_left = (cd - now) // 60
                    if mins_left <= wait_threshold:
                        await asyncio.sleep((cd - now) + 5)
                        now = int(time.time())
                    else:
                        continue
                start = await client.start_task(task_id)
                if start.get("status") == "busy":
                    continue
                await asyncio.sleep(TASK_VERIFY_WAIT)
                claim = await client.claim_task(task_id)
                if claim.get("status") == "success":
                    state.task_last_claim[task_id] = now
                    summary["tasks_claimed"].append({"task_id": task_id, "reward": claim.get("reward", 0)})
                    print(f"  ✅ Task {task_id}: +{claim.get('reward', 0)} ATF")
                await asyncio.sleep(3)

            # ── Final balance ──
            relogin = await client.login()
            balance_after = float(relogin["user"]["mined_balance"])
            summary["balance_after"] = balance_after
            state.last_balance = balance_after
            state.last_level = int(relogin["user"].get("miner_level", 0))
            state.cycles_run += 1
            state.last_run_ts = now
            print(f"  💰 Balance: {balance_after:.2f} ATF (gain: +{balance_after - balance_before:.4f})")

    except Exception as e:
        err_str = str(e) if str(e).strip() else type(e).__name__
        summary["errors"].append(err_str)
        print(f"  ❌ Error: {err_str}")
        if notifier:
            await notifier.notify_error(account_id, err_str)

    state_mgr.save(state)
    return summary


# ══════════════════════════════════════════════════════════════
#  MAIN
# ══════════════════════════════════════════════════════════════

async def run_loop():
    SESSIONS_DIR.mkdir(exist_ok=True)
    DATA_DIR.mkdir(exist_ok=True)
    state_mgr = StateManager(DATA_DIR)
    notifier = Notifier()

    accounts = sorted([f.stem for f in SESSIONS_DIR.glob("acc_*.session")])
    if not accounts:
        print("❌ Tidak ada session! Jalankan: python3 bot.py --setup")
        return

    print(f"🚀 ATF Mining Bot — {len(accounts)} akun")
    print(f"📋 Accounts: {', '.join(accounts)}")
    if CFG.get("proxy", {}).get("enabled"):
        print(f"🔒 Proxy: {CFG['proxy']['host']} (SOCKS5)")
    if notifier.enabled:
        print(f"📢 Notifier: aktif")
    print()

    while True:
        print(f"{'='*50}")
        print(f"⏰ Cycle: {time.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"{'='*50}")

        for acc in accounts:
            try:
                await run_account_cycle(acc, state_mgr, notifier)
            except Exception as e:
                print(f"  ❌ [{acc}] Fatal: {e}")
            await asyncio.sleep(5)

        interval = CFG["cycle"]["interval_seconds"]
        print(f"\n💤 Sleep {interval // 60} menit...\n")
        await asyncio.sleep(interval)


async def setup_accounts():
    """Interaktif: login akun Telegram baru."""
    SESSIONS_DIR.mkdir(exist_ok=True)
    print("=== ATF Bot — Setup Akun ===")
    print("Masukkan nomor HP untuk login (cth: +628xxxxxxxxxx)")
    print("Ketik 'done' jika selesai.\n")

    while True:
        phone = input("Nomor HP: ").strip()
        if phone.lower() == "done":
            break
        acc_num = len(list(SESSIONS_DIR.glob("acc_*.session"))) + 1
        acc_id = f"acc_{acc_num:03d}"
        try:
            client = TelegramClient(str(SESSIONS_DIR / acc_id), API_ID, API_HASH)
            await client.start(phone=phone)
            me = await client.get_me()
            print(f"✅ Login berhasil! @{me.username} → {acc_id}.session\n")
            await client.disconnect()
        except Exception as e:
            print(f"❌ Gagal: {e}\n")


if __name__ == "__main__":
    import sys
    if "--setup" in sys.argv:
        asyncio.run(setup_accounts())
    elif "--once" in sys.argv:
        # Run sekali saja (tidak loop)
        async def once():
            SESSIONS_DIR.mkdir(exist_ok=True)
            DATA_DIR.mkdir(exist_ok=True)
            state_mgr = StateManager(DATA_DIR)
            notifier = Notifier()
            accounts = sorted([f.stem for f in SESSIONS_DIR.glob("acc_*.session")])
            for acc in accounts:
                try:
                    await run_account_cycle(acc, state_mgr, notifier)
                except Exception as e:
                    print(f"  ❌ [{acc}] {e}")
                await asyncio.sleep(5)
        asyncio.run(once())
    else:
        asyncio.run(run_loop())
