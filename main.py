import uuid
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from collections import defaultdict
import re
import hashlib
import json
import os

import requests
from newsapi import NewsApiClient
from fastapi import FastAPI, Request, Form, File, UploadFile, Depends, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import create_engine, Column, String, Text, DateTime, Integer, JSON, Float, Boolean
from sqlalchemy.orm import sessionmaker, declarative_base, Session

# -------------------------
# APP SETUP
# -------------------------

app = FastAPI()
os.makedirs("templates", exist_ok=True)
templates = Jinja2Templates(directory="templates")

# -------------------------
# CONFIG
# -------------------------

NEWS_API_KEY = "ab024e4520ce47b3a2496fdc4771caa0"
GOOGLE_API_KEY = "AIzaSyANanlGFproIP1L22FN8C1NFwv58fRj88w"
GOOGLE_CSE_ID = "945f47a7a68124fc0"
REDDIT_CLIENT_ID = "YOUR_REDDIT_CLIENT_ID"
REDDIT_CLIENT_SECRET = "YOUR_REDDIT_SECRET"
TESSERACT_PATH = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
SECRET_KEY = "srverityai_secret_2024"

OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = "llama3"

CATEGORIES = [
    "Politics", "Health", "Science", "Technology",
    "Sports", "Business", "Entertainment", "Environment",
    "Social Media Rumor", "Other"
]

CATEGORY_RISK_BASE = {
    "Health": 9, "Politics": 8, "Finance": 8,
    "Science": 6, "Technology": 5, "Business": 7,
    "Environment": 6, "Sports": 3, "Entertainment": 3,
    "Social Media Rumor": 9, "Other": 5
}

SOURCE_CREDIBILITY = {
    "reuters": 98, "associated press": 97, "ap": 97,
    "bbc": 95, "bbc news": 95, "the guardian": 92,
    "new york times": 91, "washington post": 90,
    "the hindu": 90, "ndtv": 85, "al jazeera": 88,
    "bloomberg": 92, "financial times": 93,
    "times of india": 82, "hindustan times": 80,
    "india today": 80, "the wire": 78,
    "anadolu agency": 78, "anadolu ajansı": 78,
    "business standard": 82, "the print": 78,
    "scroll": 75, "the quint": 72,
    "wikipedia": 70, "substack": 55, "medium": 50,
    "youtube": 52, "reddit": 45,
    "duckduckgo": 60, "google news": 65,
    "default": 50
}

# Known source locations for map
SOURCE_LOCATIONS = {
    "times of india": {"lat": 19.0760, "lng": 72.8777, "city": "Mumbai"},
    "hindustan times": {"lat": 28.6139, "lng": 77.2090, "city": "New Delhi"},
    "ndtv": {"lat": 28.6139, "lng": 77.2090, "city": "New Delhi"},
    "the hindu": {"lat": 13.0827, "lng": 80.2707, "city": "Chennai"},
    "india today": {"lat": 28.6139, "lng": 77.2090, "city": "New Delhi"},
    "the print": {"lat": 28.6139, "lng": 77.2090, "city": "New Delhi"},
    "the wire": {"lat": 28.6139, "lng": 77.2090, "city": "New Delhi"},
    "business standard": {"lat": 19.0760, "lng": 72.8777, "city": "Mumbai"},
    "bbc": {"lat": 51.5074, "lng": -0.1278, "city": "London"},
    "bbc news": {"lat": 51.5074, "lng": -0.1278, "city": "London"},
    "the guardian": {"lat": 51.5074, "lng": -0.1278, "city": "London"},
    "reuters": {"lat": 51.5074, "lng": -0.1278, "city": "London"},
    "al jazeera": {"lat": 25.2854, "lng": 51.5310, "city": "Doha"},
    "anadolu agency": {"lat": 39.9334, "lng": 32.8597, "city": "Ankara"},
    "anadolu ajansı": {"lat": 39.9334, "lng": 32.8597, "city": "Ankara"},
    "new york times": {"lat": 40.7128, "lng": -74.0060, "city": "New York"},
    "washington post": {"lat": 38.9072, "lng": -77.0369, "city": "Washington DC"},
    "bloomberg": {"lat": 40.7128, "lng": -74.0060, "city": "New York"},
    "financial times": {"lat": 51.5074, "lng": -0.1278, "city": "London"},
    "substack": {"lat": 37.7749, "lng": -122.4194, "city": "San Francisco"},
    "wikipedia": {"lat": 37.7749, "lng": -122.4194, "city": "San Francisco"},
}

# -------------------------
# HELPERS
# -------------------------

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()

def get_source_credibility(source_name: str) -> dict:
    source_lower = source_name.lower()
    score = SOURCE_CREDIBILITY.get("default", 50)
    for key, val in SOURCE_CREDIBILITY.items():
        if key in source_lower:
            score = val
            break
    if score >= 85:
        tier, color, bg, badge = "High", "#155724", "#d4edda", "✅"
    elif score >= 65:
        tier, color, bg, badge = "Medium", "#856404", "#fff3cd", "⚠️"
    else:
        tier, color, bg, badge = "Low", "#721c24", "#f8d7da", "❗"
    return {"score": score, "tier": tier, "color": color, "bg": bg, "badge": badge}

def get_source_location(source_name: str) -> dict:
    source_lower = source_name.lower()
    for key, loc in SOURCE_LOCATIONS.items():
        if key in source_lower:
            return loc
    return None

def generate_confidence_explanation(sources: list, verdict: str) -> str:
    if not sources:
        return "No sources found — verdict based on AI knowledge only."
    high = [s for s in sources if s.get("credibility_tier") == "High"]
    medium = [s for s in sources if s.get("credibility_tier") == "Medium"]
    low = [s for s in sources if s.get("credibility_tier") == "Low"]
    total = len(sources)
    parts = []
    if high:
        parts.append(f"{len(high)} high-credibility source{'s' if len(high) > 1 else ''} (e.g. {high[0]['source']})")
    if medium:
        parts.append(f"{len(medium)} medium-credibility source{'s' if len(medium) > 1 else ''}")
    if low:
        parts.append(f"{len(low)} lower-credibility source{'s' if len(low) > 1 else ''}")

    explanation = f"Based on {total} source{'s' if total > 1 else ''}: {', '.join(parts)}. "

    if verdict == "True":
        explanation += "Sources consistently support this claim."
    elif verdict == "False":
        explanation += "Sources clearly contradict this claim."
    elif verdict == "Misleading":
        explanation += "Sources partially confirm but important context is missing."
    else:
        explanation += "Insufficient direct evidence found across sources."

    return explanation

# -------------------------
# DATABASE
# -------------------------

DATABASE_URL = "sqlite:///./factcheck.db"
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()

class User(Base):
    __tablename__ = "users"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    username = Column(String, unique=True, nullable=False)
    email = Column(String, unique=True, nullable=False)
    password_hash = Column(String, nullable=False)
    reputation_points = Column(Integer, default=0)
    badge = Column(String, default="Newcomer")
    total_submissions = Column(Integer, default=0)
    total_feedback = Column(Integer, default=0)
    accurate_feedback = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

class Submission(Base):
    __tablename__ = "submissions"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, default=None)
    username = Column(String, default="Anonymous")
    claim = Column(Text)
    ai_result = Column(Text)
    verdict = Column(String)
    confidence = Column(Integer)
    confidence_explanation = Column(Text, default=None)
    sources = Column(JSON)
    source_locations = Column(JSON, default=None)
    category = Column(String, default="Other")
    risk_score = Column(Integer, default=5)
    risk_level = Column(String, default="Medium")
    community_verdict = Column(String, default=None)
    community_reasoning = Column(Text, default=None)
    community_ai_response = Column(Text, default=None)
    agree_count = Column(Integer, default=0)
    disagree_count = Column(Integer, default=0)
    source_url = Column(String, default=None)
    image_text = Column(Text, default=None)
    version = Column(Integer, default=1)
    verdict_history = Column(JSON, default=None)
    viral_count = Column(Integer, default=0)
    is_viral_alert = Column(Boolean, default=False)
    is_auto_checked = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

