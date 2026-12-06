"""中時首頁「快訊」欄抓取：中時對一般程式連線回 403，只有真瀏覽器進得去，所以用 Playwright 開頁面。
舊 MacBook 的 launchd 每 5 分鐘跑一次（run_chinatimes.sh），結果推到 GitHub 的 push-data 分支（不是 main，
免得每次推送都讓 Streamlit Cloud 重新部署、清掉記憶體快取）。媒體牆從 raw.githubusercontent.com 讀。
用法：python3 chinatimes_scraper.py <輸出 json 路徑>
輸出：{"updated_at": ISO 時間, "items": [{"title","link","first_seen"}]}；first_seen 沿用上次檔案裡的值，
中時沒給發稿時間，只能用「我們第一次看到」當推播時間。"""
import json
import sys
from datetime import datetime
from pathlib import Path

import pytz
from playwright.sync_api import sync_playwright

TW = pytz.timezone("Asia/Taipei")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"


def scrape() -> list[dict]:
    with sync_playwright() as p:
        b = p.chromium.launch()
        try:
            pg = b.new_page(user_agent=UA, locale="zh-TW")
            pg.goto("https://www.chinatimes.com/", wait_until="domcontentloaded", timeout=45000)
            pg.wait_for_selector("section.breaking-news a", timeout=20000)
            rows = pg.evaluate("""() => [...document.querySelectorAll('section.breaking-news .vertical-marquee a')]
                .map(a => ({title: (a.innerText || '').trim(), link: a.href}))""")
        finally:
            b.close()
    out, seen = [], set()
    for r in rows:
        if "/realtimenews/" in r["link"] and len(r["title"]) >= 6 and r["link"] not in seen:
            seen.add(r["link"])
            out.append({"title": r["title"], "link": r["link"].split("?")[0]})
    return out


def main(path: str) -> int:
    f = Path(path)
    try:
        old = {x["link"]: x["first_seen"] for x in json.loads(f.read_text()).get("items", [])}
    except Exception:
        old = {}
    now = datetime.now(TW).isoformat(timespec="seconds")
    items = scrape()
    if not items:
        print("沒抓到快訊（改版或被擋）", file=sys.stderr)
        return 1
    for x in items:
        x["first_seen"] = old.get(x["link"], now)
    f.write_text(json.dumps({"updated_at": now, "items": items}, ensure_ascii=False, indent=1))
    print(now, len(items), "則")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
