import json
import os
import time
import streamlit as st
import streamlit.components.v1 as components
import feedparser
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timedelta
from pathlib import Path
import pytz
import re
import threading
from concurrent.futures import ThreadPoolExecutor
import html as html_mod
from urllib.parse import quote

try:
    from streamlit_autorefresh import st_autorefresh
    HAS_AUTOREFRESH = True
except ImportError:
    HAS_AUTOREFRESH = False

try:
    from pytrends.request import TrendReq
    HAS_PYTRENDS = True
except ImportError:
    HAS_PYTRENDS = False

import xml.etree.ElementTree as ET

TW_TZ = pytz.timezone("Asia/Taipei")

RSS_FEEDS = {
    # Google 新聞 2026-10-10 移除（已有 Google 熱搜字）
    #     "Google 新聞": "https://news.google.com/rss?hl=zh-TW&gl=TW&ceid=TW:zh-Hant",
}

# 爬熱門排行頁（依頁面順序＝熱門排名）；selector 指定條目、title_sel / title_attr 指定標題位置
# rss_fallback：爬不到 5 則（網站改版）時改用 RSS 最新新聞頂上
SCRAPED_SOURCES = {
    "CNA 中央社": {   # 舊 RSS（/rss/aall.aspx）已 404，改爬即時列表（中央社無熱門榜）
        "url": "https://www.cna.com.tw/list/aall.aspx",
        "selector": "#jsMainList li a",
        "title_sel": "h2",
        "pattern": "/news/",
        "min_len": 8,
        "limit": 20,
        "strip_time": False,
        "base_url": "https://www.cna.com.tw",
    },
    "自由時報": {
        "url": "https://news.ltn.com.tw/list/breakingnews/popular",
        "selector": "ul.list a[title]",
        "pattern": "ltn.com.tw/",
        "title_attr": True,
        "min_len": 8,
        "limit": 20,
        "strip_time": False,
        "rss_fallback": "https://news.ltn.com.tw/rss/all.xml",
    },
    "Yahoo 新聞": {
        "url": "https://tw.news.yahoo.com/most-popular",
        "selector": "a.mega-item-header-link",
        "pattern": ".html",
        "min_len": 8,
        "limit": 20,
        "strip_time": False,
        "base_url": "https://tw.news.yahoo.com",
        "rss_fallback": "https://tw.news.yahoo.com/rss",
    },
    "東森新聞": {
        "url": "https://news.ebc.net.tw/hot",
        "selector": "a.row_box",
        "pattern": "ebc.net.tw/",
        "title_attr": True,
        "min_len": 8,
        "limit": 20,
        "strip_time": False,
        "base_url": "https://news.ebc.net.tw",
    },
    "壹蘋新聞網": {
        "url": "https://news.nextapple.com/realtime/hit",
        "selector": ".post-hot article h3 a",   # 熱門榜本體；頁首跑馬燈、輪播會重複
        "pattern": "news.nextapple.com/",
        "url_must_contain": "",
        "min_len": 10,
        "limit": 30,
        "strip_time": False,
    },
    "中國時報": {
        "url": "https://www.chinatimes.com/hotnews?chdtv",
        "selector": ".articlebox-compact h3.title a",   # 排除右欄「即時新聞」
        "pattern": "chinatimes.com/",
        "url_must_contain": "/202",
        "min_len": 8,
        "limit": 30,
        "strip_time": False,
    },
    "三立新聞": {
        "url": "https://www.setn.com/viewall/0",   # 三立「熱門即時新聞」頁
        "selector": ".news_list_item .title_pc a",   # 主列表；頁首快訊輪播含業配，不抓
        "pattern": "setn.com/news/",
        "url_must_contain": "",
        "min_len": 8,
        "limit": 30,
        "strip_time": False,
        "base_url": "https://www.setn.com",
        "max_id_gap": 5000,   # 三立流水號約每天 500 號，差 5000 號＝約 10 天前的舊稿
    },
    "NOWnews": {   # 今日新聞「熱門」頁；標題在 aria-label，頁首輪播 5 則＋熱門列表
        "url": "https://www.nownews.com/hotnews/",
        "selector": "a.trace-click[data-sec]",
        "title_attr": True,
        "title_attr_name": "aria-label",
        "pattern": "nownews.com/news/",
        "url_must_contain": "",
        "min_len": 8,
        "limit": 30,
        "strip_time": False,
    },
    "鏡報": {   # 「最新」頁右側「熱門新聞」欄（10 則）
        "url": "https://www.mirrordaily.news/section/latest",
        "selector": "a.GTM-section_click_popular_article",
        "title_sel": "figcaption",
        "pattern": "/story/",
        "url_must_contain": "",
        "min_len": 8,
        "limit": 10,
        "strip_time": False,
        "base_url": "https://www.mirrordaily.news",
    },
    "鏡週刊": {   # 首頁「熱門新聞」欄（約 6 則）
        "url": "https://www.mirrormedia.mg/",
        "selector": "a[data-story-list='cate_hotnews']",
        "title_sel": "h3",
        "pattern": "/story/",
        "url_must_contain": "",
        "min_len": 8,
        "limit": 10,
        "strip_time": False,
        "base_url": "https://www.mirrormedia.mg",
    },
    "CTWANT": {   # 首頁右側「人氣新聞」欄（5 則）
        "url": "https://www.ctwant.com/",
        "selector": "#pc-sidebar-hot a",
        "title_sel": "h3",
        "pattern": "/article/",
        "url_must_contain": "",
        "min_len": 8,
        "limit": 10,
        "strip_time": False,
        "base_url": "https://www.ctwant.com",
    },
    "聯合報熱門": {
        "url": "https://udn.com/rank/pv/2",
        "selector": "section.thumb-news .story-list__text h2 a",   # 排除頁首即時快訊橫幅
        "pattern": "news/story",
        "url_must_contain": "",
        "min_len": 8,
        "limit": 20,
        "strip_time": False,
    },
    "經濟日報": {   # 聯合報系財經版；每則有圖、文兩個連結，只取標題區那個
        "url": "https://money.udn.com/rank/pv/1001/0",
        "selector": "div.story__content a[data-slotname='list_最熱']",
        "title_attr": True,
        "pattern": "/money/story/",
        "min_len": 8,
        "limit": 20,
        "strip_time": False,
    },
    "鉅亨網": {   # 熱門頁先列「總覽」前 5，後面是外匯、台股…各分類榜；標題前面有「1.」要去掉
        "url": "https://news.cnyes.com/trending",
        "selector": "ol li a[href*='/news/id/']",
        "pattern": "/news/id/",
        "min_len": 8,
        "limit": 20,
        "strip_time": False,
        "strip_rank": True,
        "base_url": "https://news.cnyes.com",
    },
}

FALLBACK_KEYWORDS = [
    "台積電", "AI", "美股", "台幣", "颱風", "iPhone",
    "NVIDIA", "比特幣", "ETF", "聯準會", "通膨", "選舉",
    "房價", "電動車", "鴻海", "半導體", "台股", "美中",
]

WEEKDAY = {0: "一", 1: "二", 2: "三", 3: "四", 4: "五", 5: "六", 6: "日"}

# ── Page config ────────────────────────────────────────────────────
st.set_page_config(
    page_title="ETtoday競媒監測器",
    layout="wide",
    initial_sidebar_state="collapsed",
)

if HAS_AUTOREFRESH:
    st_autorefresh(interval=300_000, key="wall_refresh")