class Feedback(Base):
    __tablename__ = "feedback"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    submission_id = Column(String)
    user_id = Column(String, default=None)
    username = Column(String, default="Anonymous")
    vote = Column(String)
    reasoning = Column(Text)
    community_verdict = Column(String)
    created_at = Column(DateTime, default=datetime.utcnow)

class DigestEntry(Base):
    __tablename__ = "digest"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    date = Column(String)
    content = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow)

class BreakingNewsClaim(Base):
    __tablename__ = "breaking_news"
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    headline = Column(Text)
    source = Column(String)
    url = Column(String)
    verdict = Column(String, default=None)
    ai_result = Column(Text, default=None)
    checked_at = Column(DateTime, default=datetime.utcnow)

Base.metadata.create_all(bind=engine)

# -------------------------
# SESSION HELPERS
# -------------------------

def get_current_user(request: Request):
    user_id = request.cookies.get("user_id")
    if not user_id:
        return None
    db = SessionLocal()
    try:
        return db.query(User).filter(User.id == user_id).first()
    finally:
        db.close()

def update_badge(user: User):
    pts = user.reputation_points
    if pts >= 500:
        user.badge = "🏆 Legend"
    elif pts >= 200:
        user.badge = "⭐ Trusted Reviewer"
    elif pts >= 100:
        user.badge = "🔍 Fact Checker"
    elif pts >= 50:
        user.badge = "📰 Contributor"
    else:
        user.badge = "🆕 Newcomer"

# -------------------------
# SOURCES
# -------------------------

def fetch_recent_news(claim: str):
    try:
        newsapi = NewsApiClient(api_key=NEWS_API_KEY)
        results = newsapi.get_everything(q=claim, language="en", sort_by="relevancy", page_size=3)
        articles = results.get("articles", [])
        if not articles:
            return "", []
        context = ""
        sources_list = []
        for a in articles:
            title = a.get("title") or "No title"
            description = a.get("description") or ""
            source_name = a.get("source", {}).get("name") or "Unknown"
            url = a.get("url") or "#"
            published_at = a.get("publishedAt") or ""
            cred = get_source_credibility(source_name)
            loc = get_source_location(source_name)
            context += f"- [{source_name}] {title}: {description}\n"
            src = {"title": title, "url": url, "source": source_name, "published_at": published_at,
                   "credibility_score": cred["score"], "credibility_tier": cred["tier"],
                   "credibility_badge": cred["badge"], "credibility_color": cred["color"],
                   "credibility_bg": cred["bg"]}
            if loc:
                src["location"] = loc
            sources_list.append(src)
        return context, sources_list
    except Exception:
        return "", []

def fetch_wikipedia_context(claim: str):
    try:
        keywords = " ".join(claim.split()[:5])
        r = requests.get("https://en.wikipedia.org/w/api.php",
            params={"action": "query", "list": "search", "srsearch": keywords,
                    "format": "json", "srlimit": 2}, timeout=10)
        results = r.json().get("query", {}).get("search", [])
        if not results:
            return "", []
        context = ""
        sources_list = []
        cred = get_source_credibility("wikipedia")
        for result in results[:2]:
            page_title = result.get("title", "")
            snippet = result.get("snippet", "").replace('<span class="searchmatch">', "").replace("</span>", "")
            url = f"https://en.wikipedia.org/wiki/{page_title.replace(' ', '_')}"
            context += f"- [Wikipedia] {page_title}: {snippet}\n"
            sources_list.append({"title": page_title, "url": url, "source": "Wikipedia",
                "published_at": "", "credibility_score": cred["score"],
                "credibility_tier": cred["tier"], "credibility_badge": cred["badge"],
                "credibility_color": cred["color"], "credibility_bg": cred["bg"]})
        return context, sources_list
    except Exception:
        return "", []

def fetch_google_results(claim: str):
    try:
        if GOOGLE_API_KEY == "YOUR_GOOGLE_API_KEY":
            return "", []
        r = requests.get("https://www.googleapis.com/customsearch/v1",
            params={"key": GOOGLE_API_KEY, "cx": GOOGLE_CSE_ID, "q": claim, "num": 3}, timeout=10)
        r.raise_for_status()
        items = r.json().get("items", [])
        if not items:
            return "", []
        context = ""
        sources_list = []
        for item in items:
            title = item.get("title", "No title")
            snippet = item.get("snippet", "")
            url = item.get("link", "#")
            source_name = item.get("displayLink", "Web")
            cred = get_source_credibility(source_name)
            loc = get_source_location(source_name)
            context += f"- [{source_name}] {title}: {snippet}\n"
            src = {"title": title, "url": url, "source": source_name, "published_at": "",
                   "credibility_score": cred["score"], "credibility_tier": cred["tier"],
                   "credibility_badge": cred["badge"], "credibility_color": cred["color"],
                   "credibility_bg": cred["bg"]}
            if loc:
                src["location"] = loc
            sources_list.append(src)
        return context, sources_list
    except Exception:
        return "", []

def fetch_duckduckgo_results(claim: str):
    try:
        r = requests.get("https://api.duckduckgo.com/",
            params={"q": claim, "format": "json", "no_html": 1, "skip_disambig": 1},
            timeout=10, headers={"User-Agent": "SRVerityAI/1.0"})
        data = r.json()
        context = ""
        sources_list = []
        abstract = data.get("Abstract", "")
        abstract_url = data.get("AbstractURL", "")
        abstract_source = data.get("AbstractSource", "")
        if abstract and abstract_url:
            cred = get_source_credibility(abstract_source)
            context += f"- [{abstract_source}] {abstract}\n"
            sources_list.append({"title": abstract[:150], "url": abstract_url,
                "source": abstract_source, "published_at": "",
                "credibility_score": cred["score"], "credibility_tier": cred["tier"],
                "credibility_badge": cred["badge"], "credibility_color": cred["color"],
                "credibility_bg": cred["bg"]})
        for topic in data.get("RelatedTopics", [])[:2]:
            if isinstance(topic, dict):
                text = topic.get("Text", "")
                url = topic.get("FirstURL", "")
                if text and url:
                    cred = get_source_credibility("duckduckgo")
                    context += f"- [DuckDuckGo] {text}\n"
                    sources_list.append({"title": text[:100], "url": url,
                        "source": "DuckDuckGo", "published_at": "",
                        "credibility_score": cred["score"], "credibility_tier": cred["tier"],
                        "credibility_badge": cred["badge"], "credibility_color": cred["color"],
                        "credibility_bg": cred["bg"]})
        return context, sources_list
    except Exception:
        return "", []

