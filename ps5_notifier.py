#!/usr/bin/env python3
"""
PS5 stock notifier (Hyderabad 500084).

Setup:
    pip install requests
    pip install playwright && playwright install chromium   # only for JS-heavy sites (render: true)
    # edit config.json (set ntfy_topic, paste product URLs)
    python ps5_notifier.py --test    # sends a test alert to your phone
    python ps5_notifier.py           # runs forever, checks every N minutes
    python ps5_notifier.py --once    # single pass (for cron)

Phone alerts: install the free "ntfy" app, subscribe to your ntfy_topic.
Optional Telegram: set env vars TG_TOKEN and TG_CHAT.
"""
import json
import os
import random
import sys
import time
from pathlib import Path

import requests

HERE = Path(__file__).parent
CONFIG = HERE / "config.json"
STATE = HERE / "state.json"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

OUT_MARKERS = [
    "out of stock", "sold out", "currently unavailable", "notify me",
    "temporarily unavailable", "coming soon", "currently out of stock",
]
IN_MARKERS = ["add to cart", "buy now", "add to bag", "buy it now", "add-to-cart-button"]


def fetch_html(url, render=False):
    if render:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_context(user_agent=UA, locale="en-IN").new_page()
            page.goto(url, wait_until="networkidle", timeout=45000)
            html = page.content()
            browser.close()
            return html
    r = requests.get(
        url,
        headers={"User-Agent": UA, "Accept-Language": "en-IN,en;q=0.9"},
        timeout=25,
    )
    r.raise_for_status()
    return r.text


def dig(data, path):
    for key in path.split("."):
        data = data[int(key)] if isinstance(data, list) else data[key]
    return data


def check(item, pincode):
    """Returns True (in stock), False (out of stock) or None (can't tell)."""
    if item.get("type", "online") == "api":
        # Store-level (offline) stock via a JSON endpoint you captured from the
        # retailer's site (browser DevTools > Network). {pincode} is substituted.
        sub = lambda s: s.replace("{pincode}", pincode)
        body = item.get("body")
        r = requests.request(
            item.get("method", "GET"),
            sub(item["url"]),
            headers={"User-Agent": UA, **item.get("headers", {})},
            json=json.loads(sub(json.dumps(body))) if body else None,
            timeout=25,
        )
        r.raise_for_status()
        value = str(dig(r.json(), item["path"])).lower()
        return value in [str(v).lower() for v in item["in_stock_values"]]

    html = fetch_html(item["url"], item.get("render", False)).lower()
    outs = [m.lower() for m in item.get("out_markers", OUT_MARKERS)]
    ins = [m.lower() for m in item.get("in_markers", IN_MARKERS)]
    if any(m in html for m in outs):
        return False
    if any(m in html for m in ins):
        return True
    return None


def notify(cfg, title, msg, url):
    topic = os.getenv("NTFY_TOPIC") or cfg.get("ntfy_topic")
    if topic:
        requests.post(
            f"https://ntfy.sh/{topic}",
            data=msg.encode("utf-8"),
            headers={"Title": title, "Click": url, "Priority": "urgent", "Tags": "video_game"},
            timeout=15,
        )
    token, chat = os.getenv("TG_TOKEN"), os.getenv("TG_CHAT")
    if token and chat:
        requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data={"chat_id": chat, "text": f"{title}\n{msg}\n{url}"},
            timeout=15,
        )


def run_once(cfg, state):
    for item in cfg["items"]:
        if not item.get("enabled", True) or item["url"].startswith("PASTE"):
            continue
        name = item["name"]
        try:
            status = check(item, cfg["pincode"])
        except Exception as e:  # keep going if one site fails
            print(f"[warn] {name}: {e}")
            continue
        label = "IN STOCK" if status else ("unknown" if status is None else "out")
        print(f"{time.strftime('%H:%M:%S')}  {name}: {label}")
        if status and state.get(name) is not True:
            notify(cfg, "PS5 in stock!", f"{name} ({cfg['city']} {cfg['pincode']})", item["url"])
        if status is not None:
            state[name] = status
        time.sleep(random.uniform(2, 6))
    STATE.write_text(json.dumps(state, indent=2))


def main():
    cfg = json.loads(CONFIG.read_text())
    if "--test" in sys.argv:
        notify(cfg, "PS5 notifier test", "If you see this, alerts work.", "https://www.playstation.com")
        print("Test alert sent.")
        return
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    if "--once" in sys.argv:
        run_once(cfg, state)
        return
    interval = max(3, cfg.get("interval_minutes", 5))
    while True:
        run_once(cfg, state)
        time.sleep(interval * 60 + random.uniform(0, 45))


if __name__ == "__main__":
    main()