# ── CSS ────────────────────────────────────────────────────────────
st.markdown("""
<style>
#MainMenu, footer, header { visibility: hidden; }
html, body, .stApp, [data-testid="stAppViewContainer"], .stMarkdown, button {
    font-family: "PingFang TC", "Microsoft JhengHei", "Noto Sans TC", Arial, sans-serif !important;
}
[data-testid="stAppViewContainer"] {
    background: #f3f3f3;
}
[data-testid="stHeader"] { background: transparent; }
.block-container { padding: 0.6rem 1rem !important; max-width: 100% !important; }

/* ── KPI card ── */
.kpi-card {
    background: #ffffff;
    border: 1px solid #e2e2e2;
    border-top: 3px solid #121212;
    border-radius: 0;
    padding: 14px 16px;
    text-align: center;
    position: relative;
    overflow: hidden;
    box-shadow: none;
    height: 100%;
}
.kpi-card::before { display: none; }
.kpi-icon  { font-size: 1.2rem; margin-bottom: 3px; }
.kpi-label { color: #999; font-size: .63rem; margin-bottom: 5px; letter-spacing: 1.5px; text-transform: uppercase; }
.kpi-value { color: #121212; font-size: 1.5rem; font-weight: 800; font-family: 'Courier New', monospace; line-height: 1.2; }
.kpi-sub   { color: #2a7a4a; font-size: .7rem; margin-top: 5px; font-weight: 600; }
.kpi-sub.warn { color: #e94c15; }

/* ── 左欄 Threads／Facebook／Instagram 分頁：用各平台 LOGO 取代文字（文字用 font-size:0 藏起來，沒選的淡一點） ── */
.stTabs [data-baseweb="tab"] { padding: 8px 14px 8px 4px; }
.stTabs [data-baseweb="tab"] p { font-size: 0 !important; line-height: 0; margin: 0; }
.stTabs [data-baseweb="tab"] p::before { content: ""; display: block; width: 30px; height: 30px; background-position: center; background-size: contain; background-repeat: no-repeat; opacity: .45; transition: opacity .15s; }
.stTabs [data-baseweb="tab"][aria-selected="true"] p::before, .stTabs [data-baseweb="tab"]:hover p::before { opacity: 1; }
.stTabs [data-baseweb="tab"]:nth-of-type(1) p::before { background-image: url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2032%2032%22%3E%3Crect%20width%3D%2232%22%20height%3D%2232%22%20rx%3D%228%22%20fill%3D%22%23101010%22%20stroke%3D%22%23777%22%20stroke-width%3D%221%22%2F%3E%3Ctext%20x%3D%2216%22%20y%3D%2223%22%20font-family%3D%22Arial%2Csans-serif%22%20font-size%3D%2221%22%20font-weight%3D%22700%22%20fill%3D%22%23fff%22%20text-anchor%3D%22middle%22%3E%40%3C%2Ftext%3E%3C%2Fsvg%3E"); }
.stTabs [data-baseweb="tab"]:nth-of-type(2) p::before { background-image: url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2032%2032%22%3E%3Ccircle%20cx%3D%2216%22%20cy%3D%2216%22%20r%3D%2216%22%20fill%3D%22%231877F2%22%2F%3E%3Cpath%20d%3D%22M17.5%2030V19h3.7l.6-4.3h-4.3v-2.7c0-1.2.4-2.1%202.1-2.1h2.3V6.1c-.4%200-1.800-.2-3.400-.2-3.300%200-5.500%202-5.500%205.700v3.100H9v4.300h3.700V30z%22%20fill%3D%22%23fff%22%2F%3E%3C%2Fsvg%3E"); }
.stTabs [data-baseweb="tab"]:nth-of-type(3) p::before { background-image: url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2032%2032%22%3E%3Cdefs%3E%3ClinearGradient%20id%3D%22g%22%20x1%3D%220%22%20y1%3D%221%22%20x2%3D%221%22%20y2%3D%220%22%3E%3Cstop%20offset%3D%220%22%20stop-color%3D%22%23feda75%22%2F%3E%3Cstop%20offset%3D%22.35%22%20stop-color%3D%22%23fa7e1e%22%2F%3E%3Cstop%20offset%3D%22.6%22%20stop-color%3D%22%23d62976%22%2F%3E%3Cstop%20offset%3D%22.85%22%20stop-color%3D%22%23962fbf%22%2F%3E%3Cstop%20offset%3D%221%22%20stop-color%3D%22%234f5bd5%22%2F%3E%3C%2FlinearGradient%3E%3C%2Fdefs%3E%3Crect%20width%3D%2232%22%20height%3D%2232%22%20rx%3D%228%22%20fill%3D%22url%28%23g%29%22%2F%3E%3Crect%20x%3D%227%22%20y%3D%227%22%20width%3D%2218%22%20height%3D%2218%22%20rx%3D%225.500%22%20fill%3D%22none%22%20stroke%3D%22%23fff%22%20stroke-width%3D%222%22%2F%3E%3Ccircle%20cx%3D%2216%22%20cy%3D%2216%22%20r%3D%224.300%22%20fill%3D%22none%22%20stroke%3D%22%23fff%22%20stroke-width%3D%222%22%2F%3E%3Ccircle%20cx%3D%2221.300%22%20cy%3D%2210.700%22%20r%3D%221.300%22%20fill%3D%22%23fff%22%2F%3E%3C%2Fsvg%3E"); }
.stTabs [data-baseweb="tab-highlight"] { background-color: #e94c15 !important; }
html.mw-dark .stTabs [data-baseweb="tab-highlight"] { background-color: #ff7a3d !important; }

/* ── Section title ── */
.sec-title {
    color: #333333;
    font-size: .82rem;
    font-weight: 700;
    letter-spacing: 1px;
    border-top: none;
    border-bottom: 1px solid #e2e2e2;
    border-left: 4px solid #e94c15;
    padding: 4px 0 4px 8px;
    margin-bottom: 10px;
}

/* ── Keyword cloud ── */
.kw-cloud {
    background: #ffffff;
    border: 1px solid #e2e2e2;
    border-top: 2px solid #e94c15;
    border-radius: 0;
    padding: 12px 10px;
    box-shadow: none;
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    min-height: 130px;
    align-content: flex-start;
}
.kw-tag {
    border-radius: 2px;
    padding: 3px 10px;
    cursor: default;
    transition: all .15s;
    white-space: nowrap;
    line-height: 1.4;
}
.kw-hot  { background: rgba(233,76,21,.07);  border:1px solid rgba(233,76,21,.28);  color:#e94c15; }
.kw-warm { background: rgba(46,38,111,.06);  border:1px solid rgba(46,38,111,.25);  color:#2e266f; }
.kw-cool { background: #f3f3f3;  border:1px solid #e2e2e2;  color:#666666; }

/* ── News card ── */
.news-card {
    background: #ffffff;
    border: none;
    border-bottom: 1px dotted #cfcfcf;
    border-left: 3px solid transparent;
    border-radius: 0;
    padding: 10px 12px;
    margin-bottom: 0;
    display: flex;
    align-items: flex-start;
    gap: 10px;
    box-shadow: none;
}
.news-card:hover { border-left-color: #e94c15; background: #fffaf7; }
.news-rank       { color: #999999; font-weight: 800; font-size: 1rem; min-width: 22px; line-height: 1.6; font-family: 'Courier New', monospace; }
.news-rank.gold  { color: #e94c15; }
.news-rank.silv  { color: #ed6d1e; }
.news-rank.brnz  { color: #f08a4b; }
.news-body       {}
.news-title-link {
    display: block;
    color: #121212;
    font-size: .9rem;
    font-weight: 600;
    line-height: 1.55;
    text-decoration: none;
    font-family: inherit;
}
.news-title-link:hover { color: #e94c15; }
.news-meta       { color: #aaa; font-size: .64rem; margin-top: 2px; }
.news-src        { color: #888; font-weight: 600; }
.push-tag        { color: #fff; background: #d32f2f; font-weight: 600; border-radius: 3px; padding: 0 4px; margin-left: 4px; }
.et-tag          { color: #fff; background: #e94c15; font-weight: 600; border-radius: 3px; padding: 0 4px; margin-left: 4px; }
.et-link         { color: #e94c15; text-decoration: none; }
.et-link:hover   { text-decoration: underline; }
.surge-card      { border-left-color: #e94c15; }
.surge-why       { color: #e94c15; font-size: .68rem; font-weight: 600; margin-top: 2px; }
.surge-empty     { color: #aaa; font-size: .72rem; padding: 6px 2px 12px; }

/* ── Threads card ── */
.threads-card {
    background: #ffffff;
    border: 1px solid #ededed;
    border-radius: 0;
    padding: 8px 10px;
    margin-bottom: 4px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    box-shadow: none;
}
.threads-card:hover { background: #fffaf7; }
.threads-title {
    color: #1a1a1a; font-size: .78rem;
    text-decoration: none; display: block; line-height: 1.4;
}
.threads-title:hover { color: #e94c15; }
.threads-desc { color: #888; font-size: .67rem; margin-top: 2px; line-height: 1.4; }
.threads-count { font-size: .66rem; font-weight: 700; color: #aaa; margin-top: 3px; white-space: nowrap; }

/* ── PTT card ── */
.ptt-card {
    background: #ffffff;
    border: 1px solid #ededed;
    border-radius: 0;
    padding: 8px 10px;
    margin-bottom: 4px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    box-shadow: none;
}
.ptt-card:hover { background: #fffaf7; }
.ptt-title {
    color: #1a1a1a; font-size: .78rem; flex:1;
    overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
    text-decoration: none;
}
.ptt-title:hover { color: #e94c15; }
.ptt-push  { font-size: .73rem; font-weight: 800; min-width: 30px; text-align: right; color: #e94c15; }
.ptt-push.boom  { color: #8b0000; }
.ptt-push.green { color: #2a7a4a; }

/* ── Source stat ── */
.src-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    background: #ffffff;
    border: 1px solid #ededed;
    border-radius: 0;
    padding: 6px 10px;
    margin-bottom: 4px;
    box-shadow: none;
}
.src-row:hover { background: #fffaf7; }
a.src-row, a.src-row:hover { background: #fffaf7; }
.src-row.active { border-left: 3px solid #e94c15; }
.src-row.active .src-name { color: #e94c15; }
.src-back { display: inline-block; font-size: .72rem; color: #e94c15; text-decoration: none; margin: 0 0 8px 2px; }
.src-back:hover { text-decoration: underline; }
.src-name  { color: #444; font-size: .76rem; font-weight: 600; }
.src-count { color: #2a7a4a; font-size: .76rem; font-weight: 700; }
.src-bar   {
    height: 2px;
    background: linear-gradient(90deg, #e94c15, #ed6d1e);
    border-radius: 0;
    margin-top: 3px;
}

/* ── 分類分頁（跟 LINE 找哏小幫手同一套分類）── */
/* st.segmented_control 換成分頁外觀；切換時只重跑內容，不重新載入整頁 */
.st-key-cat_pick [data-testid="stButtonGroup"] { border-bottom: 2px solid #e94c15; width: 100%; gap: 4px; flex-wrap: wrap; }
.st-key-cat_pick button {
    border-radius: 0 !important; border: 1px solid #ededed !important; border-bottom: none !important;
    background: #ffffff !important; color: #444 !important; font-weight: 600; min-height: 32px; padding: 0 12px;
}
.st-key-cat_pick button:hover { color: #e94c15 !important; }
.st-key-cat_pick button[kind$="Active"], .st-key-cat_pick button[aria-checked="true"] { background: #e94c15 !important; color: #ffffff !important; border-color: #e94c15 !important; }
.st-key-cat_pick button p { font-size: .78rem; }
.st-key-cat_pick button[aria-checked="true"] p, .st-key-cat_pick button[kind$="Active"] p { color: inherit !important; }
.st-key-cat_unwritten p { color: #e94c15 !important; font-size: .75rem; font-weight: 600; }
html.mw-dark .st-key-cat_unwritten p { color: #ff7a3d !important; }
/* 重跑時舊內容不要變淡（看起來像閃一下） */
[data-stale="true"] { opacity: 1 !important; transition: none !important; }
.et-no { color: #e94c15; border: 1px solid #e94c15; font-weight: 600; border-radius: 3px; padding: 0 4px; margin-left: 4px; }
.topic-why  { color: #888; font-size: .68rem; margin-top: 2px; }
.topic-desc { color: #888; font-size: .68rem; margin-top: 2px; }
.topic-news { font-size: .72rem; margin-top: 3px; color: #888; }
.topic-news a { color: #333; text-decoration: none; }
.topic-news a:hover { color: #e94c15; text-decoration: underline; }
.topic-links { font-size: .66rem; margin-top: 2px; }
.topic-links a { color: #888; text-decoration: none; margin-right: 10px; }
.topic-links a:hover { color: #e94c15; text-decoration: underline; }

/* ── 網頁通知下拉選單（點標題列展開／收合）── */
.notify-dd { margin: 0 0 14px 0; background: #2e266f; }
.notify-dd summary { display: flex; align-items: center; height: 34px; cursor: pointer; list-style: none; user-select: none; }
.notify-dd summary::-webkit-details-marker { display: none; }
.notify-label { color: #ffffff; background: #e94c15; align-self: stretch; display: flex; align-items: center; font-size: .72rem; font-weight: 700; padding: 0 14px; letter-spacing: 1px; flex-shrink: 0; margin-right: 12px; }
.notify-latest { flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; color: #cccccc; font-size: .8rem; }
.notify-arrow { color: #ffffff; font-size: .8rem; padding: 0 14px; flex-shrink: 0; transition: transform .2s; }
.notify-dd[open] .notify-arrow { transform: rotate(180deg); }
.notify-list { max-height: 360px; overflow-y: auto; border-top: 1px solid rgba(255,255,255,.18); }
.stMarkdown a.notify-item { display: block; padding: 8px 14px; color: #eeeeee; font-size: .82rem; line-height: 1.5; text-decoration: none; border-bottom: 1px solid rgba(255,255,255,.10); }
.stMarkdown a.notify-item:hover { color: #ffffff; background: rgba(255,255,255,.08); text-decoration: underline; }
.rv-srcs { padding: 8px 14px 0 14px; font-size: .74rem; color: #a9a6c9; line-height: 1.9; }
.rv-n { color: #ffffff; background: #e94c15; font-weight: 700; border-radius: 3px; padding: 1px 6px; margin-right: 8px; white-space: nowrap; }
.stMarkdown a.rv-chip { color: #cfcdea; border: 1px solid rgba(255,255,255,.25); border-radius: 3px; padding: 1px 6px; margin-right: 6px; white-space: nowrap; text-decoration: none; }
.stMarkdown a.rv-chip:hover { color: #ffffff; border-color: #ffffff; }
.rv-row { border-bottom: 1px solid rgba(255,255,255,.10); }
.rv-row a.notify-item.rv-main { border-bottom: none; padding-top: 2px; padding-bottom: 2px; }
.rv-et { padding: 0 14px 8px 14px; font-size: .78rem; color: #cccccc; }
.stMarkdown .rv-et a { color: #ffd76a; text-decoration: none; }
.stMarkdown .rv-et a:hover { text-decoration: underline; }
.rv-ok { color: #7ee2a0; font-weight: 700; margin-right: 6px; }
.rv-no { color: #ffb08a; font-weight: 700; }
.rv-wait { color: #a9a6c9; }
.notify-src { color: #a9a6c9; margin-right: 8px; white-space: nowrap; }

/* ── Footer ── */
.mw-footer { text-align:center; color:#bbb; font-size:.62rem; margin-top:8px; }

/* Streamlit 對 markdown 連結自己上色加底線，用更高優先級蓋回來 */
.stMarkdown a.news-title-link, .stMarkdown a.threads-title, .stMarkdown a.ptt-title { color: #333333; text-decoration: none; }
.stMarkdown a.news-title-link:hover, .stMarkdown a.threads-title:hover, .stMarkdown a.ptt-title:hover { color: #e94c15; text-decoration: none; }
.stMarkdown a.et-link, .stMarkdown a.src-back { color: #e94c15; text-decoration: none; }
.stMarkdown a.et-link:hover, .stMarkdown a.src-back:hover { text-decoration: underline; }
.stMarkdown a.kw-hot { color: #e94c15; } .stMarkdown a.kw-warm { color: #2e266f; } .stMarkdown a.kw-cool { color: #666666; }
.stMarkdown a.kw-tag:hover { background: #e94c15; border-color: #e94c15; color: #ffffff; }
.stMarkdown .topic-news a { color: #333333; text-decoration: none; }
.stMarkdown .topic-links a { color: #888888; text-decoration: none; }
.stMarkdown .topic-news a:hover, .stMarkdown .topic-links a:hover { color: #e94c15; text-decoration: underline; }

/* scrollbar */
::-webkit-scrollbar       { width: 4px; }
::-webkit-scrollbar-track { background: #f3f3f3; }
::-webkit-scrollbar-thumb { background: #e2e2e2; border-radius: 2px; }

/* ── 深色模式（純黑看盤風）：標題列按鈕在 <html> 加上 mw-dark ── */
html.mw-dark, html.mw-dark body, html.mw-dark .stApp,
html.mw-dark [data-testid="stAppViewContainer"] { background: #000000; color: #e6e6e6; }
html.mw-dark .kpi-card, html.mw-dark .kw-cloud, html.mw-dark .news-card, html.mw-dark .news-card:hover,
html.mw-dark .threads-card, html.mw-dark .ptt-card, html.mw-dark .src-row {
    background: #0b0b0b; border-color: #222222; box-shadow: none;
}
html.mw-dark .kw-cloud, html.mw-dark .kpi-card { border-top-color: #e6e6e6; }
html.mw-dark .news-card       { border-left-color: #333333; }
html.mw-dark .news-card:hover { border-left-color: #ff7a3d; background: #0b0b0b; }
html.mw-dark .threads-card:hover, html.mw-dark .ptt-card:hover, html.mw-dark .src-row:hover { background: #141414; }
html.mw-dark .sec-title { color: #e6e6e6; border-bottom-color: #222222; }
html.mw-dark .news-title-link, html.mw-dark .threads-title, html.mw-dark .ptt-title { color: #e6e6e6; }
html.mw-dark .news-title-link:hover, html.mw-dark .threads-title:hover, html.mw-dark .ptt-title:hover { color: #ff7a3d; }
html.mw-dark .news-rank       { color: #8a8a8a; }
html.mw-dark .news-rank.gold  { color: #ff7a3d; }
html.mw-dark .news-rank.silv  { color: #ff9466; }
html.mw-dark .news-rank.brnz  { color: #ffb08a; }
html.mw-dark .news-meta, html.mw-dark .threads-count { color: #6f6f6f; }
html.mw-dark .news-src, html.mw-dark .threads-desc { color: #8a8a8a; }
html.mw-dark .push-tag { background: #ff5252; color: #000; }
html.mw-dark .et-tag  { background: #ff7a3d; color: #000; }
html.mw-dark .et-link { color: #ff7a3d; }
html.mw-dark .surge-why { color: #ff7a3d; }
html.mw-dark .surge-card { border-left-color: #ff7a3d; }
html.mw-dark .kw-hot  { background: rgba(255,122,61,.12);  border-color: rgba(255,122,61,.45);  color: #ff7a3d; }
html.mw-dark .kw-warm { background: rgba(160,150,255,.10); border-color: rgba(160,150,255,.40); color: #a49cff; }
html.mw-dark .kw-cool { background: #111111; border-color: #333333; color: #aaaaaa; }
html.mw-dark .ptt-push        { color: #ff7a3d; }
html.mw-dark .ptt-push.boom   { color: #ff9466; }
html.mw-dark .ptt-push.green, html.mw-dark .src-count, html.mw-dark .kpi-sub { color: #22c55e; }
html.mw-dark .src-name  { color: #c8c8c8; }
html.mw-dark .src-row.active { border-left-color: #ff7a3d; }
html.mw-dark .src-row.active .src-name, html.mw-dark .src-back { color: #ff7a3d; }
html.mw-dark .src-bar   { background: linear-gradient(90deg, #ff7a3d, #8b0000); }
html.mw-dark .st-key-cat_pick [data-testid="stButtonGroup"] { border-bottom-color: #e94c15; }
html.mw-dark .st-key-cat_pick button { background: #0b0b0b !important; border-color: #222222 !important; color: #c8c8c8 !important; }
html.mw-dark .st-key-cat_pick button:hover { color: #ff7a3d !important; }
html.mw-dark .st-key-cat_pick button[kind$="Active"], html.mw-dark .st-key-cat_pick button[aria-checked="true"] { background: #e94c15 !important; border-color: #e94c15 !important; color: #ffffff !important; }
html.mw-dark .et-no { color: #ff7a3d; border-color: #ff7a3d; }
html.mw-dark .topic-why, html.mw-dark .topic-desc, html.mw-dark .topic-links a { color: #8a8a8a; }
html.mw-dark .topic-links a:hover { color: #ff7a3d; }
html.mw-dark .topic-news a { color: #c8c8c8; }
html.mw-dark .topic-news a:hover { color: #ff7a3d; }
html.mw-dark .notify-dd { background: #000000; border-top: 1px solid #222222; border-bottom: 1px solid #222222; }
html.mw-dark .notify-latest, html.mw-dark .stMarkdown a.notify-item { color: #f5c542; }
html.mw-dark .stMarkdown a.notify-item:hover { color: #ffd76a; }
html.mw-dark .notify-list, html.mw-dark .stMarkdown a.notify-item { border-color: #222222; }
html.mw-dark .rv-row { border-color: #222222; }
html.mw-dark .notify-src { color: #8a8a8a; }
html.mw-dark .stMarkdown a.news-title-link, html.mw-dark .stMarkdown a.threads-title, html.mw-dark .stMarkdown a.ptt-title { color: #e6e6e6; }
html.mw-dark .stMarkdown a.news-title-link:hover, html.mw-dark .stMarkdown a.threads-title:hover, html.mw-dark .stMarkdown a.ptt-title:hover { color: #ff7a3d; }
html.mw-dark .stMarkdown a.et-link, html.mw-dark .stMarkdown a.src-back { color: #ff7a3d; }
html.mw-dark .stMarkdown a.kw-hot { color: #ff7a3d; } html.mw-dark .stMarkdown a.kw-warm { color: #a49cff; } html.mw-dark .stMarkdown a.kw-cool { color: #aaaaaa; }
html.mw-dark .stMarkdown .topic-news a { color: #c8c8c8; } html.mw-dark .stMarkdown .topic-links a { color: #8a8a8a; }
html.mw-dark .stMarkdown .topic-news a:hover, html.mw-dark .stMarkdown .topic-links a:hover { color: #ff7a3d; }
html.mw-dark .mw-footer { color: #555555; }
html.mw-dark ::-webkit-scrollbar-track { background: #000000; }
html.mw-dark ::-webkit-scrollbar-thumb { background: #333333; }
</style>
""", unsafe_allow_html=True)