def fetch_google_news_rss(claim: str):
    try:
        context = ""
        sources_list = []
        seen_titles = set()
        queries = [claim, " ".join(claim.split()[:5])]
        for query in queries:
            encoded = urllib.parse.quote(query)
            for feed_url in [
                f"https://news.google.com/rss/search?q={encoded}&hl=en-IN&gl=IN&ceid=IN:en",
                f"https://news.google.com/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en"
            ]:
                try:
                    r = requests.get(feed_url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
                    root = ET.fromstring(r.content)
                    for item in root.findall(".//item")[:4]:
                        title = item.findtext("title") or "No title"
                        link = item.findtext("link") or "#"
                        description = item.findtext("description") or ""
                        pub_date = item.findtext("pubDate") or ""
                        source_name = "Google News"
                        if " - " in title:
                            parts = title.rsplit(" - ", 1)
                            title = parts[0]
                            source_name = parts[1]
                        if title in seen_titles:
                            continue
                        seen_titles.add(title)
                        cred = get_source_credibility(source_name)
                        loc = get_source_location(source_name)
                        context += f"- [{source_name}] {title}: {description}\n"
                        src = {"title": title, "url": link, "source": source_name,
                               "published_at": pub_date[:10] if pub_date else "",
                               "credibility_score": cred["score"], "credibility_tier": cred["tier"],
                               "credibility_badge": cred["badge"], "credibility_color": cred["color"],
                               "credibility_bg": cred["bg"]}
                        if loc:
                            src["location"] = loc
                        sources_list.append(src)
                except Exception:
                    continue
        return context, sources_list
    except Exception:
        return "", []

def extract_key_terms(claim: str) -> str:
    """Extract the most important search terms from a claim"""
    # Remove common filler words
    stop_words = {
        "is", "are", "was", "were", "the", "a", "an", "and", "or", "but",
        "in", "on", "at", "to", "for", "of", "with", "by", "from", "that",
        "this", "it", "he", "she", "they", "we", "you", "i", "has", "have",
        "had", "will", "would", "could", "should", "may", "might", "can",
        "does", "do", "did", "not", "no", "yes", "about", "been", "being"
    }
    words = claim.lower().split()
    key_words = [w for w in words if w not in stop_words and len(w) > 2]

    # Use first 6 key words for search
    search_query = " ".join(key_words[:6])
    return search_query if search_query else claim[:50]


def fetch_all_context(claim: str):
    """Fetch context from all sources using improved search query"""

    # Build a focused search query from claim
    search_query = extract_key_terms(claim)

    # Also try the full claim if it's short enough
    full_query = claim[:100] if len(claim) <= 100 else search_query

    news_context, news_sources = fetch_recent_news(full_query)
    wiki_context, wiki_sources = fetch_wikipedia_context(search_query)
    google_context, google_sources = fetch_google_results(full_query)
    ddg_context, ddg_sources = fetch_duckduckgo_results(search_query)
    gnews_context, gnews_sources = fetch_google_news_rss(full_query)

    # If first search returns nothing useful, try shorter query
    if not gnews_context and not news_context:
        short_query = " ".join(claim.split()[:4])
        gnews_context, gnews_sources = fetch_google_news_rss(short_query)
        news_context, news_sources = fetch_recent_news(short_query)

    combined_context = ""
    if gnews_context:
        combined_context += f"=== Google News ===\n{gnews_context}\n"
    if news_context:
        combined_context += f"=== NewsAPI ===\n{news_context}\n"
    if wiki_context:
        combined_context += f"=== Wikipedia ===\n{wiki_context}\n"
    if google_context:
        combined_context += f"=== Web Search ===\n{google_context}\n"
    if ddg_context:
        combined_context += f"=== DuckDuckGo ===\n{ddg_context}\n"

    all_sources = gnews_sources + news_sources + wiki_sources + google_sources + ddg_sources

    # Remove duplicate URLs
    seen_urls = set()
    unique_sources = []
    for s in all_sources:
        if s["url"] not in seen_urls and s["url"] != "#":
            seen_urls.add(s["url"])
            unique_sources.append(s)

    if not combined_context:
        combined_context = "No context found. Use your own knowledge to analyze this claim."

    return combined_context, unique_sources

# -------------------------
# STOCK
# -------------------------

def extract_stock_keywords(claim: str) -> list:
    keyword_map = {
        "tcs": "TCS.NS", "infosys": "INFY.NS", "wipro": "WIPRO.NS",
        "hcl": "HCLTECH.NS", "nifty": "^NSEI", "sensex": "^BSESN",
        "hdfc": "HDFCBANK.NS", "icici": "ICICIBANK.NS", "sbi": "SBIN.NS",
        "reliance": "RELIANCE.NS", "adani": "ADANIENT.NS",
        "apple": "AAPL", "microsoft": "MSFT", "google": "GOOGL",
        "amazon": "AMZN", "meta": "META", "tesla": "TSLA", "nvidia": "NVDA",
        "nasdaq": "^IXIC", "s&p": "^GSPC", "stock market": "^NSEI",
    }
    claim_lower = claim.lower()
    found = []
    for kw, ticker in keyword_map.items():
        if kw in claim_lower and ticker not in found:
            found.append(ticker)
    return found[:5] if found else ["^NSEI"]

def fetch_realtime_stock_data(claim: str) -> str:
    try:
        import yfinance as yf
        tickers = extract_stock_keywords(claim)
        stock_context = "Real-Time Stock Data:\n"
        found_any = False
        for ticker in tickers:
            try:
                hist = yf.Ticker(ticker).history(period="2d")
                if hist.empty:
                    continue
                today = hist["Close"].iloc[-1]
                prev = hist["Close"].iloc[-2] if len(hist) > 1 else today
                pct = ((today - prev) / prev * 100) if prev else 0
                direction = "UP" if today >= prev else "DOWN"
                stock_context += f"- {ticker}: {today:.2f} ({pct:+.2f}% {direction})\n"
                found_any = True
            except Exception:
                continue
        return stock_context if found_any else ""
    except Exception:
        return ""

# -------------------------
# URL / IMAGE EXTRACTORS
# -------------------------

def extract_text_from_url(url: str) -> str:
    try:
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        if "twitter.com" in url or "x.com" in url:
            tweet_id = url.rstrip("/").split("/")[-1].split("?")[0]
            try:
                r = requests.get(f"https://nitter.net/i/status/{tweet_id}", headers=headers, timeout=10)
                if "tweet-content" in r.text:
                    start = r.text.find('tweet-content')
                    snippet = r.text[start:start+500]
                    return f"Tweet: {re.sub(r'<[^>]+>', ' ', snippet)[:300]}"
            except Exception:
                pass
        if "reddit.com" in url:
            r = requests.get(url.rstrip("/") + ".json", headers=headers, timeout=10)
            data = r.json()
            if isinstance(data, list) and len(data) > 0:
                post = data[0]["data"]["children"][0]["data"]
                return f"Reddit: {post.get('title', '')}. {post.get('selftext', '')[:500]}"
        if "instagram.com" in url:
            r = requests.get(url, headers=headers, timeout=10)
            desc = re.search(r'<meta property="og:description" content="([^"]+)"', r.text)
            title = re.search(r'<meta property="og:title" content="([^"]+)"', r.text)
            return f"Instagram: {title.group(1) if title else ''}. {desc.group(1) if desc else ''}"
        if "facebook.com" in url:
            r = requests.get(url, headers=headers, timeout=10)
            desc = re.search(r'<meta name="description" content="([^"]+)"', r.text)
            return f"Facebook: {desc.group(1)[:500] if desc else ''}"
        r = requests.get(url, headers=headers, timeout=15)
        text = re.sub(r'<script[^>]*>.*?</script>', '', r.text, flags=re.DOTALL)
        text = re.sub(r'<style[^>]*>.*?</style>', '', text, flags=re.DOTALL)
        text = re.sub(r'<[^>]+>', ' ', text)
        text = re.sub(r'\s+', ' ', text).strip()
        return text[:1000]
    except Exception:
        return ""

def extract_text_from_image(image_bytes: bytes) -> str:
    try:
        import pytesseract
        from PIL import Image
        import io
        pytesseract.pytesseract.tesseract_cmd = TESSERACT_PATH
        image = Image.open(io.BytesIO(image_bytes))
        return pytesseract.image_to_string(image).strip()
    except Exception:
        return ""

def detect_deepfake(image_bytes: bytes) -> dict:
    try:
        from PIL import Image
        import io
        image = Image.open(io.BytesIO(image_bytes))
        width, height = image.size
        mode = image.mode
        # Basic metadata checks
        suspicious_signals = []
        if width == height and width in [512, 1024, 256]:
            suspicious_signals.append("Square dimensions common in AI-generated images")
        if mode == "RGB" and width >= 512:
            suspicious_signals.append("High resolution RGB image")
        # Check EXIF data
        exif_data = {}
        try:
            exif = image._getexif()
            if exif is None:
                suspicious_signals.append("No EXIF metadata found — possible AI generation")
        except Exception:
            suspicious_signals.append("Could not read image metadata")

        risk_score = len(suspicious_signals) * 25
        risk_score = min(risk_score, 90)

        return {
            "risk_score": risk_score,
            "signals": suspicious_signals,
            "verdict": "Possibly AI-generated" if risk_score >= 50 else "Likely authentic",
            "dimensions": f"{width}x{height}",
            "mode": mode
        }
    except Exception:
        return {"risk_score": 0, "signals": [], "verdict": "Could not analyze", "dimensions": "Unknown", "mode": "Unknown"}

# -------------------------
# AI FUNCTIONS
# -------------------------

def ai_detect_category(claim: str) -> str:
    prompt = f"""Classify this claim into ONE category. Reply with only the category name.
Categories: Politics, Health, Science, Technology, Sports, Business, Entertainment, Environment, Social Media Rumor, Other
Claim: {claim}
Category:"""
    try:
        r = requests.post(OLLAMA_URL, json={"model": OLLAMA_MODEL, "prompt": prompt, "stream": False,
            "options": {"temperature": 0.1, "num_predict": 10}}, timeout=30)
        result = r.json().get("response", "").strip()
        for cat in CATEGORIES:
            if cat.lower() in result.lower():
                return cat
        return "Other"
    except Exception:
        return "Other"

def calculate_risk(category: str, verdict: str) -> tuple:
    base = CATEGORY_RISK_BASE.get(category, 5)
    if verdict == "False":
        score = min(base + 1, 10)
    elif verdict == "Misleading":
        score = min(base, 10)
    elif verdict == "Unverified":
        score = max(base - 2, 1)
    else:
        score = max(base - 4, 1)
    level = "High" if score >= 7 else "Medium" if score >= 4 else "Low"
    return score, level

def ai_fact_check(claim: str, extra_context: str = ""):
    category = ai_detect_category(claim)
    combined_context, all_sources = fetch_all_context(claim)

    stock_context = ""
    if category in ["Business", "Finance"]:
        stock_context = fetch_realtime_stock_data(claim)

    full_context = combined_context
    if extra_context:
        full_context = f"=== Source Content ===\n{extra_context}\n\n" + combined_context
    if stock_context:
        full_context += f"\n=== Stock Data ===\n{stock_context}"

    prompt = f"""You are a fact-checker. Analyze the claim using the news context below.

CLAIM: {claim}

NEWS CONTEXT:
{full_context[:3000]}

VERDICT RULES:
- True = confirmed by sources
- False = clearly contradicted by sources
- Misleading = partially true, needs context, or exaggerated
- Unverified = no relevant information found at all

IMPORTANT: If sources mention the claim topic even partially, use Misleading NOT Unverified.

Reply in EXACTLY this format:
Verdict: [True/False/Misleading/Unverified]
Explanation: [2-3 sentences explaining why]"""

    try:
        r = requests.post(OLLAMA_URL, json={"model": OLLAMA_MODEL, "prompt": prompt, "stream": False,
            "options": {"temperature": 0.1, "num_predict": 200}}, timeout=120)
        result = r.json().get("response", "").strip()
    except requests.exceptions.ConnectionError:
        return "Could not connect to Ollama.", 0, "Unverified", all_sources, category, 5, "Medium"
    except Exception as e:
        return f"Error: {str(e)}", 0, "Unverified", all_sources, category, 5, "Medium"

    verdict = "Unverified"
    for line in result.splitlines():
        if "verdict:" in line.lower():
            if "true" in line.lower(): verdict = "True"
            elif "false" in line.lower(): verdict = "False"
            elif "misleading" in line.lower(): verdict = "Misleading"
            elif "unverified" in line.lower(): verdict = "Unverified"
            break

    if verdict == "Unverified":
        result_lower = result.lower()
        if "misleading" in result_lower: verdict = "Misleading"
        elif result_lower.startswith("true"): verdict = "True"
        elif result_lower.startswith("false"): verdict = "False"

    confidence = 90 if verdict in ["True", "False"] else 70 if verdict == "Misleading" else 50
    risk_score, risk_level = calculate_risk(category, verdict)
    confidence_explanation = generate_confidence_explanation(all_sources, verdict)

    # Build source locations for map
    source_locations = []
    for s in all_sources:
        if "location" in s:
            source_locations.append({
                "lat": s["location"]["lat"],
                "lng": s["location"]["lng"],
                "city": s["location"]["city"],
                "source": s["source"],
                "title": s["title"][:60]
            })

    return result, confidence, verdict, all_sources, category, risk_score, risk_level, confidence_explanation, source_locations

def ai_community_reanalyze(claim: str, original_verdict: str, vote: str, reasoning: str):
    prompt = f"""You are a fact-checker. You gave verdict: {original_verdict}
User {vote}s and says: {reasoning}

Reply in EXACTLY this format:
Verdict: [True/False/Misleading/Unverified]
Response: [1-2 sentences responding to the feedback]

Claim: {claim}"""
    try:
        r = requests.post(OLLAMA_URL, json={"model": OLLAMA_MODEL, "prompt": prompt, "stream": False,
            "options": {"temperature": 0.1, "num_predict": 150}}, timeout=60)
        result = r.json().get("response", "").strip()
        community_verdict = original_verdict
        community_ai_response = ""
        for line in result.splitlines():
            if "verdict:" in line.lower():
                for word in ["true", "false", "misleading", "unverified"]:
                    if word in line.lower():
                        community_verdict = word.capitalize()
                        break
            elif line.lower().startswith("response:"):
                community_ai_response = line.split(":", 1)[1].strip()
        return community_verdict, community_ai_response
    except Exception:
        return original_verdict, "Could not generate AI response."

def generate_daily_digest():
    db = SessionLocal()
    try:
        today = datetime.utcnow().strftime("%Y-%m-%d")
        existing = db.query(DigestEntry).filter(DigestEntry.date == today).first()
        if existing:
            return existing.content

        today_start = datetime.utcnow().replace(hour=0, minute=0, second=0)
        submissions = db.query(Submission).filter(Submission.created_at >= today_start).all()

        if not submissions:
            return "No claims checked today yet."

        false_claims = [s for s in submissions if s.verdict == "False"]
        misleading_claims = [s for s in submissions if s.verdict == "Misleading"]
        true_claims = [s for s in submissions if s.verdict == "True"]

        digest = f"📰 Daily Fact Check Digest — {today}\n\n"
        digest += f"Total claims checked: {len(submissions)}\n"
        digest += f"✅ True: {len(true_claims)} | ❌ False: {len(false_claims)} | ⚠️ Misleading: {len(misleading_claims)}\n\n"

        if false_claims:
            digest += "❌ Top False Claims Today:\n"
            for s in false_claims[:3]:
                digest += f"• {s.claim[:100]}\n"
            digest += "\n"

        if misleading_claims:
            digest += "⚠️ Misleading Claims Today:\n"
            for s in misleading_claims[:3]:
                digest += f"• {s.claim[:100]}\n"

        entry = DigestEntry(date=today, content=digest)
        db.add(entry)
        db.commit()
        return digest
    finally:
        db.close()

def check_viral_alerts(db, claim: str, verdict: str):
    if verdict not in ["False", "Misleading"]:
        return
    claim_lower = claim.lower()[:50]
    recent_time = datetime.utcnow() - timedelta(hours=24)
    similar = db.query(Submission).filter(
        Submission.created_at >= recent_time,
        Submission.verdict.in_(["False", "Misleading"])
    ).all()
    similar_count = sum(1 for s in similar if claim_lower[:20] in s.claim.lower())
    if similar_count >= 3:
        for s in similar:
            if claim_lower[:20] in s.claim.lower():
                s.is_viral_alert = True
                s.viral_count = similar_count

def monitor_breaking_news():
    try:
        suspicious_keywords = [
            "breaking", "exclusive", "shocking", "viral", "leaked",
            "confirmed", "arrested", "dead", "dies", "exposed"
        ]
        r = requests.get(
            "https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRFZxYUdjU0FtVm5HZ0pWVXlnQVAB",
            timeout=10, headers={"User-Agent": "Mozilla/5.0"}
        )
        root = ET.fromstring(r.content)
        db = SessionLocal()
        try:
            for item in root.findall(".//item")[:10]:
                title = item.findtext("title") or ""
                link = item.findtext("link") or ""
                source = "Google News"
                if " - " in title:
                    parts = title.rsplit(" - ", 1)
                    title = parts[0]
                    source = parts[1]

                title_lower = title.lower()
                is_suspicious = any(kw in title_lower for kw in suspicious_keywords)

                if is_suspicious:
                    existing = db.query(BreakingNewsClaim).filter(
                        BreakingNewsClaim.headline == title
                    ).first()
                    if not existing:
                        entry = BreakingNewsClaim(headline=title, source=source, url=link)
                        db.add(entry)
            db.commit()
        finally:
            db.close()
    except Exception:
        pass

# -------------------------
# TRENDING
# -------------------------

def get_trending(db):
    submissions = db.query(Submission).all()
    category_counts = defaultdict(int)
    for s in submissions:
        category_counts[s.category or "Other"] += 1
    top_categories = sorted(category_counts.items(), key=lambda x: x[1], reverse=True)[:5]
    recent = db.query(Submission).order_by(Submission.created_at.desc()).limit(5).all()
    trending_claims = [{
        "claim": s.claim[:60] + "..." if len(s.claim) > 60 else s.claim,
        "verdict": s.verdict or "Unverified",
        "category": s.category or "Other",
        "risk_level": s.risk_level or "Medium",
        "id": s.id
    } for s in recent]
    return top_categories, trending_claims

def get_trending_misinfo(db):
    return db.query(Submission).filter(
        Submission.verdict.in_(["False", "Misleading"])
    ).order_by(Submission.risk_score.desc()).limit(10).all()

# -------------------------
# ROUTES — AUTH
# -------------------------

@app.get("/register", response_class=HTMLResponse)
def register_form(request: Request):
    return templates.TemplateResponse("register.html", {"request": request, "error": None})

@app.post("/register")
def register(request: Request, username: str = Form(...), email: str = Form(...), password: str = Form(...)):
    db = SessionLocal()
    try:
        if db.query(User).filter(User.username == username).first():
            return templates.TemplateResponse("register.html", {"request": request, "error": "Username already taken"})
        if db.query(User).filter(User.email == email).first():
            return templates.TemplateResponse("register.html", {"request": request, "error": "Email already registered"})
        user = User(username=username, email=email, password_hash=hash_password(password))
        db.add(user)
        db.commit()
        db.refresh(user)
        response = RedirectResponse("/", status_code=303)
        response.set_cookie("user_id", user.id, max_age=86400 * 30)
        return response
    finally:
        db.close()

@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request):
    return templates.TemplateResponse("login.html", {"request": request, "error": None})

@app.post("/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user or user.password_hash != hash_password(password):
            return templates.TemplateResponse("login.html", {"request": request, "error": "Invalid username or password"})
        response = RedirectResponse("/", status_code=303)
        response.set_cookie("user_id", user.id, max_age=86400 * 30)
        return response
    finally:
        db.close()

@app.get("/logout")
def logout():
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie("user_id")
    return response

# -------------------------
# ROUTES — MAIN
# -------------------------

@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    db = SessionLocal()
    try:
        current_user = get_current_user(request)
        submissions = db.query(Submission).order_by(Submission.created_at.desc()).all()
        top_categories, trending_claims = get_trending(db)
        viral_alerts = [s for s in submissions if s.is_viral_alert]
        breaking_news = db.query(BreakingNewsClaim).order_by(BreakingNewsClaim.checked_at.desc()).limit(5).all()
        return templates.TemplateResponse("home.html", {
            "request": request,
            "submissions": submissions,
            "top_categories": top_categories,
            "trending_claims": trending_claims,
            "categories": CATEGORIES,
            "current_user": current_user,
            "viral_alerts": viral_alerts,
            "breaking_news": breaking_news
        })
    finally:
        db.close()

@app.get("/submit", response_class=HTMLResponse)
def submit_form(request: Request):
    current_user = get_current_user(request)
    return templates.TemplateResponse("submit.html", {"request": request, "current_user": current_user})

@app.post("/submit")
async def submit_claim(
    request: Request,
    claim: str = Form(default=None),
    source_url: str = Form(default=None),
    image: UploadFile = File(default=None)
):
    current_user = get_current_user(request)
    extracted_text = ""
    final_claim = claim or ""
    deepfake_result = None
    image_bytes = None

    if source_url and source_url.strip():
        url_text = extract_text_from_url(source_url.strip())
        if url_text:
            extracted_text = url_text
            if not final_claim:
                final_claim = f"Fact check this URL: {source_url}"

    if image and image.filename:
        try:
            image_bytes = await image.read()
            image_text = extract_text_from_image(image_bytes)
            deepfake_result = detect_deepfake(image_bytes)
            if image_text:
                extracted_text = image_text
                if not final_claim or final_claim == "Fact check the content in this image":
                    final_claim = image_text[:200]
        except Exception:
            pass

    if not final_claim:
        final_claim = "Unknown claim"

    result = ai_fact_check(final_claim, extracted_text)
    ai_result, confidence, verdict, sources_list, category, risk_score, risk_level, confidence_explanation, source_locations = result

    db = SessionLocal()
    try:
        existing = db.query(Submission).filter(
            Submission.claim.ilike(f"%{final_claim[:30]}%")
        ).first()

        if existing:
            existing.viral_count = (existing.viral_count or 0) + 1
            history = existing.verdict_history or []
            history.append({
                "version": existing.version,
                "verdict": existing.verdict,
                "date": existing.created_at.isoformat() if existing.created_at else "",
                "confidence": existing.confidence
            })
            existing.verdict_history = history
            existing.version = (existing.version or 1) + 1
            existing.verdict = verdict
            existing.ai_result = ai_result
            existing.confidence = confidence
            existing.confidence_explanation = confidence_explanation
            existing.sources = sources_list
            existing.source_locations = source_locations
            db.commit()
            submission_id = existing.id
        else:
            submission = Submission(
                user_id=current_user.id if current_user else None,
                username=current_user.username if current_user else "Anonymous",
                claim=final_claim,
                ai_result=ai_result,
                verdict=verdict,
                confidence=confidence,
                confidence_explanation=confidence_explanation,
                sources=sources_list,
                source_locations=source_locations,
                category=category,
                risk_score=risk_score,
                risk_level=risk_level,
                source_url=source_url if source_url and source_url.strip() else None,
                image_text=extracted_text[:500] if extracted_text else None,
                verdict_history=[],
                version=1
            )
            db.add(submission)
            db.commit()
            db.refresh(submission)
            submission_id = submission.id

        if current_user:
            user = db.query(User).filter(User.id == current_user.id).first()
            if user:
                user.total_submissions = (user.total_submissions or 0) + 1
                user.reputation_points = (user.reputation_points or 0) + 10
                update_badge(user)
                db.commit()

        check_viral_alerts(db, final_claim, verdict)
        db.commit()

    finally:
        db.close()

    return RedirectResponse("/", status_code=303)

@app.post("/feedback/{submission_id}")
def submit_feedback(
    submission_id: str,
    request: Request,
    vote: str = Form(...),
    reasoning: str = Form("")
):
    current_user = get_current_user(request)
    db = SessionLocal()
    try:
        submission = db.query(Submission).filter(Submission.id == submission_id).first()
        if not submission:
            return JSONResponse({"error": "Not found"}, status_code=404)

        if vote == "agree":
            submission.agree_count = (submission.agree_count or 0) + 1
        else:
            submission.disagree_count = (submission.disagree_count or 0) + 1

        community_verdict, community_ai_response = ai_community_reanalyze(
            submission.claim, submission.verdict, vote, reasoning
        )
        submission.community_verdict = community_verdict
        submission.community_reasoning = reasoning
        submission.community_ai_response = community_ai_response

        db.add(Feedback(
            submission_id=submission_id,
            user_id=current_user.id if current_user else None,
            username=current_user.username if current_user else "Anonymous",
            vote=vote, reasoning=reasoning, community_verdict=community_verdict
        ))

        if current_user:
            user = db.query(User).filter(User.id == current_user.id).first()
            if user:
                user.total_feedback = (user.total_feedback or 0) + 1
                user.reputation_points = (user.reputation_points or 0) + 5
                update_badge(user)

        db.commit()
        return RedirectResponse("/", status_code=303)
    finally:
        db.close()

@app.get("/claim/{submission_id}", response_class=HTMLResponse)
def claim_detail(submission_id: str, request: Request):
    db = SessionLocal()
    try:
        s = db.query(Submission).filter(Submission.id == submission_id).first()
        if not s:
            return HTMLResponse("<h2>Claim not found.</h2>", status_code=404)
        current_user = get_current_user(request)
        return templates.TemplateResponse("detail.html", {"request": request, "s": s, "current_user": current_user})
    finally:
        db.close()

@app.get("/leaderboard", response_class=HTMLResponse)
def leaderboard(request: Request):
    db = SessionLocal()
    try:
        users = db.query(User).order_by(User.reputation_points.desc()).limit(20).all()
        current_user = get_current_user(request)
        return templates.TemplateResponse("leaderboard.html", {
            "request": request, "users": users, "current_user": current_user
        })
    finally:
        db.close()

@app.get("/profile/{username}", response_class=HTMLResponse)
def profile(username: str, request: Request):
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == username).first()
        if not user:
            return HTMLResponse("<h2>User not found.</h2>", status_code=404)
        submissions = db.query(Submission).filter(Submission.user_id == user.id).order_by(Submission.created_at.desc()).all()
        current_user = get_current_user(request)
        verdict_counts = defaultdict(int)
        for s in submissions:
            verdict_counts[s.verdict or "Unverified"] += 1
        return templates.TemplateResponse("profile.html", {
            "request": request, "profile_user": user,
            "submissions": submissions, "verdict_counts": dict(verdict_counts),
            "current_user": current_user
        })
    finally:
        db.close()