# ── Data fetchers ──────────────────────────────────────────────────

@st.cache_data(ttl=300, show_spinner=False)
def fetch_keywords() -> list[str]:
    # 優先讀本機排程爬的 Google Trends 網頁資料（與 trends.google.com.tw/trending 一致）
    json_path = Path(__file__).parent / "data" / "google_trending.json"
    try:
        data = json.loads(json_path.read_text())
        updated = datetime.fromisoformat(data["updated_at"])
        if datetime.now(updated.tzinfo) - updated < timedelta(hours=3):
            titles = [k["title"] for k in data.get("keywords", []) if k.get("title")]
            if titles:
                return titles[:25]
    except Exception:
        pass
    # 備援：Google Trends RSS（公開，不需要登入）
    try:
        r = requests.get(
            "https://trends.google.com/trending/rss?geo=TW",
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10,
        )
        root = ET.fromstring(r.content)
        ns = {"ht": "https://trends.google.com/trending/rss"}
        titles = [item.find("title").text for item in root.iter("item") if item.find("title") is not None]
        if titles:
            return titles[:25]
    except Exception:
        pass
    # 備援：pytrends
    if HAS_PYTRENDS:
        try:
            pt = TrendReq(hl="zh-TW", tz=480, timeout=(10, 30))
            df = pt.trending_searches(pn="taiwan")
            return df[0].tolist()[:25]
        except Exception:
            pass
    return FALLBACK_KEYWORDS


@st.cache_data(ttl=300, show_spinner=False)
def fetch_scraped_news() -> list[dict]:
    """爬取沒有 RSS 的媒體首頁"""
    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
    items: list[dict] = []
    for source, cfg in SCRAPED_SOURCES.items():
        try:
            r = requests.get(cfg["url"], headers=headers, timeout=10)
            soup = BeautifulSoup(r.text, "html.parser")
            seen: set[str] = set()
            count = 0
            must = cfg.get("url_must_contain", "")
            base = cfg.get("base_url", "")
            for a in soup.select(cfg.get("selector", "a[href]")):
                title_el = a.select_one(cfg["title_sel"]) if cfg.get("title_sel") else None
                raw_title = ((title_el.get_text(strip=True) if title_el else None)
                             or (a.get(cfg.get("title_attr_name", "title")) if cfg.get("title_attr") else None)
                             or a.get_text(strip=True))
                href = a.get("href", "")
                if base and href.startswith("/"):
                    href = base + href
                title = re.sub(r'\d{1,2}:\d{2}$', '', raw_title).strip() if cfg.get("strip_time") else raw_title
                if cfg.get("strip_rank"):
                    title = re.sub(r'^\d+[.、]\s*', '', title)
                if (len(title) >= cfg["min_len"]
                        and cfg["pattern"] in href
                        and (not must or must in href)
                        and title not in seen and href not in seen):
                    seen.update((title, href))
                    items.append({
                        "title":  title,
                        "link":   href,
                        "source": source,
                        "pub":    None,
                    })
                    count += 1
                    if count >= cfg["limit"]:
                        break
            if cfg.get("max_id_gap"):   # 熱門榜混入舊稿（12/8 三立榜上有 9 月的新聞）：網址流水號比榜上最大的小太多＝舊稿，剔除
                ids = {it["link"]: int(m.group(1)) for it in items if it["source"] == source
                       and (m := re.search(r"/news/(\d+)", it["link"]))}
                if ids:
                    floor = max(ids.values()) - cfg["max_id_gap"]
                    items = [it for it in items if it["source"] != source or ids.get(it["link"], floor) >= floor]
                    count = sum(1 for it in items if it["source"] == source)
        except Exception:
            count = 0
        if count < 5 and cfg.get("rss_fallback"):
            items = [n for n in items if n["source"] != source]
            try:
                feed = feedparser.parse(requests.get(cfg["rss_fallback"], headers=headers, timeout=8).content)
                for e in feed.entries[:cfg["limit"]]:
                    items.append({"title": e.get("title", "").strip(), "link": e.get("link", "#"),
                                  "source": source, "pub": None, "fallback": True})
            except Exception:
                pass
    return items


def _cna_id(link: str) -> str:
    m = re.search(r'/(\d{12})\.aspx', link or "")
    return m.group(1) if m else ""


@st.cache_resource
def _cna_push_log() -> dict:
    """所有訪客共用：{文章ID: (第一次在紅 bar 被看到的時間, 是否為開機基準)}；重啟會歸零"""
    return {"seen": {}}


def fetch_cna_flash() -> list[dict]:
    """中央社首頁紅色快訊 bar（編輯台人工推播）；失敗回空清單，不影響其他來源"""
    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
    items: list[dict] = []
    try:
        r = requests.get("https://www.cna.com.tw/", headers=headers, timeout=10)
        soup = BeautifulSoup(r.text, "html.parser")
        seen: set[str] = set()
        for a in soup.select("div.instant-wrapper.marguee div.wrapper a"):
            title = a.get_text(strip=True)
            href = a.get("href", "")
            if href.startswith("/"):
                href = "https://www.cna.com.tw" + href
            key = _cna_id(href) or href
            if len(title) >= 8 and "/news/" in href and key not in seen:
                seen.add(key)
                items.append({"title": title, "link": href, "source": "CNA 中央社", "pub": None, "push": True})
    except Exception:
        pass

    def _pub(it):  # 文章頁 article:published_time＝發稿時間；失敗就留空
        try:
            html = requests.get(it["link"], headers=headers, timeout=8).text
            m = re.search(r'article:published_time"\s+content="([^"]+)"', html)
            if m:
                it["pub"] = datetime.fromisoformat(m.group(1)).astimezone(TW_TZ)
        except Exception:
            pass
    if items:
        with ThreadPoolExecutor(max_workers=5) as ex:
            list(ex.map(_pub, items))
    return items


RIVAL_UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}


@st.cache_resource
def _rival_seen() -> dict:
    """所有訪客共用：{連結: (第一次看到的時間, 是否為開機基準)}；沒有發稿時間的媒體（壹蘋、鏡報）拿它當時間；
    開機後第一次抓到的算基準（真正的上稿時間不明，不顯示、排在後面）；重啟會歸零"""
    return {}


def _hhmm_today(txt: str):
    """「21:23」→ 今天（台北）21:23；比現在晚代表是昨天的稿"""
    m = re.match(r"\s*(\d{1,2}):(\d{2})", txt or "")
    if not m:
        return None
    now = datetime.now(TW_TZ)
    t = now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
    return t - timedelta(days=1) if t > now + timedelta(minutes=5) else t


def _rival_ltn() -> list[dict]:   # 自由：首頁「快訊」是 JS 從這支 JSON 載入的
    out = []
    for x in requests.get("https://cache.ltn.com.tw/data/getExtra", headers=RIVAL_UA, timeout=8).json().get("extra", []):
        if "ltn.com.tw/news/" not in x.get("src", ""):   # 排除廣告項
            continue
        try:
            pub = TW_TZ.localize(datetime.strptime(x["viewtime"], "%Y%m%d%H%M%S"))
        except Exception:
            pub = None
        out.append({"title": x["title"].strip(), "link": x["src"], "pub": pub})
    return out


def _rival_soup(url: str) -> BeautifulSoup:
    return BeautifulSoup(requests.get(url, headers=RIVAL_UA, timeout=10).text, "html.parser")


def _rival_udn() -> list[dict]:   # 聯合報：首頁「快訊」（連結帶 from=redpush）
    out = []
    for a in _rival_soup("https://udn.com/news/index").select("section.breaking-news__wrapper h2.breaking-news a"):
        t = a.select_one(".breaking-news__title")
        tm = a.select_one(".breaking-news__time")
        out.append({"title": (t or a).get_text(strip=True), "link": a.get("href", ""), "pub": _hhmm_today(tm.get_text() if tm else "")})
    return out


def _rival_ebc() -> list[dict]:   # 東森：首頁「快訊」輪播
    out = []
    for a in _rival_soup("https://news.ebc.net.tw/").select("div.news_flash .swiper-slide a"):
        href = a.get("href", "")
        if "ebc.net.tw/news/" not in href:   # 排除活動廣告
            continue
        tm = a.select_one("time")
        try:
            pub = datetime.fromisoformat(tm["datetime"]).astimezone(TW_TZ)
        except Exception:
            pub = None
        out.append({"title": (a.get("title") or a.get_text(strip=True)).strip(), "link": href, "pub": pub})
    return out


def _rival_nextapple() -> list[dict]:   # 壹蘋：首頁 Breaking news 跑馬燈（沒有時間）
    return [{"title": a.get_text(strip=True), "link": a.get("href", ""), "pub": None}
            for a in _rival_soup("https://www.nextapple.com/").select("#marquee .swiper-slide a")]


def _rival_mirror() -> list[dict]:   # 鏡報：首頁標題列「快訊」（沒有時間）
    p = _rival_soup("https://www.mirrordaily.news/").find("p", string="快訊")
    out = []
    for a in (p.parent.find_all("a") if p and p.parent else []):
        href = a.get("href", "")
        out.append({"title": a.get_text(strip=True), "link": "https://www.mirrordaily.news" + href if href.startswith("/") else href, "pub": None})
    return out


def _rival_setn() -> list[dict]:   # 三立：首頁「最新消息」文字輪播，前面是新聞、後面混直播與業配，遇到非新聞連結就停
    out = []
    for it in _rival_soup("https://www.setn.com/").select(".breaking_news_swiper .breaking_news_info")[:20]:
        a = it.select_one("a.breaking_news_text")
        if not a or "setn.com/news/" not in a.get("href", ""):
            break
        tm = it.select_one(".time")
        out.append({"title": a.get_text(strip=True), "link": a["href"], "pub": _hhmm_today(tm.get_text() if tm else "")})
    return out[:10]


def _rival_chinatimes() -> list[dict]:   # 中時：首頁「快訊」，對一般連線回 403；由舊 MacBook 用瀏覽器抓好放在 push-data 分支（見 chinatimes_scraper.py）
    d = requests.get("https://raw.githubusercontent.com/yehkuolee/media-wall/push-data/chinatimes_push.json", timeout=8).json()
    if datetime.now(TW_TZ) - datetime.fromisoformat(d["updated_at"]) > timedelta(minutes=30):
        return []   # 抓取停了就不要顯示過期的推播
    return [{"title": x["title"], "link": x["link"], "pub": None, "first_seen": datetime.fromisoformat(x["first_seen"])} for x in d["items"]]