@app.get("/digest", response_class=HTMLResponse)
def daily_digest(request: Request):
    content = generate_daily_digest()
    current_user = get_current_user(request)
    return templates.TemplateResponse("digest.html", {
        "request": request, "digest": content,
        "date": datetime.utcnow().strftime("%B %d, %Y"),
        "current_user": current_user
    })

@app.get("/misinformation", response_class=HTMLResponse)
def misinformation_page(request: Request):
    db = SessionLocal()
    try:
        current_user = get_current_user(request)
        submissions = db.query(Submission).order_by(Submission.risk_score.desc()).all()
        high_risk = [s for s in submissions if s.risk_level == "High"]
        medium_risk = [s for s in submissions if s.risk_level == "Medium"]
        low_risk = [s for s in submissions if s.risk_level == "Low"]
        category_risk = defaultdict(list)
        for s in submissions:
            category_risk[s.category or "Other"].append(s.risk_score or 5)
        avg_risk_by_category = dict(sorted({
            cat: round(sum(scores) / len(scores), 1)
            for cat, scores in category_risk.items()
        }.items(), key=lambda x: x[1], reverse=True))
        return templates.TemplateResponse("misinformation.html", {
            "request": request, "submissions": submissions,
            "high_risk": high_risk, "medium_risk": medium_risk, "low_risk": low_risk,
            "avg_risk_by_category": avg_risk_by_category,
            "total": len(submissions), "current_user": current_user
        })
    finally:
        db.close()

@app.get("/trending", response_class=HTMLResponse)
def trending_page(request: Request):
    db = SessionLocal()
    try:
        current_user = get_current_user(request)
        trending_misinfo = get_trending_misinfo(db)
        all_submissions = db.query(Submission).all()
        verdict_counts = defaultdict(int)
        category_counts = defaultdict(int)
        for s in all_submissions:
            verdict_counts[s.verdict or "Unverified"] += 1
            category_counts[s.category or "Other"] += 1
        top_false = db.query(Submission).filter(Submission.verdict == "False").order_by(Submission.risk_score.desc()).limit(5).all()
        top_misleading = db.query(Submission).filter(Submission.verdict == "Misleading").order_by(Submission.risk_score.desc()).limit(5).all()
        return templates.TemplateResponse("trending.html", {
            "request": request, "trending_misinfo": trending_misinfo,
            "verdict_counts": dict(verdict_counts), "category_counts": dict(category_counts),
            "top_false": top_false, "top_misleading": top_misleading,
            "total": len(all_submissions), "current_user": current_user
        })
    finally:
        db.close()

@app.get("/stats", response_class=HTMLResponse)
def stats_page(request: Request):
    db = SessionLocal()
    try:
        current_user = get_current_user(request)
        submissions = db.query(Submission).order_by(Submission.created_at.asc()).all()
        verdict_counts = {"True": 0, "False": 0, "Misleading": 0, "Unverified": 0}
        for s in submissions:
            v = (s.verdict or "Unverified").capitalize()
            verdict_counts[v] = verdict_counts.get(v, 0) + 1
        submissions_by_date = defaultdict(int)
        for s in submissions:
            if s.created_at:
                submissions_by_date[s.created_at.strftime("%Y-%m-%d")] += 1
        confidence_totals = defaultdict(list)
        for s in submissions:
            if s.confidence:
                confidence_totals[(s.verdict or "Unverified").capitalize()].append(s.confidence)
        avg_confidence = {v: round(sum(vals) / len(vals), 1) for v, vals in confidence_totals.items()}
        total = len(submissions)
        return templates.TemplateResponse("stats.html", {
            "request": request, "total": total,
            "true_pct": round(verdict_counts["True"] / total * 100, 1) if total else 0,
            "false_pct": round(verdict_counts["False"] / total * 100, 1) if total else 0,
            "verdict_counts": verdict_counts,
            "submissions_by_date": dict(submissions_by_date),
            "avg_confidence": avg_confidence,
            "recent": submissions[-5:][::-1],
            "current_user": current_user
        })
    finally:
        db.close()