RIVAL_SHOW = 30  # 下拉選單最多列幾則
RIVAL_SOURCES = {"自由時報": _rival_ltn, "聯合報": _rival_udn, "東森新聞": _rival_ebc,
                 "壹蘋新聞網": _rival_nextapple, "鏡報": _rival_mirror, "三立新聞": _rival_setn, "中國時報": _rival_chinatimes}


@st.cache_data(ttl=300, show_spinner=False)
def fetch_rival_push() -> list[dict]:
    """競媒首頁的快訊／推播欄位（含中央社紅 bar）：{"source","title","link","pub","seen"}，新的在前。
    單一媒體壞掉就跳過；沒有發稿時間的用「第一次看到」的時間排序"""
    jobs = {name: fn for name, fn in RIVAL_SOURCES.items()}
    jobs["CNA 中央社"] = lambda: fetch_cna_flash()
    def run(item):
        name, fn = item
        try:
            return [{**x, "source": name} for x in fn() if len(x.get("title", "")) >= 6 and x.get("link", "").startswith("http")]
        except Exception as e:
            print("rival error", name, e)
            return []
    with ThreadPoolExecutor(max_workers=7) as ex:
        groups = list(ex.map(run, jobs.items()))
    seen, now, out = _rival_seen(), datetime.now(TW_TZ), []
    first_run = not seen
    for g in groups:
        for x in g:
            ts, base = seen.setdefault(x["link"], (now, first_run))
            x["seen"] = x.pop("first_seen", None) or (None if (base and not x["pub"]) else ts)   # 基準且沒發稿時間：時間不明（中時的 first_seen 來自抓取端，可信）
            out.append(x)
    if len(seen) > 2000:
        seen.clear()
    out.sort(key=lambda x: x["pub"] or x["seen"] or datetime.min.replace(tzinfo=TW_TZ), reverse=True)   # 穩定排序：時間不明的留在後面、維持網頁順序
    return out


@st.cache_data(ttl=300, show_spinner=False)
def fetch_news() -> list[dict]:
    headers = {"User-Agent": "Mozilla/5.0 (compatible; MediaWallBot/1.0)"}
    all_items: list[dict] = []
    for source, url in RSS_FEEDS.items():
        try:
            r = requests.get(url, headers=headers, timeout=8)
            feed = feedparser.parse(r.content)
            for e in feed.entries[:20]:
                pub = None
                if getattr(e, "published_parsed", None):
                    _dt = datetime(*e.published_parsed[:6], tzinfo=pytz.utc).astimezone(TW_TZ)
                    pub = _dt if _dt.year >= 2020 else None  # 過濾掉 RSS 日期異常（如 1970）
                all_items.append({
                    "title":  e.get("title", "").strip(),
                    "link":   e.get("link", "#"),
                    "source": source,
                    "pub":    pub,
                })
        except Exception:
            continue
    # RSS 文章依時間排序，爬蟲文章（無時間）附在後面
    rss_items = [n for n in all_items if n["pub"]]
    rss_items.sort(key=lambda x: x["pub"], reverse=True)
    scraped = fetch_scraped_news()
    # 中央社紅 bar 推播：排在中央社最前面；列表裡已有同一篇就標記、不重複
    flash = fetch_cna_flash()
    if flash:
        flash_ids = {_cna_id(f["link"]) for f in flash}
        pub_by_id = {_cna_id(f["link"]): f["pub"] for f in flash}
        # 紅 bar 新出現的稿記下第一次看到的時間；第一次抓（開機基準）的只當起點，不顯示「上推播」
        seen, now_ts = _cna_push_log()["seen"], time.time()
        baseline = not seen
        for f in flash:
            seen.setdefault(_cna_id(f["link"]), (now_ts, baseline))
        for f in flash:
            ts, base = seen[_cna_id(f["link"])]
            f["push_ts"] = ts
            f["push_at"] = None if base else ts
        at_by_id = {_cna_id(f["link"]): (f["push_ts"], f["push_at"]) for f in flash}
        scraped = [dict(n, push=True, pub=pub_by_id.get(_cna_id(n["link"])),
                        push_ts=at_by_id[_cna_id(n["link"])][0], push_at=at_by_id[_cna_id(n["link"])][1])
                   if (n["source"] == "CNA 中央社" and _cna_id(n["link"]) in flash_ids) else n
                   for n in scraped]
        listed = {_cna_id(n["link"]) for n in scraped if n["source"] == "CNA 中央社"}
        extra = [f for f in flash if _cna_id(f["link"]) not in listed]
        cna_pushed = extra + [n for n in scraped if n.get("push")]
        # 最新上紅 bar 的在最上面；同時間（如剛開機）再比發稿時間
        cna_pushed.sort(key=lambda n: (n.get("push_ts", 0), n["pub"].timestamp() if n.get("pub") else 0), reverse=True)
        cna_rest = [n for n in scraped if n["source"] == "CNA 中央社" and not n.get("push")]
        scraped = cna_pushed + cna_rest + [n for n in scraped if n["source"] != "CNA 中央社"]
    return rss_items + scraped


@st.cache_data(ttl=180, show_spinner=False)
def fetch_ptt(board: str = "Gossiping", limit: int = 10) -> list[dict]:
    try:
        headers = {
            "Cookie": "over18=1",
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
        }
        r = requests.get(f"https://www.ptt.cc/bbs/{board}/index.html", headers=headers, timeout=8)
        soup = BeautifulSoup(r.text, "html.parser")
        posts: list[dict] = []
        for item in soup.select(".r-ent"):
            a = item.select_one(".title a")
            push = item.select_one(".nrec span")
            if not a:
                continue
            push_text = push.text.strip() if push else "0"
            if push_text == "爆":
                push_num = 100
            elif push_text.startswith("X"):
                push_num = -int(push_text[1:]) if push_text[1:].isdigit() else -1
            elif push_text.isdigit():
                push_num = int(push_text)
            else:
                push_num = 0
            posts.append({
                "title":    a.text.strip(),
                "url":      "https://www.ptt.cc" + a["href"],
                "push":     push_text,
                "push_num": push_num,
            })
        posts.sort(key=lambda x: x["push_num"], reverse=True)
        return posts[:limit]
    except Exception:
        return []


@st.cache_data(ttl=300, show_spinner=False)
def fetch_threads_trending() -> dict:
    json_path = Path(__file__).parent / "data" / "threads_trending.json"
    if not json_path.exists():
        return {"updated_at": None, "topics": []}
    try:
        return json.loads(json_path.read_text())
    except Exception:
        return {"updated_at": None, "topics": []}


# ── Muse 社群熱門（資料在舊機 tipbot，不進公開 repo）───────────────
MUSE_URL = os.environ.get("MUSE_URL", "https://tip.etwriter-ai.com/api/social-trends")
MUSE_TAB = "社群"


@st.cache_data(ttl=300, show_spinner=False)
def fetch_muse() -> dict:
    """金鑰放 Streamlit Secrets 的 MUSE_READ_KEY；沒設定或舊機連不上就回空的"""
    try:
        key = st.secrets.get("MUSE_READ_KEY", "")
        if key:
            r = requests.get(MUSE_URL, headers={"X-API-Key": key}, timeout=8)
            r.raise_for_status()
            return r.json()
    except Exception as e:
        print("muse error:", type(e).__name__)
    return {"items": [], "received_at": None}


def muse_html(data: dict, platforms=("facebook", "instagram")) -> str:
    """左欄 Facebook／Instagram 分頁用：只畫指定平台（Threads 不放，左欄已有 Threads 趨勢）"""
    import social
    out = ""
    for p in platforms:
        items = [v for v in data.get("items", []) if v["platform"] == p]
        if not items:
            continue
        out += '<div class="topic-desc">依該帳號追蹤對象歸納，不代表全平台聲量</div>'
        for i, v in enumerate(items, 1):
            if "et" not in v:
                et_html = '<span class="topic-why">ETtoday比對中</span>'
            elif v["et"]:
                et_html = et_tag_html(v["et"]).removeprefix(" · ")
            else:
                et_html = '<span class="et-no">ETtoday未寫</span>'
            early = "et" in v and not v["et"] and not v["media_covered"] and not v.get("in_news")
            why = "｜".join(x for x in (social.heat_text(v), "低熱度" if v["low"] else "",
                                       "🌱 社群先熱" if early else "") if x)
            links = "".join(f'<a href="{html_mod.escape(x["url"])}" target="_blank" rel="noopener">'
                            f'{html_mod.escape(x["author"] or "原始貼文")}</a>' for x in v["posts"])
            out += (f'<div class="news-card"><div class="news-rank {rank_class(i - 1)}">{i}</div><div class="news-body">'
                    f'<a class="news-title-link" href="{html_mod.escape(v["posts"][0]["url"])}" target="_blank" rel="noopener">'
                    f'{html_mod.escape(v["topic"])}</a>'
                    f'<div class="topic-why">{html_mod.escape(why)}</div>'
                    f'<div class="topic-desc">{html_mod.escape(v["summary"])}</div>'
                    f'<div class="news-meta"><span class="topic-links">{links}</span> · {et_html}</div></div></div>')
    return out


# ── ETtoday 交叉比對 ───────────────────────────────────────────────
# Top 15 每則去找 ETtoday 有沒有相關新聞，標「ETtoday相關」附網址：
# 1. 候選：ETtoday 新聞總覽近 30 小時標題用字最像的 5 則，加上 ETtoday 站內搜尋的結果
#    （搜尋詞由 AI 上一輪給，一次搜一個詞，關鍵字中間有空格會搜不到）
# 2. Gemini 整批判斷候選是不是同一事件或同一則話題，同時替還沒對到的新聞想搜尋詞（下一輪拿去搜）
# 免費額度：AI 最多每 10 分鐘問 1 次，判斷過的「標題＋候選」記住不重問；
# 標題用字很像的（ET_TEXT_MIN）不管 AI 怎麼判都標；沒金鑰或 AI 失敗時就只剩這部分。
ET_LIST_URL = "https://www.ettoday.net/news/news-list-{:%Y-%m-%d}-0.htm"
ET_ROLL_URL = "https://www.ettoday.net/show_roll.php"
ET_ROLL_MAX = 120  # 每次 10 則；大新聞日一天上千則，50 次只回推 26 小時，放寬到真的接到 30 小時
ET_SEARCH_URL = "https://www.ettoday.net/news_search/doSearch.php"
ET_HEADERS = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
ET_MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-lite-latest"]
ET_CHECK_MODELS = ["gemini-3.5-flash", "gemini-flash-latest"] + ET_MODELS  # 單則複查量少，先用判斷力較好的 Flash，塞車再退輕量版
ET_AI_GAP = 300   # 網站 5 分鐘刷新一次，實際約每 5 分鐘問一輪；Bot 與媒體牆共用同一把 Gemini 金鑰，別再縮短
ET_QUOTA_COOLDOWN = 1800  # 各模型都回 429（額度用完）就暫停 30 分鐘不再問，別一直敲 API
_et_quota = {"until": 0.0}


@st.cache_resource
def _ai_stats() -> dict:
    """所有訪客共用：每天（台北日期）問 Gemini 的次數與額度用完（429）的紀錄，用來判斷免費額度夠不夠。
    只存在記憶體，網站重新部署或重啟就歸零"""
    return {}


def _note_ai(codes: list):
    """記一次 _ask_gemini：codes＝各模型回的狀態碼（0＝連線錯誤）"""
    try:
        now = datetime.now(TW_TZ)
        d = _ai_stats().setdefault(now.strftime("%m/%d"), {"calls": 0, "ok": 0, "q429": 0, "first429": "", "last429": "", "since": now.strftime("%H:%M")})
        d["calls"] += 1
        if 200 in codes:
            d["ok"] += 1
        elif codes and all(c == 429 for c in codes):
            d["q429"] += 1
            d["first429"] = d["first429"] or now.strftime("%H:%M")
            d["last429"] = now.strftime("%H:%M")
    except Exception:
        pass


def ai_stats_html() -> str:
    """頁尾一行：今天與昨天 AI 比對呼叫次數、額度用完的時間"""
    st_ = _ai_stats()
    if not st_:
        return ""
    parts = []
    for day in sorted(st_)[-2:]:
        d = st_[day]
        q = f"，額度用完 {d['q429']} 次（{d['first429']}～{d['last429']}）" if d["q429"] else "，沒碰到額度上限"
        parts.append(f"{day}（{d['since']} 起算）：問 AI {d['calls']} 次、成功 {d['ok']} 次{q}")
    return "AI 額度紀錄　" + "｜".join(parts)
ET_AI_RETRY = 60  # AI 整個失敗（逾時、塞車）時，1 分鐘後就重試，不要白等一整輪
ET_BATCH_MAX = 25  # 單次最多送幾則給 AI（太多會逾時）；沒送到的下一輪再判
ET_NEG_TTL = 1800  # AI 判「沒寫」的 30 分鐘後重問（AI 偶爾漏判，不讓一次「沒有」卡死）
ET_TEXT_MIN = 0.4


def _et_parse(html: str) -> list[dict]:
    """新聞總覽的列表項：[{title, link, time}]"""
    items = []
    for h3 in BeautifulSoup(html, "html.parser").select("h3"):
        a, d = h3.select_one("a[href]"), h3.select_one(".date")
        if a and a["href"].startswith("https://") and a.get_text(strip=True):
            items.append({"title": a.get_text(strip=True), "link": a["href"], "time": d.get_text(strip=True) if d else ""})
    return items