@app.get("/api/share-card/{submission_id}")
def share_card(submission_id: str):
    db = SessionLocal()
    try:
        s = db.query(Submission).filter(Submission.id == submission_id).first()
        if not s:
            return JSONResponse({"error": "Not found"}, status_code=404)
        try:
            from PIL import Image, ImageDraw, ImageFont
            import io

            img = Image.new('RGB', (800, 450), color='#1a1a2e')
            draw = ImageDraw.Draw(img)

            verdict_colors = {
                "True": "#27ae60", "False": "#c0392b",
                "Misleading": "#f39c12", "Unverified": "#7f8c8d"
            }
            verdict_color = verdict_colors.get(s.verdict, "#7f8c8d")

            # Background accent
            draw.rectangle([0, 0, 800, 8], fill=verdict_color)

            # Title
            draw.text((40, 30), "SR Verity AI — Fact Check", fill="#ffffff")

            # Claim text (wrap)
            claim_text = s.claim[:100] + "..." if len(s.claim) > 100 else s.claim
            draw.text((40, 80), claim_text, fill="#ecf0f1")

            # Verdict box
            draw.rectangle([40, 160, 200, 210], fill=verdict_color)
            draw.text((60, 175), s.verdict or "Unknown", fill="#ffffff")

            # Confidence
            draw.text((40, 230), f"Confidence: {s.confidence or 0}%", fill="#bdc3c7")

            # Category
            draw.text((40, 260), f"Category: {s.category or 'Other'}", fill="#bdc3c7")

            # Risk
            draw.text((40, 290), f"Risk Level: {s.risk_level or 'Medium'}", fill="#bdc3c7")

            # Footer
            draw.rectangle([0, 420, 800, 450], fill=verdict_color)
            draw.text((40, 428), "Verify claims at SR Verity AI", fill="#ffffff")

            # Convert to bytes
            img_bytes = io.BytesIO()
            img.save(img_bytes, format='PNG')
            img_bytes.seek(0)

            return Response(content=img_bytes.read(), media_type="image/png",
                headers={"Content-Disposition": f"attachment; filename=factcheck_{submission_id[:8]}.png"})

        except ImportError:
            return JSONResponse({"error": "Pillow not installed. Run: pip install pillow"})
    finally:
        db.close()

@app.get("/breaking-news", response_class=HTMLResponse)
def breaking_news_page(request: Request):
    db = SessionLocal()
    try:
        current_user = get_current_user(request)
        news_items = db.query(BreakingNewsClaim).order_by(
            BreakingNewsClaim.checked_at.desc()
        ).limit(50).all()
        return templates.TemplateResponse("breaking_news.html", {
            "request": request,
            "news_items": news_items,
            "current_user": current_user
        })
    finally:
        db.close()


@app.get("/breaking-news/refresh")
def refresh_breaking_news():
    monitor_breaking_news()
    return RedirectResponse("/breaking-news", status_code=303)


@app.get("/heatmap", response_class=HTMLResponse)
def heatmap_page(request: Request):
    db = SessionLocal()
    try:
        current_user = get_current_user(request)

        # Indian city coordinates
        INDIA_CITIES = {
            "New Delhi": {"lat": 28.6139, "lng": 77.2090},
            "Mumbai": {"lat": 19.0760, "lng": 72.8777},
            "Chennai": {"lat": 13.0827, "lng": 80.2707},
            "Kolkata": {"lat": 22.5726, "lng": 88.3639},
            "Bangalore": {"lat": 12.9716, "lng": 77.5946},
            "Hyderabad": {"lat": 17.3850, "lng": 78.4867},
            "Ahmedabad": {"lat": 23.0225, "lng": 72.5714},
            "Pune": {"lat": 18.5204, "lng": 73.8567},
        }

        # Indian sources mapped to cities
        INDIAN_SOURCE_CITIES = {
            "times of india": "Mumbai",
            "hindustan times": "New Delhi",
            "ndtv": "New Delhi",
            "the hindu": "Chennai",
            "india today": "New Delhi",
            "the print": "New Delhi",
            "the wire": "New Delhi",
            "business standard": "Mumbai",
            "scroll": "Mumbai",
            "the quint": "New Delhi",
        }

        # Get all false/misleading submissions with sources
        bad_submissions = db.query(Submission).filter(
            Submission.verdict.in_(["False", "Misleading"])
        ).all()

        # Build India claims data
        city_verdict_counts = defaultdict(lambda: defaultdict(int))
        for s in bad_submissions:
            if s.sources:
                for src in s.sources:
                    src_lower = (src.get("source") or "").lower()
                    for key, city in INDIAN_SOURCE_CITIES.items():
                        if key in src_lower:
                            city_verdict_counts[city][s.verdict] += 1

        india_claims = []
        for city, verdict_data in city_verdict_counts.items():
            if city in INDIA_CITIES:
                dominant_verdict = max(verdict_data, key=verdict_data.get)
                total = sum(verdict_data.values())
                india_claims.append({
                    "city": city,
                    "lat": INDIA_CITIES[city]["lat"],
                    "lng": INDIA_CITIES[city]["lng"],
                    "verdict": dominant_verdict,
                    "count": total
                })

        # City counts for the breakdown cards
        city_counts = {item["city"]: item["count"] for item in sorted(india_claims, key=lambda x: x["count"], reverse=True)}

        # World sources for global map
        all_submissions = db.query(Submission).all()
        world_source_map = {}
        for s in all_submissions:
            if s.source_locations:
                for loc in s.source_locations:
                    key = loc.get("source", "")
                    if key not in world_source_map:
                        src_data = None
                        if s.sources:
                            for src in s.sources:
                                if src.get("source") == key:
                                    src_data = src
                                    break
                        world_source_map[key] = {
                            "source": key,
                            "lat": loc["lat"],
                            "lng": loc["lng"],
                            "city": loc.get("city", ""),
                            "credibility_score": src_data.get("credibility_score", 50) if src_data else 50,
                            "credibility_tier": src_data.get("credibility_tier", "Medium") if src_data else "Medium"
                        }

        world_sources = list(world_source_map.values())

        return templates.TemplateResponse("heatmap.html", {
            "request": request,
            "india_claims": india_claims,
            "city_counts": city_counts,
            "world_sources": world_sources,
            "current_user": current_user
        })
    finally:
        db.close()
def fetch_nitter_trending():
    """Fetch trending posts from Nitter (Twitter/X mirror)"""
    results = []
    nitter_searches = [
        "https://nitter.net/search/rss?q=india+viral&f=tweets",
        "https://nitter.net/search/rss?q=breaking+india&f=tweets",
        "https://nitter.net/search/rss?q=india+fake+news&f=tweets",
    ]
    for url in nitter_searches:
        try:
            import feedparser
            feed = feedparser.parse(url)
            for entry in feed.entries[:5]:
                title = entry.get("title", "")
                link = entry.get("link", "")
                published = entry.get("published", "")
                if title and len(title) > 20:
                    results.append({
                        "text": title[:200],
                        "url": link,
                        "source": "Twitter/X via Nitter",
                        "platform": "twitter",
                        "published": published[:10] if published else "",
                        "risk": "Medium"
                    })
        except Exception:
            continue
    return results[:10]


def fetch_reddit_viral():
    """Fetch hot posts from Indian subreddits"""
    results = []
    subreddits = ["india", "worldnews", "indianews", "AskIndia"]
    headers = {"User-Agent": "SRVerityAI/1.0 (Fact Checking App)"}
    for sub in subreddits:
        try:
            r = requests.get(
                f"https://www.reddit.com/r/{sub}/hot.json?limit=5",
                headers=headers, timeout=10
            )
            data = r.json()
            posts = data.get("data", {}).get("children", [])
            for post in posts:
                pd = post.get("data", {})
                title = pd.get("title", "")
                url = f"https://reddit.com{pd.get('permalink', '')}"
                score = pd.get("score", 0)
                num_comments = pd.get("num_comments", 0)
                flair = pd.get("link_flair_text", "")
                if title and score > 100:
                    risk = "High" if score > 5000 else "Medium" if score > 1000 else "Low"
                    results.append({
                        "text": title[:200],
                        "url": url,
                        "source": f"Reddit r/{sub}",
                        "platform": "reddit",
                        "published": "",
                        "score": score,
                        "comments": num_comments,
                        "flair": flair,
                        "risk": risk
                    })
        except Exception:
            continue
    results.sort(key=lambda x: x.get("score", 0), reverse=True)
    return results[:15]