@st.cache_data(ttl=180, show_spinner=False)   # ET 剛發的稿最慢 3 分鐘內就看得到（原本 10 分鐘會誤報「未寫」）
def fetch_ettoday() -> list[dict]:
    """ETtoday 新聞總覽近 30 小時（含星光雲、寵物雲、運動雲等子網站）。
    總覽頁只放最新 100 則，往下捲由 show_roll.php 每次再給 10 則（offset 1 起），一路接到前一天"""
    now = datetime.now(TW_TZ)
    oldest = (now - timedelta(hours=30)).strftime("%Y/%m/%d %H:%M")
    items, seen = [], set()

    def add(batch):
        for it in batch:
            if it["link"] not in seen:
                seen.add(it["link"])
                items.append(it)

    try:
        page = requests.get(ET_LIST_URL.format(now), headers=ET_HEADERS, timeout=10).text
        add(_et_parse(page.split('class="part_list_2"', 1)[-1]))
        for off in range(1, ET_ROLL_MAX + 1):
            r = requests.post(ET_ROLL_URL, data={"offset": off, "tPage": "3", "tFile": f"{now:%Y%m%d}.xml",
                                                 "tOt": "0", "tSi": "100", "tAr": "0"},
                              headers={**ET_HEADERS, "Referer": "https://www.ettoday.net/news/news-list.htm"}, timeout=10)
            batch = _et_parse(r.text) if r.text.strip() not in ("", "null") else []
            add(batch)
            if not batch or batch[-1]["time"] < oldest:
                break
    except Exception:
        pass
    return items


@st.cache_data(ttl=3600, show_spinner=False)
def search_ettoday(word: str) -> list[dict]:
    """ETtoday 站內搜尋（新的在前），回傳前 5 則，標題後附日期"""
    items = []
    try:
        r = requests.get(ET_SEARCH_URL, params={"keywords": word}, headers=ET_HEADERS, timeout=10)
        for box in BeautifulSoup(r.text, "html.parser").select(".archive")[:5]:
            a, d = box.select_one(".box_2 h2 a[href]"), box.select_one(".box_2 .date")
            if a and a["href"].startswith("https://"):
                day = re.search(r"\d{4}-\d{2}-\d{2}", d.get_text() if d else "")
                items.append({"title": a.get_text(strip=True) + (f"（{day.group()}）" if day else ""),
                              "link": a["href"]})
    except Exception:
        pass
    return items


def _grams(text: str) -> set:
    t = re.sub(r"[\s\W_]+", "", text)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def _grams3(text: str) -> set:
    t = re.sub(r"[\s\W_]+", "", text)
    return {t[i:i + 3] for i in range(len(t) - 2)}


def _overlap(a: set, b: set) -> float:
    return len(a & b) / max(1, min(len(a), len(b)))


@st.cache_resource
def _et_memo() -> dict:
    """所有訪客共用：判斷過的結果、AI 給的搜尋詞、上次問 AI 的時間"""
    return {"judged": {}, "words": {}, "last_ai": 0.0, "v": 2}  # v：judged 存的格式改了就加 1，讓雲端舊快取作廢


def _gemini_key() -> str:
    try:
        key = st.secrets.get("GEMINI_API_KEY", "")
    except Exception:
        key = ""
    return key or os.environ.get("GEMINI_API_KEY", "")


def _ask_gemini(batch: list, key: str, specific: bool = False):
    """batch：[(新聞標題, [候選])] → {第幾則: (候選編號 0＝沒有, [搜尋詞])}；失敗回 None
    specific：要「這則獨有的事件詞」（單則複查用；主角新聞太多時，只搜人名會被淹沒）"""
    lines = []
    for i, (title, cands) in enumerate(batch, 1):
        lines.append(f"新聞{i}：{title}")
        lines += [f"  候選{j}：{c['title']}" + (f"（{c['time'][5:]}）" if c.get("time") else "")
                  for j, c in enumerate(cands, 1)] or ["  （沒有候選）"]
    prompt = ("以下每則新聞附幾則 ETtoday 的新聞標題當候選，括號是發稿時間或日期。\n"
              "1. match：候選中有沒有報導同一事件、或同一則話題的（同一人物或對象、同一件事或同一情境，"
              "例如同一品牌試穿遇到的同一類店員反應）；同一人物的另一件事、只是同類主題都不算。"
              "標題用字不同但講同一件事也算（例如「小五」與「第三起外遇」、「偷吃」與「親密關係」）。"
              "同一人物的系列新進展（再爆另一起、又有新說法）要對到講同一個進展的那則，不要對到前一個進展的舊稿。"
              "填候選編號，沒有就填 0。\n"
              "2. words：match 是 0 時，給 1～2 個最能在 ETtoday 站內搜到這則新聞的搜尋詞"
              + ("（3～4 個，每個詞不含空格、2～6 字。站內搜尋要整串一字不差出現在標題才搜得到，"
                 "所以用媒體標題常見的短說法，同一件事換幾種講法、同義詞也換著給（愛妻／妻子／老婆、出軌／外遇／偷吃），"
                 "例如「妻子聲明」「黃仁勳妻子」「黃仁勳道歉」「UNIQLO試穿」；"
                 "要點出這則獨有的事，不要只給人名）" if specific else
                 "（每個詞是不含空格的人名、品牌、地名或關鍵詞組，例如「UNIQLO試穿」「李文宗」）")
              + "；match 不是 0 就給空陣列。\n\n" + "\n".join(lines))
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                                 "responseSchema": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                                     "news": {"type": "INTEGER"}, "match": {"type": "INTEGER"},
                                     "words": {"type": "ARRAY", "items": {"type": "STRING"}}},
                                     "required": ["news", "match", "words"]}}}}
    if time.time() < _et_quota["until"]:
        return None
    codes = []
    for model in ET_CHECK_MODELS if specific else ET_MODELS:
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": key}, json=body,
                              timeout=15 if "lite" not in model else 40)  # Flash 塞車時會卡很久，早點換輕量版
            codes.append(r.status_code)
            if r.status_code != 200:
                continue
            arr = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
            return {int(x["news"]): (int(x["match"]), [re.sub(r"\s+", "", w) for w in x.get("words", []) if w.strip()][:4 if specific else 2])
                    for x in arr}
        except Exception:
            codes.append(0)
            continue
    _note_ai(codes)
    if codes and all(c == 429 for c in codes):
        _et_quota["until"] = time.time() + ET_QUOTA_COOLDOWN
        print("ET 比對：Gemini 額度用完（429），暫停 30 分鐘", flush=True)
    return None


def ettoday_matches(news_list: list) -> dict:
    """{新聞標題: ETtoday 相關新聞 {"title", "link"}}"""
    et = fetch_ettoday()
    et_grams = [(e, _grams(e["title"])) for e in et]
    memo, result, todo, best_text = _et_memo(), {}, [], {}
    neg_at = memo.setdefault("neg_at", {})
    for n in news_list:
        if "ettoday.net" in (n.get("link") or ""):
            continue
        g = _grams(n["title"])
        scored = sorted(((_overlap(g, eg), e) for e, eg in et_grams), key=lambda x: -x[0])[:5]
        if scored and scored[0][0] >= ET_TEXT_MIN:
            best_text[n["title"]] = scored[0][1]
        cands = [e for sc, e in scored if sc >= 0.1]
        links = {c["link"] for c in cands}
        words = memo["words"].get(n["title"], [])
        for w in ["".join(words)] * (len(words) > 1) + words:  # 合起來先搜（「UNIQLO試穿」搜得到、分開搜不到）
            for c in search_ettoday(w):
                if c["link"] not in links:
                    links.add(c["link"])
                    cands.append(c)
        cands = cands[:10]
        k = n["title"] + "|" + ",".join(c["link"] for c in cands)  # 候選換了（有新稿或搜到東西）才重問
        if k in memo["judged"] and (memo["judged"][k] or time.time() - neg_at.get(k, 0) < ET_NEG_TTL):
            if words or n["title"] not in memo["words"]:   # 站內搜尋詞都搜過了（或根本沒有詞可搜）才算判完，「未寫」才可信
                memo.setdefault("done", set()).add(n["title"])
            if memo["judged"][k]:
                result[n["title"]] = memo["judged"][k]
        elif cands or n["title"] not in memo["words"]:  # 沒候選也要問一次，讓 AI 給搜尋詞
            todo.append((n["title"], cands, k))
    key = _gemini_key()
    if todo and key and time.time() - memo["last_ai"] >= ET_AI_GAP:
        memo["last_ai"] = time.time()
        todo = todo[:ET_BATCH_MAX]
        ans = _ask_gemini([(t, c) for t, c, _ in todo], key)
        if ans is None:
            memo["last_ai"] = time.time() - ET_AI_GAP + ET_AI_RETRY
        if ans is not None:
            if len(memo["judged"]) > 3000:
                memo["judged"].clear()
                memo["words"].clear()
                memo.get("done", set()).clear()
                neg_at.clear()
            for i, (title, cands, k) in enumerate(todo, 1):
                j, words = ans.get(i, (0, []))
                memo["judged"][k] = cands[j - 1] if 1 <= j <= len(cands) else None
                if memo["judged"][k]:
                    result[title] = memo["judged"][k]
                    continue
                neg_at[k] = time.time()
                if words and title not in memo["words"]:
                    memo["words"][title] = words  # 下一輪拿去 ETtoday 站內搜尋
    # 標題用字很像的一律標（AI 偶爾會漏判；AI 還沒判斷到的也先靠這個）
    return {**best_text, **result}


ET_ERR = "error"  # ettoday_check 問不到 AI（沒金鑰、額度用完、全部塞車）：不能當成「沒寫」
ET_CHECK_CANDS = 60  # 單則複查最多給 AI 看幾則同主角近稿


def ettoday_check(title: str, alts: list = ()):
    """單則仔細查 ETtoday 寫了沒（Bot 推播前、媒體牆背景複查用）：同主角近稿最多 60 則全給 AI 看、單獨問，
    AI 說沒有就照它給的詞站內搜尋再問一次。最多問 2 次 AI。
    回 ET 稿＝已寫；None＝AI 確實判沒寫；ET_ERR＝AI 用不了（沒金鑰、額度用完），不知道寫了沒"""
    key = _gemini_key()
    if not key:
        return ET_ERR
    et = fetch_ettoday()
    grams = [_grams(x) for x in [title, *alts]]
    t3 = _grams3(title)
    scored = sorted(((max(_overlap(g, _grams(e["title"])) for g in grams),
                      len(t3 & _grams3(e["title"])), e) for e in et), key=lambda x: (-x[0], -x[1]))
    cands = [e for sc, _, e in scored[:8] if sc >= 0.1]
    # 同主角一天可能幾十篇，只挑用字最像的會漏掉講同一件事、但用詞不同的那篇（「愛妻聲明」vs「妻子聲明」）；
    # 單則複查只看這一則，把有共同三字詞（多半是人名）的近稿全給 AI 看
    cands += [e for _, n3, e in sorted(scored[8:], key=lambda x: -x[1]) if n3 >= 1][:ET_CHECK_CANDS]
    for _ in range(2):
        ans = _ask_gemini([(title, cands)], key, specific=True)
        if not ans:
            return ET_ERR
        j, words = ans.get(1) or next(iter(ans.values()), (0, []))  # 只問 1 則，AI 偶爾把編號填成 0
        if 1 <= j <= len(cands):
            return cands[j - 1]
        links, extra = {c["link"] for c in cands}, []
        results = [search_ettoday(w) for w in words]
        for i in range(5):  # 各詞的搜尋結果輪流取，免得前一個詞的結果把名額佔滿
            for r in results:
                if i < len(r) and r[i]["link"] not in links:
                    links.add(r[i]["link"])
                    extra.append(r[i])
        if not extra:
            return None
        cands = cands[:ET_CHECK_CANDS] + extra[:8]
    return None


ET_CHECK_N = 4         # 媒體牆每 ET_AI_GAP 最多單則複查幾則（每則問 AI 1～2 次，省免費額度）
ET_CHECK_NEG_TTL = 3600  # 複查說「沒寫」的，1 小時後才再查


def ettoday_recheck(news_list: list, et_map: dict) -> dict:
    """整批比對說「沒寫」的，由上往下用 ettoday_check 單則複查（跟找哏 Bot 推播前同一套）；
    在背景跑，結果記在共用 memo、所有訪客共享。回傳補上「已查到」結果的 et_map"""
    memo, out, now_t = _et_memo(), dict(et_map), time.time()
    checked = memo.setdefault("check", {})  # 標題 → (ET 稿或 None, 查的時間)
    todo = []
    for n in news_list:
        t = n["title"]
        if out.get(t) or "ettoday.net" in (n.get("link") or ""):
            continue
        hit, at = checked.get(t, (None, 0))
        if hit:
            out[t] = hit
        elif now_t - at >= ET_CHECK_NEG_TTL and t not in todo:
            todo.append(t)
    if todo and _gemini_key() and now_t - memo.get("check_last", 0) >= ET_AI_GAP:
        memo["check_last"] = now_t
        if len(checked) > 2000:
            checked.clear()

        def run(titles):  # 背景跑（Flash 塞車時一則可能要 1、2 分鐘），結果下次重新整理就看得到
            for t in titles:
                try:
                    res = ettoday_check(t)
                    if res != ET_ERR:  # AI 用不了不算「查過沒寫」，下次再查
                        checked[t] = (res, time.time())
                except Exception:
                    pass
        threading.Thread(target=run, args=(todo[:ET_CHECK_N],), daemon=True).start()
    return out


def et_tag_html(et) -> str:
    """「ETtoday相關」標籤＋相關新聞標題（超連結）"""
    if not et:
        return ""
    return (f' · <span class="et-tag">ETtoday相關</span> <a class="et-link" href="{html_mod.escape(et["link"])}" '
            f'target="_blank" rel="noopener">{html_mod.escape(et["title"])}</a>')


# ── 瀏覽暴衝偵測 ───────────────────────────────────────────────────
# 各家熱門榜沒有公開瀏覽數，改用「名次變化」推測。每 9 分鐘以上記一次各家熱門榜名次，符合任一項就算暴衝：
# 停滯移除：列為暴衝後連續 2 次重整名次都沒往前就移除；
# 空降：上一輪不在榜、這輪直接進前 5；急升：約 30 分鐘內升 5 名以上且進前 10；
# 多家同時上榜：同一話題同時在 3 家以上熱門榜前 10（標題用字相近的串成一群）。
# 紀錄放記憶體：防休眠程式每 10 分鐘開一次網站會一直累積；重新部署會歸零，約 30 分鐘後才有「急升」。
HOT_SOURCES = ["自由時報", "Yahoo 新聞", "東森新聞", "壹蘋新聞網", "中國時報", "聯合報熱門", "經濟日報", "鉅亨網", "三立新聞", "NOWnews", "鏡報", "鏡週刊", "CTWANT"]  # 中央社是最新列表，不算；三立 viewall/0 是「熱門即時新聞」（照熱度排，不是照時間）
SURGE_GAP = 540
SURGE_KEEP = 7200
SURGE_NEW_TOP = 5
SURGE_JUMP, SURGE_JUMP_TOP = 5, 10
SURGE_MULTI = 3
SURGE_STALE = 2   # 列為暴衝後，接下來連續 2 次重整名次都沒有往前，就從暴衝榜移除


@st.cache_resource
def _rank_log() -> dict:
    """所有訪客共用：[(時間, {媒體: [新聞，依名次]})]"""
    return {"snaps": [], "track": {}}


def record_ranks(all_news: list):
    log, now = _rank_log(), time.time()
    if log["snaps"] and now - log["snaps"][-1][0] < SURGE_GAP:
        return
    ranks: dict[str, list] = {}
    for n in all_news:
        if n["source"] in HOT_SOURCES and not n.get("fallback"):  # 退回 RSS 的是最新不是熱門，名次沒意義
            ranks.setdefault(n["source"], []).append(n)
    if ranks:
        log["snaps"] = [s for s in log["snaps"] if now - s[0] <= SURGE_KEEP] + [(now, ranks)]


def _nkey(n: dict) -> str:
    return n.get("link") or n["title"]


def detect_surges() -> list[dict]:
    """[{news, reasons, best}]：原因多的、名次高的在前"""
    snaps = _rank_log()["snaps"]
    if not snaps:
        return []
    now_t, cur = snaps[-1]
    prev = snaps[-2][1] if len(snaps) >= 2 else None
    old_t, old = next(((t, s) for t, s in reversed(snaps[:-1]) if now_t - t >= 25 * 60), (None, None))
    found: dict[str, dict] = {}

    def add(n, why, rank, fact=None):
        f = found.setdefault(_nkey(n), {"news": n, "reasons": [], "best": 99, "facts": []})
        f["reasons"].append(why)
        f["best"] = min(f["best"], rank)
        if fact:
            f["facts"].append(fact)  # 給通知規則用的結構化資料（不用再解析文字）

    for src, lst in cur.items():
        pr = {_nkey(x): i for i, x in enumerate(prev.get(src, []), 1)} if prev else {}
        od = {_nkey(x): i for i, x in enumerate(old.get(src, []), 1)} if old else {}
        for i, n in enumerate(lst, 1):
            k = _nkey(n)
            if pr and k not in pr and i <= SURGE_NEW_TOP:
                add(n, f"{src} 空降第 {i} 名", i, {"type": "new", "src": src, "rank": i})
            elif k in od and od[k] - i >= SURGE_JUMP and i <= SURGE_JUMP_TOP:
                add(n, f"{src} {round((now_t - old_t) / 60)} 分鐘 {od[k]}→{i} 名", i,
                    {"type": "jump", "src": src, "from": od[k], "to": i, "mins": round((now_t - old_t) / 60)})

    # 多家同時上榜：各家前 10 名，標題用字相近的串成一群（同一話題各家寫法不同，用串連的）
    tops = [(src, i, n, _grams(n["title"])) for src, lst in cur.items() for i, n in enumerate(lst[:10], 1)]
    group = list(range(len(tops)))

    def root(a):
        while group[a] != a:
            group[a] = group[group[a]]
            a = group[a]
        return a

    for a in range(len(tops)):
        for b in range(a + 1, len(tops)):
            ga, gb = tops[a][3], tops[b][3]
            if tops[a][0] != tops[b][0] and _overlap(ga, gb) >= 0.2 and len(ga & gb) >= 4:
                group[root(a)] = root(b)
    clusters: dict[int, list] = {}
    for a, t in enumerate(tops):
        clusters.setdefault(root(a), []).append(t)
    for members in clusters.values():
        srcs = list(dict.fromkeys(m[0] for m in members))
        if len(srcs) >= SURGE_MULTI:
            src, i, n, _ = min(members, key=lambda m: m[1])
            add(n, f"{len(srcs)} 家熱門榜同時上榜（{'、'.join(srcs)}）", i, {"type": "multi", "n": len(srcs), "srcs": srcs})

    # 停滯移除：列為暴衝後，接下來 SURGE_STALE 次重整名次都沒有往前（持平或後退），就不再列為暴衝
    track = _rank_log().setdefault("track", {})
    here = {}
    for lst in cur.values():
        for i, x in enumerate(lst, 1):
            here[_nkey(x)] = min(here.get(_nkey(x), 99), i)
    for k in [k for k in track if k not in here]:
        del track[k]  # 已掉出所有熱門榜，之後再上榜視為新的一輪
    for k, f in list(found.items()):
        rk = here.get(k, f["best"])
        tr = track.get(k)
        if tr is None:
            track[k] = {"rank": rk, "stale": 0, "t": now_t, "dead": False}
        elif tr["t"] < now_t:  # 新的一次重整才算一次
            tr["t"] = now_t
            if rk < tr["rank"]:
                tr["rank"], tr["stale"] = rk, 0
            else:
                tr["stale"] += 1
                if tr["stale"] >= SURGE_STALE:
                    tr["dead"] = True
        if track[k]["dead"]:
            del found[k]
    return sorted(found.values(), key=lambda f: (-len(f["reasons"]), f["best"]))[:8]


# ── 分類分頁 ───────────────────────────────────────────────────────
# 跟 LINE 找哏小幫手同一套邏輯（topics.py）：收訊號 → 串同話題 → 算熱度 → 前 50 名 → 分類，
# 點分類只看該類，依熱度排；Gemini 分類各自問（雲端讀不到舊機 Bot 的紀錄），問過的記在記憶體。

@st.cache_resource
def _cat_memo() -> dict:
    return {}


@st.cache_data(ttl=600, show_spinner=False)
def category_topics() -> list:
    import topics as tp
    from types import SimpleNamespace
    tp.use(SimpleNamespace(**globals()))  # Streamlit 跑的是 __main__，把這支的函式打包傳進去
    return tp.build_topics(_cat_memo())[0]


def _sync_cat_url():
    """切分頁／未寫開關時改網址（不重新載入），這樣網址還是可以直接分享"""
    cat = st.session_state.get("cat_pick")
    if cat in (None, "全部"):
        st.session_state.cat_pick = "全部"  # 再點一次已選的會取消，當成回到全部
        st.query_params.clear()
        return
    st.query_params.clear()
    st.query_params["cat"] = cat
    if st.session_state.get("cat_unwritten"):
        st.query_params["et"] = "未寫"


def topic_card_html(i: int, t: dict) -> str:
    et = t.get("et")
    et_html = et_tag_html(et) if et else ' · <span class="et-no">ETtoday未寫</span>'
    desc = (f'<div class="topic-desc">{html_mod.escape(t["threads_desc"][:80])}</div>'
            if t.get("threads_desc") and t["sources"] == 0 else "")
    gnews = [l for l in t["links"] if l.get("gnews")]  # 只有熱搜字的話題：列 Google 新聞搜到的標題
    desc += "".join(f'<div class="topic-news">📰 <a href="{html_mod.escape(l["link"])}" target="_blank" rel="noopener">'
                    f'{html_mod.escape(l["title"])}</a>（{html_mod.escape(l["source"])}）</div>' for l in gnews[:3])
    links = "".join(f'<a href="{html_mod.escape(l["link"])}" target="_blank" rel="noopener">{html_mod.escape(l["source"])}</a>'
                    for l in t["links"][:3] if not l.get("gnews"))
    # 整張卡片寫成一行：中間有空行的話 Markdown 會把後半段當成程式碼區塊
    return (f'<div class="news-card"><div class="news-rank {rank_class(i - 1)}">{i}</div><div class="news-body">'
            f'<a class="news-title-link" href="{html_mod.escape(t.get("link") or "#")}" target="_blank" rel="noopener">'
            f'{html_mod.escape(t["title"])}</a>'
            f'<div class="topic-why">熱度 {t["score"]}｜{html_mod.escape("｜".join(t["why"]))}</div>{desc}'
            f'<div class="news-meta">{f"<span class=topic-links>{links}</span>{et_html}" if links else et_html.removeprefix(" · ")}</div>'
            '</div></div>')


# ── Helpers ────────────────────────────────────────────────────────

def round_robin_top(all_news: list, n: int = 15) -> list:
    """中央社推播先全部上榜，其餘名額各來源輪流各取一篇，確保 Top N 不被單一媒體佔據"""
    pushed = [it for it in all_news if it.get("push")][:n]
    by_source: dict[str, list] = {}
    for item in all_news:
        if not item.get("push"):
            by_source.setdefault(item["source"], []).append(item)
    result: list = list(pushed)
    sources = list(by_source.keys())
    ptrs = {s: 0 for s in sources}
    while len(result) < n:
        added = False
        for s in sources:
            if ptrs[s] < len(by_source[s]):
                result.append(by_source[s][ptrs[s]])
                ptrs[s] += 1
                added = True
                if len(result) >= n:
                    break
        if not added:
            break
    return result


def time_ago(dt) -> str:
    if not dt:
        return ""
    diff = int((datetime.now(TW_TZ) - dt).total_seconds() / 60)
    if diff < 1:
        return "剛剛"
    if diff < 60:
        return f"{diff} 分鐘前"
    if diff < 1440:
        return f"{diff // 60} 小時前"
    return f"{diff // 1440} 天前"


def rank_class(i: int) -> str:
    return {0: "gold", 1: "silv", 2: "brnz"}.get(i, "")


def ptt_push_class(num: int) -> str:
    if num >= 100:
        return "ptt-push boom"
    if num >= 30:
        return "ptt-push green"
    return "ptt-push"


# ── Keyword cloud HTML ──────────────────────────────────────────────

def keyword_cloud_html(kws: list[str]) -> str:
    if not kws:
        return '<div style="color:#aaa;padding:30px;text-align:center">資料取得中...</div>'
    sizes = ["1.15rem", "1.0rem", "0.9rem", "0.82rem", "0.76rem"]
    out = '<div class="kw-cloud">'
    for i, kw in enumerate(kws):
        if i < 5:
            cls, sz = "kw-tag kw-hot",  sizes[0]
        elif i < 10:
            cls, sz = "kw-tag kw-warm", sizes[1]
        elif i < 16:
            cls, sz = "kw-tag kw-cool", sizes[2]
        else:
            cls, sz = "kw-tag kw-cool", sizes[3]
        kw_safe  = html_mod.escape(kw)
        kw_query = html_mod.escape(requests.utils.quote(kw))
        href = f"https://news.google.com/search?q={kw_query}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
        out += f'<a class="{cls}" style="font-size:{sz};text-decoration:none;" href="{href}" target="_blank" rel="noopener">{kw_safe}</a>'
    out += "</div>"
    return out


def notify_dropdown_html(items: list, et_map: dict) -> str:
    """網頁通知下拉選單：收合時顯示則數＋第一則，點開列出全部，每則標 ETtoday 有沒有出。原生 <details>，不用 JS。
    HTML 不能縮排或空行，否則 st.markdown 會當成程式碼區塊。"""
    esc = html_mod.escape
    rows = ""
    for n in items:
        line, _ = et_line_html([n["title"]], et_map)
        rows += (f'<div class="rv-row"><a class="notify-item rv-main" href="{esc(n.get("link") or "#")}" target="_blank" rel="noopener">'
                 f'<span class="notify-src">{esc(n["source"])}</span>{esc(n["title"] or "")}</a>{line}</div>')
    return ('<details class="notify-dd"><summary>'
            f'<span class="notify-label">🔔 網頁通知（{len(items)}）</span>'
            f'<span class="notify-latest">{esc(items[0]["title"] or "")}</span>'
            '<span class="notify-arrow">▼</span></summary>'
            f'<div class="notify-list">{rows}</div></details>')


def ettoday_text_match(news_list: list) -> dict:
    """只用標題字面比對 ET 近 30 小時的稿（不問 AI、不上站內搜尋）：{新聞標題: ET 稿}"""
    et_grams = [(e, _grams(e["title"])) for e in fetch_ettoday()]
    out = {}
    for n in news_list:
        if "ettoday.net" in (n.get("link") or ""):
            continue
        g = _grams(n["title"])
        best = max(((_overlap(g, eg), e) for e, eg in et_grams), key=lambda x: x[0], default=(0, None))
        if best[1] and best[0] >= ET_TEXT_MIN:
            out[n["title"]] = best[1]
    return out