def fetch_google_trends_india():
    """Fetch trending topics in India using Google News RSS (pytrends replacement)"""
    results = []
    seen = set()

    # Google News trending topics for India
    trending_feeds = [
        "https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRFZxYUdjU0FtVm5HZ0pWVXlnQVAB?hl=en-IN&gl=IN&ceid=IN:en",
        "https://news.google.com/rss/search?q=trending+india+today&hl=en-IN&gl=IN&ceid=IN:en",
        "https://news.google.com/rss/search?q=viral+india+2026&hl=en-IN&gl=IN&ceid=IN:en",
    ]

    rank = 1
    for feed_url in trending_feeds:
        try:
            r = requests.get(feed_url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
            root = ET.fromstring(r.content)
            for item in root.findall(".//item")[:10]:
                title = item.findtext("title") or ""
                link = item.findtext("link") or ""

                source_name = "Google News"
                if " - " in title:
                    parts = title.rsplit(" - ", 1)
                    title = parts[0]
                    source_name = parts[1]

                if not title or title in seen or len(title) < 10:
                    continue
                seen.add(title)

                results.append({
                    "text": title[:120],
                    "url": link,
                    "source": source_name,
                    "platform": "google",
                    "published": "",
                    "rank": rank,
                    "risk": "High" if rank <= 5 else "Medium" if rank <= 15 else "Low"
                })
                rank += 1
        except Exception:
            continue

    return results[:20]



def fetch_indian_factcheckers_rss():
    """Fetch what AltNews, BoomLive, AFP are already debunking"""
    results = []
    feeds = [
        ("https://www.altnews.in/feed/", "AltNews"),
        ("https://www.boomlive.in/feed", "BoomLive"),
        ("https://factcheck.afp.com/list/all-factchecks/rss", "AFP FactCheck"),
        ("https://www.vishvasnews.com/feed/", "Vishvas News"),
    ]
    try:
        import feedparser
        for feed_url, source_name in feeds:
            try:
                feed = feedparser.parse(feed_url)
                for entry in feed.entries[:5]:
                    title = entry.get("title", "")
                    link = entry.get("link", "")
                    summary = entry.get("summary", "")[:150]
                    published = entry.get("published", "")
                    if title:
                        results.append({
                            "text": title[:200],
                            "url": link,
                            "source": source_name,
                            "platform": "factchecker",
                            "published": published[:10] if published else "",
                            "summary": summary,
                            "risk": "High"
                        })
            except Exception:
                continue
    except ImportError:
        pass
    return results[:20]


def fetch_breaking_news_headlines():
    """Fetch suspicious breaking news from multiple RSS feeds"""
    suspicious_keywords = [
        "breaking", "exclusive", "shocking", "viral", "leaked",
        "confirmed", "arrested", "dead", "dies", "exposed",
        "urgent", "blast", "attack", "crisis", "scandal",
        "fake", "hoax", "debunked", "false claim"
    ]

    results = []
    seen_titles = set()

    # Multiple working RSS feeds
    rss_feeds = [
        ("https://feeds.feedburner.com/ndtvnews-top-stories", "NDTV"),
        ("https://timesofindia.indiatimes.com/rssfeedstopstories.cms", "Times of India"),
        ("https://www.thehindu.com/news/feeder/default.rss", "The Hindu"),
        ("https://indianexpress.com/section/india/feed/", "Indian Express"),
        ("https://news.google.com/rss/search?q=india+breaking+news&hl=en-IN&gl=IN&ceid=IN:en", "Google News India"),
        ("https://news.google.com/rss/search?q=india+viral+claim&hl=en-IN&gl=IN&ceid=IN:en", "Google News Viral"),
        ("https://news.google.com/rss/search?q=india+fake+news+fact+check&hl=en-IN&gl=IN&ceid=IN:en", "Google News FactCheck"),
        ("https://news.google.com/rss/topics/CAAqJggKIiBDQkFTRWdvSUwyMHZNRFZxYUdjU0FtVm5HZ0pWVXlnQVAB?hl=en-IN&gl=IN&ceid=IN:en", "Google News Top"),
    ]

    for feed_url, feed_name in rss_feeds:
        try:
            r = requests.get(feed_url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
            root = ET.fromstring(r.content)
            for item in root.findall(".//item")[:8]:
                title = item.findtext("title") or ""
                link = item.findtext("link") or ""
                pub_date = item.findtext("pubDate") or ""

                # Clean title - remove source suffix
                source_name = feed_name
                if " - " in title:
                    parts = title.rsplit(" - ", 1)
                    title = parts[0]
                    source_name = parts[1]

                if not title or title in seen_titles or len(title) < 15:
                    continue
                seen_titles.add(title)

                title_lower = title.lower()
                is_suspicious = any(kw in title_lower for kw in suspicious_keywords)

                # Add all headlines, mark suspicious ones
                results.append({
                    "text": title,
                    "url": link,
                    "source": source_name,
                    "platform": "breaking",
                    "risk": "High" if is_suspicious else "Medium",
                    "published": pub_date[:16] if pub_date else "",
                    "is_suspicious": is_suspicious
                })
        except Exception:
            continue

    # Sort — suspicious first, then by order
    results.sort(key=lambda x: (0 if x.get("is_suspicious") else 1))

    # Save suspicious ones to DB
    try:
        db = SessionLocal()
        try:
            for item in results:
                if item.get("is_suspicious"):
                    existing = db.query(BreakingNewsClaim).filter(
                        BreakingNewsClaim.headline == item["text"]
                    ).first()
                    if not existing:
                        entry = BreakingNewsClaim(
                            headline=item["text"],
                            source=item["source"],
                            url=item["url"]
                        )
                        db.add(entry)
            db.commit()
        finally:
            db.close()
    except Exception:
        pass

    return results[:30]


# =========================================================
# NEW ROUTES — paste at BOTTOM of main.py
# =========================================================

@app.get("/early-warning", response_class=HTMLResponse)
def early_warning_page(request: Request):
    current_user = get_current_user(request)

    twitter_data = fetch_nitter_trending()
    reddit_data = fetch_reddit_viral()
    trends_data = fetch_google_trends_india()
    factcheck_data = fetch_indian_factcheckers_rss()
    breaking_data = fetch_breaking_news_headlines()

    all_signals = twitter_data + reddit_data + factcheck_data + breaking_data
    high_risk = [i for i in all_signals if i.get("risk") == "High"]

    return templates.TemplateResponse("early_warning.html", {
        "request": request,
        "current_user": current_user,
        "twitter_data": twitter_data,
        "reddit_data": reddit_data,
        "trends_data": trends_data,
        "factcheck_data": factcheck_data,
        "breaking_data": breaking_data,
        "high_risk_count": len(high_risk),
        "total": len(all_signals) + len(trends_data)
    })


@app.get("/early-warning/refresh")
def refresh_early_warning():
    return RedirectResponse("/early-warning", status_code=303)


# Breaking news now redirects to early warning
@app.get("/breaking-news")
def breaking_news_redirect():
    return RedirectResponse("/early-warning", status_code=303)


@app.get("/breaking-news/refresh")
def breaking_news_refresh_redirect():
    return RedirectResponse("/early-warning", status_code=303)
