def et_line_html(titles: list, et_map: dict, ai: bool = True):
    """ETtoday 狀態那一行：任一標題有 ET 稿＝✅已出（附連結）；全部判過沒有＝⚠️未寫；還沒判完＝⏳比對中。回傳 (html, 是否未寫)"""
    esc = html_mod.escape
    et = next((et_map[t] for t in titles if et_map.get(t)), None)
    if et:
        return (f'<div class="rv-et"><span class="rv-ok">✅ ET 已出</span> <a href="{esc(et["link"])}" '
                f'target="_blank" rel="noopener">{esc(et["title"])}</a></div>'), False
    if not ai:   # 競媒推播只做字面比對（不花 AI 額度）：沒對到不代表 ET 沒寫
        return '<div class="rv-et"><span class="rv-wait">🔎 ET 標題字面比對未見相似稿</span></div>', False
    if not all(_et_verified(t) for t in titles):
        return '<div class="rv-et"><span class="rv-wait">⏳ ET 比對中</span></div>', False
    return '<div class="rv-et"><span class="rv-no">⚠️ ET 未寫</span></div>', True


def _et_verified(title: str) -> bool:
    """這則標題已經跑完 ETtoday 比對流程（AI 判過、AI 給的站內搜尋詞也搜過，或單則複查過）；沒跑完就不能說「ET 未寫」"""
    memo = _et_memo()
    return title in memo.get("check", {}) or title in memo.get("done", ())


def merge_rival(items: list) -> list[dict]:
    """同一件事多家推播合成一則：標題用字相近（不同媒體、共同 2 字詞 ≥4 且重疊 ≥20%，跟話題分群同一套）串成一群。
    回傳 [{"members": 依推播時間早→晚, "latest": 最新一家的時間}]，新的群在前"""
    grams = [_grams(x["title"]) for x in items]
    parent = list(range(len(items)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            same_link = items[i]["link"] == items[j]["link"]
            inter = len(grams[i] & grams[j])
            if same_link or (items[i]["source"] != items[j]["source"] and inter >= 4 and _overlap(grams[i], grams[j]) >= 0.2):
                parent[root(i)] = root(j)
    groups: dict[int, list] = {}
    for i, x in enumerate(items):
        groups.setdefault(root(i), []).append(x)
    floor = datetime.min.replace(tzinfo=TW_TZ)
    out = []
    for g in groups.values():
        key = lambda x: x["pub"] or x["seen"] or floor
        members, seen_src = [], set()
        for x in sorted(g, key=key):      # 同一家只留一則
            if x["source"] not in seen_src:
                seen_src.add(x["source"])
                members.append(x)
        out.append({"members": members, "latest": max(key(x) for x in members)})
    out.sort(key=lambda g: g["latest"], reverse=True)
    return out


def rival_dropdown_html(groups: list, et_map: dict) -> str:
    """競媒推播下拉選單：同一件事多家合併，標出哪幾家推；ETtoday 有沒有出（有的附標題連結）。HTML 不能縮排或空行。"""
    esc = html_mod.escape
    rows, missing = "", 0
    for g in groups:
        ms = g["members"]
        chips = ""
        for x in ms:
            t = x["pub"] or x["seen"]
            when = "" if t is None else " " + t.strftime("%H:%M") + ("" if x["pub"] else " 首見")
            chips += f'<a class="rv-chip" href="{esc(x["link"])}" target="_blank" rel="noopener">{esc(x["source"])}{when}</a>'
        head = f'<div class="rv-srcs"><span class="rv-n">{len(ms)} 家推播</span>{chips}</div>'
        st_html, _ = et_line_html([x["title"] for x in ms], et_map, ai=False)
        missing += any(et_map.get(x["title"]) for x in ms)
        rows += (f'<div class="rv-row">{head}<a class="notify-item rv-main" href="{esc(ms[0]["link"])}" '
                 f'target="_blank" rel="noopener">{esc(ms[0]["title"])}</a>{st_html}</div>')
    top = groups[0]["members"][0]
    return ('<details class="notify-dd"><summary>'
            f'<span class="notify-label">📡 競媒推播（{len(groups)}）</span>'
            f'<span class="notify-latest">字面比對 ET 已出 {missing} 則｜{esc(top["source"])}：{esc(top["title"])}</span>'
            '<span class="notify-arrow">▼</span></summary>'
            f'<div class="notify-list">{rows}</div></details>')


MASTHEAD_CSS = """
.mw-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    background: #1b1b1b;
    border-top: 5px solid #e94c15;
    border-bottom: 3px solid #e94c15;
    border-left: none; border-right: none;
    border-radius: 0;
    padding: 14px 24px;
    margin-bottom: 14px;
    box-shadow: none;
}
.mw-title { font-family: 'PingFang TC', 'Microsoft JhengHei', 'Noto Sans TC', Arial, sans-serif; font-size: 1.6rem; font-weight: 800; color: #ffffff; letter-spacing: 1px; }
.mw-subtitle { font-size: .63rem; color: #aaa; letter-spacing: 2px; text-transform: uppercase; margin-top: 3px; }
.mw-live { display: flex; align-items: center; gap: 8px; }
.live-dot {
    width: 8px; height: 8px; background: #e94c15;
    border-radius: 50%;
    animation: blink 1.6s ease-in-out infinite;
}
@keyframes blink {
    0%,100% { opacity:1; }
    50%      { opacity:.2; }
}
.live-text { color: #e94c15; font-size: .72rem; font-weight: 700; letter-spacing: 2px; text-transform: uppercase; }
.mw-online { color: #ddd; font-size: .72rem; font-weight: 700; letter-spacing: 1px; margin-left: 10px; padding-left: 10px; border-left: 1px solid #555; }
.mw-time { color: #ffffff; font-size: 1.1rem; font-weight: 700; font-family: 'Courier New', monospace; text-align: right; }
.mw-date { color: #bbb; font-size: .67rem; text-align: right; letter-spacing: 1px; }
.mw-updated { color: #bbb; font-size: .67rem; text-align: right; letter-spacing: 1px; margin-top: 2px; }
.mw-right { display: flex; align-items: center; gap: 14px; }
.mw-theme-btn {
    display: flex; align-items: center; gap: 8px; border: none; background: transparent;
    cursor: pointer; padding: 0; font: inherit;
}
.mw-theme-label { color: #ddd; font-size: .72rem; font-weight: 700; letter-spacing: 1px; }
.mw-switch {
    position: relative; width: 36px; height: 20px; border-radius: 10px;
    background: #666; transition: background .2s;
}
.mw-switch::after {
    content: ""; position: absolute; top: 2px; left: 2px; width: 16px; height: 16px;
    border-radius: 50%; background: #ffffff; box-shadow: 0 1px 3px rgba(0,0,0,.25); transition: transform .2s;
}
.mw-theme-btn[aria-checked="true"] .mw-switch { background: #22c55e; }
.mw-theme-btn[aria-checked="true"] .mw-switch::after { transform: translateX(16px); }
.mw-theme-btn:hover .mw-theme-label { color: #ff7a3d; }

/* 深色模式 */
html.mw-dark, html.mw-dark body { background: #000000 !important; }
.mw-dark .mw-header { background: #0b0b0b; border-top-color: #e94c15; border-bottom-color: #222222; box-shadow: none; }
.mw-dark .mw-title { color: #ffffff; }
.mw-dark .mw-time { color: #22c55e; }
.mw-dark .mw-subtitle, .mw-dark .mw-date, .mw-dark .mw-updated { color: #6f6f6f; }
.mw-dark .live-dot { background: #ff7a3d; }
.mw-dark .mw-online { color: #b0b0b0; border-left-color: #333; }
.mw-dark .live-text { color: #ff7a3d; }
.mw-dark .mw-theme-label { color: #b0b0b0; }
.mw-dark .mw-theme-btn:hover .mw-theme-label { color: #ff7a3d; }
"""


# ── 在線人數 ───────────────────────────────────────────────────────
# 用 Streamlit 目前連線中的分頁數（關掉分頁就斷線、馬上扣掉）；
# 防休眠程式和截圖用的無頭瀏覽器（HeadlessChrome）不算。畫面每 5 分鐘自動更新時才會刷新數字。
@st.cache_resource
def _viewer_bots() -> dict:
    """所有訪客共用：{session_id: 是不是機器人}"""
    return {}


def online_count():
    try:
        from streamlit.runtime import get_instance
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        ua = st.context.headers.get("User-Agent", "") or ""
        bots = _viewer_bots()
        bots[get_script_run_ctx().session_id] = "HeadlessChrome" in ua or "bot" in ua.lower()
        active = [info.session.id for info in get_instance()._session_mgr.list_active_sessions()]
        for sid in [k for k in bots if k not in active]:
            bots.pop(sid, None)
        return sum(1 for sid in active if not bots.get(sid, False))
    except Exception:
        return None  # Streamlit 內部介面改版就不顯示


# ── Main ───────────────────────────────────────────────────────────

def main():
    now = datetime.now(TW_TZ)
    online = online_count()
    online_html = f'<span class="mw-online">👀 {online} 人在線上</span>' if online else ''

    # ── Header ──────────────────────────────────────────────────
    # 用 components.html（iframe）渲染，時鐘才能用 JS 每秒跳動；st.markdown 不執行 script
    components.html(f"""
    <style>
    html, body {{ margin: 0; padding: 0 1px; background: #f3f3f3;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang TC", "Noto Sans TC", sans-serif; }}
{MASTHEAD_CSS}
    .mw-header {{ margin-bottom: 0; }}
    </style>
    <div class="mw-header">
        <div>
            <div class="mw-title">ETtoday競媒監測器</div>
            <div class="mw-subtitle">即時媒體熱度監測 · LifeOS</div>
        </div>
        <div class="mw-live">
            <div class="live-dot"></div>
            <span class="live-text">LIVE 即時更新中</span>
            {online_html}
        </div>
        <div class="mw-right">
            <button class="mw-theme-btn" id="mw-theme-btn" role="switch" aria-checked="false" title="切換深色／淺色"><span class="mw-theme-label">深色模式</span><span class="mw-switch"></span></button>
            <div>
                <div class="mw-time" id="mw-clock">{now.strftime('%H:%M:%S')}</div>
                <div class="mw-date" id="mw-date">{now.strftime('%Y/%m/%d')} (週{WEEKDAY[now.weekday()]})</div>
                <div class="mw-updated">最後更新 {now.strftime('%H:%M:%S')}</div>
            </div>
        </div>
    </div>
    <script>
    // 深色模式：選擇存在父頁面 localStorage，沒選過就跟系統設定；
    // 把 mw-dark 加在父頁面 <html>（主頁 CSS 用）和自己的 <html>（標題列用）
    const THEME_KEY = "mw-theme";
    function loadTheme() {{
        try {{ const t = window.parent.localStorage.getItem(THEME_KEY); if (t) return t; }} catch (e) {{}}
        return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    }}
    function applyTheme(t) {{
        const dark = t === "dark";
        document.documentElement.classList.toggle("mw-dark", dark);
        try {{ window.parent.document.documentElement.classList.toggle("mw-dark", dark); }} catch (e) {{}}
        document.getElementById("mw-theme-btn").setAttribute("aria-checked", dark);
    }}
    let theme = loadTheme();
    applyTheme(theme);
    document.getElementById("mw-theme-btn").addEventListener("click", () => {{
        theme = theme === "dark" ? "light" : "dark";
        try {{ window.parent.localStorage.setItem(THEME_KEY, theme); }} catch (e) {{}}
        applyTheme(theme);
    }});

    const WD = "一二三四五六日";
    function tick() {{
        // 以台北時區取時間，不受觀看者電腦時區影響
        const p = Object.fromEntries(new Intl.DateTimeFormat("en-CA", {{
            timeZone: "Asia/Taipei", hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit",
            hour: "2-digit", minute: "2-digit", second: "2-digit", weekday: "short"
        }}).formatToParts(new Date()).map(x => [x.type, x.value]));
        const wd = WD["MonTueWedThuFriSatSun".indexOf(p.weekday) / 3];
        document.getElementById("mw-clock").textContent = `${{p.hour}}:${{p.minute}}:${{p.second}}`;
        document.getElementById("mw-date").textContent = `${{p.year}}/${{p.month}}/${{p.day}} (週${{wd}})`;
    }}
    tick();
    setInterval(tick, 1000);

    // 看門狗：每次刷新這個 iframe 都會重建，LOADED 跟著重設。
    // 若超過 11 分鐘沒刷新（睡眠喚醒、背景分頁、連線斷掉導致 st_autorefresh 失效），整頁重載。
    // iframe 沒有 allow-top-navigation，所以把 reload 腳本塞進父頁面執行。
    const LOADED = Date.now();
    setInterval(() => {{
        if (Date.now() - LOADED < 11 * 60 * 1000) return;
        try {{
            const s = window.parent.document.createElement("script");
            s.textContent = "window.location.reload()";
            window.parent.document.head.appendChild(s);
        }} catch (e) {{ window.parent.location.reload(); }}
    }}, 30000);
    </script>
    """, height=96)

    # ── Fetch all data ───────────────────────────────────────────
    with st.spinner("載入資料中..."):
        keywords      = fetch_keywords()
        all_news      = fetch_news()
        ptt_goss      = fetch_ptt("Gossiping", 10)
        threads_data  = fetch_threads_trending()

    today = now.date()
    today_news = [n for n in all_news if n["pub"] and n["pub"].date() == today]
    source_counts: dict[str, int] = {}
    for n in all_news:
        source_counts[n["source"]] = source_counts.get(n["source"], 0) + 1
    # 點右欄「媒體來源統計」會帶 ?src=媒體名，中間改列該媒體全部新聞
    selected_src = st.query_params.get("src", "")
    if selected_src not in source_counts:
        selected_src = ""
    # 分類分頁：?cat=政治（&et=未寫 只看 ETtoday 還沒寫的）；選了分類就不看單一媒體
    import topics as tp
    if "cat_pick" not in st.session_state:  # 第一次進來照網址；之後照分頁按鈕
        q = st.query_params.get("cat", "")
        st.session_state.cat_pick = q if q in tp.CATS else "全部"
        st.session_state.cat_unwritten = st.query_params.get("et", "") == "未寫"
    selected_cat = st.session_state.cat_pick if st.session_state.cat_pick in tp.CATS else ""
    only_unwritten = bool(selected_cat) and st.session_state.get("cat_unwritten", False)
    if selected_cat:
        selected_src = ""
    threads_topics = threads_data.get("topics", [])
    threads_updated = threads_data.get("updated_at")

    # ── 通知下拉選單位子：內容＝網頁通知功能的通知（暴衝／ETtoday 未寫…），算完通知再填 ──
    notify_slot = st.empty()
    rival_slot = st.empty()   # 競媒推播下拉選單：放在網頁通知下方

    st.segmented_control("分類", ["全部"] + tp.CATS, key="cat_pick", on_change=_sync_cat_url,
                         format_func=lambda c: c if c == "全部" else f"{tp.CAT_ICON[c]} {c}",
                         label_visibility="collapsed")

    # ── Main 3 columns ───────────────────────────────────────────
    left, center, right = st.columns([1.1, 2.1, 1.1])

    # ── LEFT ──
    with left:
        t_threads, t_fb, t_ig = st.tabs(["Threads", "Facebook", "Instagram"])
        muse = fetch_muse()
        for tab, plat, name in ((t_fb, "facebook", "Facebook"), (t_ig, "instagram", "Instagram")):
            with tab:
                if any(v["platform"] == plat for v in muse.get("items", [])):
                    st.caption("Muse（AI）整理，摘要可能有誤，引用前請點原始貼文查證")
                    st.markdown(muse_html(muse, (plat,)), unsafe_allow_html=True)
                else:
                    st.markdown(f'<div style="color:#aaa;padding:16px;text-align:center">目前沒有 {name} 熱門資料</div>', unsafe_allow_html=True)
        with t_threads:
            st.markdown('<div class="sec-title">🧵 Threads 最新趨勢話題</div>', unsafe_allow_html=True)
            if threads_topics:
                for topic in threads_topics[:15]:
                    t    = html_mod.escape(topic["title"])
                    u    = html_mod.escape(topic.get("link", "#"))
                    desc = html_mod.escape(topic.get("description", ""))
                    count = html_mod.escape(topic.get("count", ""))
                    desc_html = f'<div class="threads-desc">{desc}</div>' if desc else ""
                    st.markdown(f"""
                    <div class="threads-card">
                        <a class="threads-title" href="{u}" target="_blank" rel="noopener">{t}</a>
                        {desc_html}
                        <div class="threads-count">{count}</div>
                    </div>""", unsafe_allow_html=True)
                if threads_updated:
                    try:
                        upd = datetime.fromisoformat(threads_updated).strftime('%H:%M')
                        st.markdown(
                            f'<div style="color:#aaa;font-size:.62rem;text-align:right;margin-top:4px">更新：{upd}</div>',
                            unsafe_allow_html=True,
                        )
                    except Exception:
                        pass
            else:
                st.markdown('<div style="color:#aaa;padding:16px;text-align:center">Threads 資料尚未抓取</div>', unsafe_allow_html=True)

    # ── CENTER ──
    with center:
        record_ranks(all_news)
        if selected_cat:
            with st.spinner("整理分類話題中..."):
                cat_all = [dict(t) for t in category_topics() if t.get("cat") == selected_cat]
                et_map = ettoday_matches([{"title": t["title"], "link": t["link"]} for t in cat_all])
                et_map = ettoday_recheck(cat_all, et_map)
            for t in cat_all:
                t["et"] = et_map.get(t["title"])
            shown = [t for t in cat_all if not t["et"]] if only_unwritten else cat_all
            what = "ETtoday還沒寫的" if only_unwritten else "熱門"
            st.markdown(f'<div class="sec-title">{tp.CAT_ICON[selected_cat]} {selected_cat}｜{what}話題 {len(shown)} 則（依熱度排）</div>',
                        unsafe_allow_html=True)
            st.toggle("只看ETtoday未寫", key="cat_unwritten", on_change=_sync_cat_url)
            if not shown:
                st.markdown(f'<div class="surge-empty">目前沒有{what}{selected_cat}話題</div>', unsafe_allow_html=True)
            st.markdown("".join(topic_card_html(i, t) for i, t in enumerate(shown, 1)), unsafe_allow_html=True)
        else:
            surges = detect_surges()
            st.markdown('<div class="sec-title">🚀 瀏覽暴衝（熱門榜名次推測）</div>', unsafe_allow_html=True)
            if not surges:
                msg = ("名次紀錄累積中，約 10 分鐘後開始偵測" if len(_rank_log()["snaps"]) < 2
                       else "目前沒有暴衝稿件")
                st.markdown(f'<div class="surge-empty">{msg}</div>', unsafe_allow_html=True)
            surge_slot = st.empty()
            if selected_src:
                src_news = [n for n in all_news if n["source"] == selected_src]
                st.markdown(f'<div class="sec-title">📰 {html_mod.escape(selected_src)}｜全部 {len(src_news)} 則</div>'
                            '<a class="src-back" href="?" target="_self">← 回到 Top 15（各媒體均攤）</a>',
                            unsafe_allow_html=True)
                news_list = src_news
            else:
                st.markdown('<div class="sec-title">📰 即時熱門新聞 Top 15（各媒體均攤）</div>', unsafe_allow_html=True)
                news_list = round_robin_top(all_news, 15)
            check_list = [f["news"] for f in surges] + [n for n in news_list if n not in [f["news"] for f in surges]]
            et_map = ettoday_recheck(check_list, ettoday_matches(check_list))  # 暴衝先查，再來是榜單由上往下
            if surges:
                cards = ""
                for f in surges:
                    n = f["news"]
                    et_html = et_tag_html(et_map.get(n["title"]))
                    cards += f"""
                <div class="news-card surge-card">
                    <div class="news-rank">🚀</div>
                    <div class="news-body">
                        <a class="news-title-link" href="{html_mod.escape(n.get('link') or '#')}" target="_blank" rel="noopener">{html_mod.escape(n['title'])}</a>
                        <div class="surge-why">{html_mod.escape('｜'.join(f['reasons']))}</div>
                        <div class="news-meta"><span class="news-src">📌 {html_mod.escape(n['source'])}</span>{et_html}</div>
                    </div>
                </div>"""
                surge_slot.markdown(cards, unsafe_allow_html=True)
            for i, news in enumerate(news_list):
                rc = rank_class(i)
                rank_num = i + 1
                raw_title = news["title"] or "（標題載入中）"
                display_title = html_mod.escape(raw_title[:50] + "…" if len(raw_title) > 50 else raw_title)
                link = html_mod.escape(news.get("link") or "#")
                source = html_mod.escape(news["source"])
                ago = time_ago(news["pub"])
                ago_html = f' · {html_mod.escape(ago)}' if ago else ''
                et_html = et_tag_html(et_map.get(news["title"]))
                if news.get("push"):
                    et_html = '<span class="push-tag">中央社推播</span>' + et_html
                    if news.get("pub"):
                        ago_html = f' · {news["pub"].strftime("%H:%M")} 發稿（{html_mod.escape(ago)}）'
                    if news.get("push_at"):
                        ago_html += f' · {datetime.fromtimestamp(news["push_at"], TW_TZ).strftime("%H:%M")} 上推播'
                st.markdown(f"""
                <div class="news-card">
                    <div class="news-rank {rc}">{rank_num}</div>
                    <div class="news-body">
                        <a class="news-title-link" href="{link}" target="_blank" rel="noopener">
                            {display_title}
                        </a>
                        <div class="news-meta">
                            <span class="news-src">📌 {source}</span>{ago_html}{et_html}
                        </div>
                    </div>
                </div>""", unsafe_allow_html=True)

    # ── RIGHT ──
    with right:
        st.markdown('<div class="sec-title">🔍 Google 熱搜字</div>', unsafe_allow_html=True)
        st.markdown(keyword_cloud_html(keywords), unsafe_allow_html=True)

        st.markdown("<div style='margin:10px 0'></div>", unsafe_allow_html=True)

        st.markdown('<div class="sec-title">💬 PTT 八卦板 熱門</div>', unsafe_allow_html=True)
        if ptt_goss:
            for p in ptt_goss[:8]:
                t = html_mod.escape(p['title'])
                u = html_mod.escape(p['url'])
                st.markdown(f"""
                <div class="ptt-card">
                    <a class="ptt-title" href="{u}" target="_blank" rel="noopener" title="{t}">{t}</a>
                    <div class="{ptt_push_class(p['push_num'])}">{p['push']}</div>
                </div>""", unsafe_allow_html=True)
        else:
            st.markdown('<div style="color:#aaa;padding:16px;text-align:center">暫時無法取得</div>', unsafe_allow_html=True)

        st.markdown("<div style='margin:10px 0'></div>", unsafe_allow_html=True)

        st.markdown('<div class="sec-title">📊 媒體來源統計</div>', unsafe_allow_html=True)
        total = sum(source_counts.values()) or 1
        for src, cnt in sorted(source_counts.items(), key=lambda x: x[1], reverse=True):
            pct = int(cnt / total * 100)
            # 再點一次已選的媒體＝取消，回到 Top 15
            href = "?" if src == selected_src else "?src=" + quote(src)
            active = " active" if src == selected_src else ""
            st.markdown(f"""
            <a class="src-row{active}" href="{href}" target="_self" title="列出{html_mod.escape(src)}全部新聞">
                <div class="src-name">{html_mod.escape(src)}</div>
                <div class="src-count">{cnt} 則</div>
            </a>
            <div style="padding:0 4px;margin-bottom:6px;">
                <div class="src-bar" style="width:{pct}%"></div>
            </div>""", unsafe_allow_html=True)

    # ── 通知規則（純程式比對，不用 AI）：整理事實清單交給瀏覽器端比對、發通知 ──
    rival, et_all, rival_groups = [], {}, []
    try:
        rival = fetch_rival_push()[:RIVAL_SHOW]
        rival_groups = merge_rival(rival)
    except Exception as e:
        print("rival error:", e)
    try:
        import notify
        facts_topics = [dict(t) for t in category_topics()[:notify.TOPIC_LIMIT] if t["score"] >= notify.TOPIC_FLOOR]
        # 競媒推播、暴衝、話題合在一起比對 ETtoday（AI 有間隔限制，分兩次呼叫第二次會被擋）
        surges = detect_surges()
        # 競媒推播不進 AI 比對（省額度，只做字面比對顯示）；暴衝新聞優先（AI 一輪有名額）
        batch = ([{"title": f["news"]["title"], "link": f["news"].get("link", "")} for f in surges]
                 + [{"title": t["title"], "link": t["link"]} for t in facts_topics])
        batch = list({b["title"]: b for b in batch}.values())
        if batch:
            et_all = ettoday_recheck(batch, ettoday_matches(batch))
        for t in facts_topics:
            t["et"] = et_all.get(t["title"])
        rival_facts = []   # 競媒推播只顯示，不判「ET 未寫」所以不發通知
        facts = notify.build_facts(surges, facts_topics, category_topics(), rival_facts)
        components.html(notify.script_html(facts), height=0)
        # 下拉選單顯示目前符合通知規則的內容（用預設門檻；個人門檻存在各人瀏覽器，伺服器端看不到）
        alerts, seen_ids = [], set()
        for a in notify.evaluate(facts, notify.merged_cfg({})):
            if a["id"] not in seen_ids:
                seen_ids.add(a["id"])
                alerts.append({"title": a["body"], "link": a["link"], "source": a["title"]})
        if alerts:
            notify_slot.markdown(notify_dropdown_html(alerts[:12], et_all), unsafe_allow_html=True)
    except Exception as e:  # 通知壞了不能拖垮整個網站
        print("notify error:", e)
    try:
        if rival:
            rival_et = ettoday_text_match([{"title": x["title"], "link": x["link"]} for x in rival])
            rival_slot.markdown(rival_dropdown_html(rival_groups, {**rival_et, **{k: v for k, v in et_all.items() if v}}), unsafe_allow_html=True)
    except Exception as e:
        print("rival render error:", e)

    # ── Footer ──────────────────────────────────────────────────
    st.markdown(f"""
    <div class="mw-footer">
        資料來源：Google Trends · 中央社即時 · 熱門排行（自由 / Yahoo / 東森 / 壹蘋 / 中時 / 聯合報 / 經濟日報 / 鉅亨 / 三立 / NOWnews / 鏡報 / 鏡週刊 / CTWANT） · PTT &nbsp;｜&nbsp;
        更新時間：{now.strftime('%Y-%m-%d %H:%M:%S')} (台北 UTC+8) &nbsp;｜&nbsp;
        每 5 分鐘自動刷新<br>{ai_stats_html()}
    </div>
    """, unsafe_allow_html=True)


if __name__ == "__main__":  # streamlit run 時 __name__ 是 __main__；找哏 Agent import 時不跑畫面
    main()
