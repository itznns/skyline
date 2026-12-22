# -*- coding: utf-8 -*-
# Research Engine - 37 sources
# Python 3.7 compatible

import requests
import yt_dlp
import xml.etree.ElementTree as ET
import json
import re
import html
import os
import urllib.request
import sqlite3
import secrets
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from urllib.parse import quote, urlencode
from flask import Flask, request, jsonify, render_template_string, session, redirect, url_for, abort, flash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE","0")=="1", PERMANENT_SESSION_LIFETIME=60*60*12)
DB_PATH = os.environ.get("ACCOUNT_DB", os.path.join(os.path.dirname(__file__), "accounts.db"))

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_accounts():
    conn = db()
    conn.execute("""CREATE TABLE IF NOT EXISTS accounts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'user',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS site_settings (
        key TEXT PRIMARY KEY, value TEXT NOT NULL
    )""")
    # Bootstrap the requested administrator only on the first run.
    admin_name = os.environ.get("ADMIN_USERNAME", "itz_nn_s").strip()
    admin_pass = os.environ.get("ADMIN_PASSWORD", "nnn123nnn")
    if admin_name and admin_pass and not conn.execute(
        "SELECT 1 FROM accounts WHERE username=?", (admin_name,)
    ).fetchone():
        conn.execute("INSERT INTO accounts(username,password_hash,role) VALUES(?,?,?)",
                     (admin_name, generate_password_hash(admin_pass), "admin"))
    defaults = {"site_title":"Research Engine", "site_subtitle":"Search across research, news, games and communities",
                "accent":"#695cff", "background":"#10131b"}
    for key, value in defaults.items():
        conn.execute("INSERT OR IGNORE INTO site_settings(key,value) VALUES(?,?)", (key,value))
    conn.commit()
    conn.close()

def site_settings():
    conn = db()
    values = {r["key"]: r["value"] for r in conn.execute("SELECT key,value FROM site_settings")}
    conn.close()
    return values

def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login", next=request.path))
        return fn(*args, **kwargs)
    return wrapped

def admin_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if session.get("role") != "admin":
            abort(403)
        return fn(*args, **kwargs)
    return wrapped

init_accounts()
PAGE_SIZE = 30
YOUTUBE_PROXY = os.environ.get("YOUTUBE_PROXY", "").strip()
OUTBOUND_PROXY = os.environ.get("OUTBOUND_PROXY", "").strip()
YOUTUBE_COOKIES_FILE = os.environ.get("YOUTUBE_COOKIES_FILE", "").strip()
YOUTUBE_PAGE_SIZE = 10
TIMEOUT = 28

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
}

def request_proxies():
    """
    Proxy priority:
    1) OUTBOUND_PROXY configured in this app
    2) standard proxy environment variables
    3) Windows/system proxy settings (urllib)
    Returns None when no proxy is configured; requests can then use its
    normal environment handling.
    """
    proxy = (OUTBOUND_PROXY or os.environ.get("HTTPS_PROXY") or
             os.environ.get("https_proxy") or os.environ.get("HTTP_PROXY") or
             os.environ.get("http_proxy") or os.environ.get("ALL_PROXY") or
             os.environ.get("all_proxy") or "").strip()
    if proxy:
        return {"http": proxy, "https": proxy}
    try:
        detected = urllib.request.getproxies()
        http_proxy = detected.get("http") or detected.get("https")
        https_proxy = detected.get("https") or detected.get("http")
        if http_proxy or https_proxy:
            result = {}
            if http_proxy:
                result["http"] = http_proxy
            if https_proxy:
                result["https"] = https_proxy
            return result
    except Exception:
        pass
    return None

def _http_session():
    session = requests.Session()
    try:
        from requests.adapters import HTTPAdapter
        from urllib3.util.retry import Retry
        retry = Retry(total=2, connect=2, read=1, status=2,
                      backoff_factor=0.6,
                      status_forcelist=(429, 500, 502, 503, 504),
                      allowed_methods=frozenset(["GET"]))
        session.mount("https://", HTTPAdapter(max_retries=retry))
        session.mount("http://", HTTPAdapter(max_retries=retry))
    except Exception:
        pass
    session.headers.update(HEADERS)
    return session

def get_json(url, params=None, timeout=TIMEOUT):
    r = _http_session().get(url, params=params, timeout=timeout, proxies=request_proxies())
    r.raise_for_status()
    return r.json()

def get_xml(url, params=None, timeout=TIMEOUT):
    r = _http_session().get(url, params=params, timeout=timeout, proxies=request_proxies())
    r.raise_for_status()
    return ET.fromstring(r.content)

def item(source, title, description="", url="", image="", extra=""):
    return {
        "source": source, "title": title or "Untitled",
        "description": description or "", "url": url or "",
        "image": image or "", "extra": extra or ""
    }

def favicon(domain):
    return "https://www.google.com/s2/favicons?domain=" + domain + "&sz=128"

# ---------- ORIGINAL 7 SOURCES ----------

def youtube(q, page):
    # YouTube search is network-sensitive. Keep each page small and fail fast.
    out = []
    count = (page + 1) * YOUTUBE_PAGE_SIZE
    opts = {
        "quiet": True, "no_warnings": True, "extract_flat": True,
        "skip_download": True, "ignoreerrors": True,
        "socket_timeout": 15, "retries": 2, "extractor_retries": 2,
        "fragment_retries": 2, "playlistend": count,
        "extractor_args": {"youtube": {"player_client": ["web", "android", "ios"]}},
        "cachedir": False
    }
    if YOUTUBE_PROXY or OUTBOUND_PROXY:
        opts["proxy"] = YOUTUBE_PROXY or OUTBOUND_PROXY
    if YOUTUBE_COOKIES_FILE and os.path.isfile(YOUTUBE_COOKIES_FILE):
        opts["cookiefile"] = YOUTUBE_COOKIES_FILE
    with yt_dlp.YoutubeDL(opts) as ydl:
        data = ydl.extract_info("ytsearch" + str(count) + ":" + q, download=False)
    entries = (data or {}).get("entries", [])
    for v in entries[page * YOUTUBE_PAGE_SIZE:count]:
        if not v or not v.get("id"):
            continue
        vid = v["id"]
        out.append(item("YouTube", v.get("title"), v.get("description", ""),
                        "https://www.youtube.com/watch?v=" + vid,
                        v.get("thumbnail") or "https://i.ytimg.com/vi/" + vid + "/hqdefault.jpg",
                        v.get("channel") or v.get("uploader", "Video")))
    return out

def github(q, page):
    d = get_json("https://api.github.com/search/repositories",
                 {"q": q, "per_page": PAGE_SIZE, "page": page + 1, "sort": "stars"})
    return [item("GitHub", x.get("full_name"), x.get("description"), x.get("html_url"),
                 (x.get("owner") or {}).get("avatar_url"),
                 "Stars: " + str(x.get("stargazers_count", 0))) for x in d.get("items", [])]

def books(q, page):
    d = get_json("https://www.googleapis.com/books/v1/volumes",
                 {"q": q, "maxResults": 40, "startIndex": page * 40})
    out = []
    for x in d.get("items", []):
        v = x.get("volumeInfo", {})
        imgs = v.get("imageLinks", {})
        img = (imgs.get("thumbnail") or imgs.get("smallThumbnail") or "").replace("http://", "https://")
        out.append(item("Google Books", v.get("title"), v.get("description"), v.get("infoLink"),
                        img, ", ".join(v.get("authors", []))))
    return out

def wikipedia(q, page):
    d = get_json("https://en.wikipedia.org/w/rest.php/v1/search/page",
                 {"q": q, "limit": PAGE_SIZE, "offset": page * PAGE_SIZE})
    out = []
    for x in d.get("pages", []):
        t = x.get("thumbnail") or {}
        img = t.get("url", "")
        if img.startswith("//"):
            img = "https:" + img
        out.append(item("Wikipedia", x.get("title"), x.get("description") or x.get("excerpt"),
                        "https://en.wikipedia.org/wiki/" + x.get("key", "").replace(" ", "_"),
                        img, "Wikipedia article"))
    return out

def hackernews(q, page):
    d = get_json("https://hn.algolia.com/api/v1/search",
                 {"query": q, "hitsPerPage": PAGE_SIZE, "page": page})
    out = []
    for x in d.get("hits", []):
        url = x.get("url") or "https://news.ycombinator.com/item?id=" + str(x.get("objectID", ""))
        out.append(item("Hacker News", x.get("title"), x.get("story_text"), url,
                        favicon("news.ycombinator.com"), "Points: " + str(x.get("points", 0))))
    return out

def stackexchange(q, page):
    d = get_json("https://api.stackexchange.com/2.3/search/advanced",
                 {"site": "stackoverflow", "q": q, "pagesize": PAGE_SIZE,
                  "page": page + 1, "order": "desc", "sort": "relevance"})
    return [item("Stack Exchange", x.get("title"), "Tags: " + ", ".join(x.get("tags", [])),
                 x.get("link"), favicon("stackoverflow.com"), "Score: " + str(x.get("score", 0)))
            for x in d.get("items", [])]

def arxiv(q, page):
    root = get_xml("https://export.arxiv.org/api/query",
                   {"search_query": "all:" + q, "start": page * PAGE_SIZE,
                    "max_results": PAGE_SIZE}, timeout=30)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    out = []
    for e in root.findall("a:entry", ns):
        title = e.findtext("a:title", "", ns).strip().replace("\n", " ")
        desc = e.findtext("a:summary", "", ns).strip().replace("\n", " ")
        url = e.findtext("a:id", "", ns)
        out.append(item("arXiv", title, desc, url, favicon("arxiv.org"), "Research paper"))
    return out

# ---------- APARAT ----------

def _walk_aparat_video_nodes(value, found):
    """Collect video objects from both current and legacy Aparat responses."""
    if isinstance(value, dict):
        attrs = value.get("attributes")
        if isinstance(attrs, dict):
            merged = dict(value)
            merged.update(attrs)
            if merged.get("hash_id") and (merged.get("title") or merged.get("name")):
                found.append(merged)
        if value.get("hash_id") and (value.get("title") or value.get("name")):
            found.append(value)
        for child in value.values():
            _walk_aparat_video_nodes(child, found)
    elif isinstance(value, list):
        for child in value:
            _walk_aparat_video_nodes(child, found)


def _walk_aparat_next(value):
    if isinstance(value, dict):
        links = value.get("links") or value.get("link") or {}
        if isinstance(links, dict):
            nxt = links.get("next")
            if nxt:
                return nxt
        if isinstance(value.get("next"), str) and value.get("next"):
            return value["next"]
        for child in value.values():
            result = _walk_aparat_next(child)
            if result:
                return result
    elif isinstance(value, list):
        for child in value:
            result = _walk_aparat_next(child)
            if result:
                return result
    return ""


def _aparat_item(v):
    h = str(v.get("hash_id") or v.get("uid") or "")
    if not h:
        return None
    uploader = v.get("uploader") or v.get("user") or {}
    if isinstance(uploader, dict):
        uploader_name = uploader.get("name") or uploader.get("username") or ""
    else:
        uploader_name = str(uploader)
    thumb = (v.get("thumbnail") or v.get("big_poster") or
             v.get("small_poster") or v.get("poster") or "")
    if isinstance(thumb, dict):
        thumb = thumb.get("url") or thumb.get("src") or ""
    title = v.get("title") or v.get("name") or ""
    description = v.get("description") or v.get("caption") or ""
    views = v.get("views") or v.get("view_count") or ""
    extra = "Aparat"
    if uploader_name:
        extra += " · " + uploader_name
    if views != "":
        extra += " · Views: " + str(views)
    return item("Aparat", title, description,
                v.get("url") or ("https://www.aparat.com/v/" + h), thumb, extra)


def aparat(q, page):
    """Search Aparat with current API and a legacy endpoint fallback."""
    headers = dict(HEADERS)
    headers.update({"Accept": "application/json, text/plain, */*",
                    "Referer": "https://www.aparat.com/",
                    "Origin": "https://www.aparat.com"})
    encoded = quote(q, safe="")
    candidates = [
        ("https://www.aparat.com/api/fa/v1/video/video/search/text/" + encoded,
         {"type_search": "search"}),
        ("https://www.aparat.com/etc/api/videoBySearch/text/" + encoded +
         "/perpage/" + str((page + 1) * PAGE_SIZE), None),
    ]
    found, seen, errors = [], set(), []
    for url, params in candidates:
        try:
            r = requests.get(url, params=params, headers=headers, timeout=TIMEOUT,
                             proxies=request_proxies())
            r.raise_for_status()
            data = r.json()
            nodes = []
            _walk_aparat_video_nodes(data, nodes)
            for v in nodes:
                normalized = _aparat_item(v)
                if normalized and normalized["url"] not in seen:
                    seen.add(normalized["url"])
                    found.append(normalized)
            if found:
                break
        except Exception as exc:
            errors.append(str(exc))
    # Fallback: Aparat's undocumented JSON endpoints frequently change.
    # Google News RSS can still return indexed public Aparat video pages.
    if not found:
        try:
            root = get_xml("https://news.google.com/rss/search",
                           {"q": "site:aparat.com/video " + q, "hl": "fa", "gl": "IR", "ceid": "IR:fa"})
            for node in root.findall("./channel/item"):
                title = node.findtext("title", "Aparat video")
                link = node.findtext("link", "")
                desc = html.unescape(re.sub(r"<[^>]+>", " ", node.findtext("description", "")))
                if "aparat.com" in link:
                    found.append(item("Aparat", title, desc, link,
                                      "https://www.google.com/s2/favicons?domain=aparat.com&sz=128",
                                      node.findtext("pubDate", "Indexed video")))
        except Exception as exc:
            errors.append(str(exc))
    start = page * PAGE_SIZE
    if not found and page == 0:
        raise RuntimeError("Aparat search failed: " + (errors[-1] if errors else "No indexed video records returned"))
    return found[start:start + PAGE_SIZE]

# ---------- 17 PERSIAN PUBLISHERS VIA GOOGLE NEWS RSS ----------

PERSIAN_NEWS = {
    "IRNA": "irna.ir",
    "Fars News": "farsnews.ir",
    "YJC": "yjc.ir",
    "ISNA": "isna.ir",
    "Mehr News": "mehrnews.com",
    "Tasnim": "tasnimnews.com",
    "Tabnak": "tabnak.ir",
    "Khabar Online": "khabaronline.ir",
    "Asr Iran": "asriran.com",
    "Fararu": "fararu.com",
    "Entekhab": "entekhab.ir",
    "Hamshahri": "hamshahrionline.ir",
    "Mashregh News": "mashreghnews.ir",
    "ILNA": "ilna.ir",
    "Radio Farda": " radiofarda.com".strip(),
    "BBC Persian": "bbc.com/persian",
    "DW Persian": "dw.com/fa-ir"
}

def publisher_search(source, domain, q, page):
    query = "site:" + domain + " " + q
    root = get_xml("https://news.google.com/rss/search",
                   {"q": query, "hl": "fa", "gl": "IR", "ceid": "IR:fa"})
    out = []
    for node in root.findall("./channel/item"):
        title = node.findtext("title", "")
        link = node.findtext("link", "")
        desc = node.findtext("description", "")
        pub = node.findtext("pubDate", "")
        # Strip RSS HTML tags without external libraries.
        desc = html.unescape(re.sub(r"<[^>]+>", " ", desc))
        desc = re.sub(r"\s+", " ", desc).strip()
        out.append(item(source, title, desc, link, favicon(domain.split("/")[0]), pub))
    return out[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]

# ---------- 12 GLOBAL OPEN SOURCES ----------

def openlibrary(q, page):
    d = get_json("https://openlibrary.org/search.json",
                 {"q": q, "limit": PAGE_SIZE, "page": page + 1})
    out = []
    for x in d.get("docs", []):
        key = x.get("key", "")
        cover = x.get("cover_i")
        img = "https://covers.openlibrary.org/b/id/" + str(cover) + "-M.jpg" if cover else ""
        out.append(item("Open Library", x.get("title"), ", ".join(x.get("author_name", [])[:4]),
                        "https://openlibrary.org" + key, img, str(x.get("first_publish_year", ""))))
    return out

def internet_archive(q, page):
    d = get_json("https://archive.org/advancedsearch.php",
                 {"q": q, "fl[]": ["identifier", "title", "description"],
                  "rows": PAGE_SIZE, "page": page + 1, "output": "json"})
    out = []
    for x in d.get("response", {}).get("docs", []):
        ident = x.get("identifier", "")
        out.append(item("Internet Archive", x.get("title"), x.get("description"),
                        "https://archive.org/details/" + ident,
                        "https://archive.org/services/img/" + ident, "Archive item"))
    return out

def crossref(q, page):
    d = get_json("https://api.crossref.org/works",
                 {"query": q, "rows": PAGE_SIZE, "offset": page * PAGE_SIZE})
    out = []
    for x in d.get("message", {}).get("items", []):
        title = (x.get("title") or [""])[0]
        doi = x.get("DOI", "")
        authors = ", ".join([(a.get("family", "") or "") for a in x.get("author", [])[:4]])
        out.append(item("Crossref", title, authors, x.get("URL") or ("https://doi.org/" + doi if doi else ""),
                        favicon("crossref.org"), "DOI: " + doi if doi else "Research"))
    return out

def openalex(q, page):
    d = get_json("https://api.openalex.org/works",
                 {"search": q, "per-page": PAGE_SIZE, "page": page + 1})
    out = []
    for x in d.get("results", []):
        out.append(item("OpenAlex", x.get("title"), (x.get("authorships") or [{}])[0].get("author", {}).get("display_name", ""),
                        x.get("doi") or x.get("id"), favicon("openalex.org"),
                        "Citations: " + str(x.get("cited_by_count", 0))))
    return out

def semantic_scholar(q, page):
    d = get_json("https://api.semanticscholar.org/graph/v1/paper/search",
                 {"query": q, "limit": PAGE_SIZE, "offset": page * PAGE_SIZE,
                  "fields": "title,abstract,url,year,authors"})
    out = []
    for x in d.get("data", []):
        authors = ", ".join([a.get("name", "") for a in x.get("authors", [])[:4]])
        out.append(item("Semantic Scholar", x.get("title"), x.get("abstract"), x.get("url"),
                        favicon("semanticscholar.org"), str(x.get("year", "")) + " " + authors))
    return out

def pubmed(q, page):
    d = get_json("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
                 {"db": "pubmed", "term": q, "retmax": PAGE_SIZE,
                  "retstart": page * PAGE_SIZE, "retmode": "json"})
    ids = d.get("esearchresult", {}).get("idlist", [])
    if not ids:
        return []
    s = get_json("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
                 {"db": "pubmed", "id": ",".join(ids), "retmode": "json"})
    out = []
    for pid in ids:
        x = s.get("result", {}).get(pid, {})
        out.append(item("PubMed", x.get("title"), x.get("fulljournalname"),
                        "https://pubmed.ncbi.nlm.nih.gov/" + pid + "/",
                        favicon("pubmed.ncbi.nlm.nih.gov"), str(x.get("pubdate", ""))))
    return out

def europepmc(q, page):
    d = get_json("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                 {"query": q, "format": "json", "pageSize": PAGE_SIZE, "page": page})
    out = []
    for x in d.get("resultList", {}).get("result", []):
        pid = x.get("id", "")
        source = x.get("source", "MED")
        out.append(item("Europe PMC", x.get("title"), x.get("authorString"),
                        "https://europepmc.org/article/" + source + "/" + pid,
                        favicon("europepmc.org"), str(x.get("pubYear", ""))))
    return out

def doaj(q, page):
    d = get_json("https://doaj.org/api/search/articles/" + quote(q, safe=""),
                 {"page": page, "pageSize": PAGE_SIZE})
    out = []
    for x in d.get("results", []):
        bib = x.get("bibjson", {})
        out.append(item("DOAJ", bib.get("title"), bib.get("abstract"),
                        (bib.get("link") or [{}])[0].get("url", ""),
                        favicon("doaj.org"), bib.get("year", "")))
    return out

def wikidata(q, page):
    d = get_json("https://www.wikidata.org/w/api.php",
                 {"action": "wbsearchentities", "search": q, "language": "en",
                  "format": "json", "limit": PAGE_SIZE, "continue": page * PAGE_SIZE})
    out = []
    for x in d.get("search", []):
        out.append(item("Wikidata", x.get("label"), x.get("description"),
                        "https://www.wikidata.org/wiki/" + x.get("id", ""),
                        favicon("wikidata.org"), x.get("id", "")))
    return out

def wikimedia(q, page):
    d = get_json("https://commons.wikimedia.org/w/api.php",
                 {"action": "query", "generator": "search", "gsrsearch": q,
                  "gsrnamespace": 6, "gsrlimit": PAGE_SIZE, "gsroffset": page * PAGE_SIZE,
                  "prop": "imageinfo", "iiprop": "url", "iiurlwidth": 320, "format": "json"})
    out = []
    for x in (d.get("query", {}).get("pages", {}) or {}).values():
        info = (x.get("imageinfo") or [{}])[0]
        out.append(item("Wikimedia Commons", x.get("title"), "Image/media file",
                        info.get("descriptionurl", ""), info.get("thumburl") or info.get("url", ""),
                        "Wikimedia media"))
    return out

def gdelt(q, page):
    d = get_json("https://api.gdeltproject.org/api/v2/doc/doc",
                 {"query": q, "mode": "ArtList", "format": "json",
                  "maxrecords": PAGE_SIZE, "startrecord": page * PAGE_SIZE + 1,
                  "sort": "HybridRel"})
    out = []
    for x in d.get("articles", []):
        out.append(item("GDELT", x.get("title"), x.get("seendate"),
                        x.get("url"), x.get("socialimage") or favicon("gdeltproject.org"),
                        x.get("domain", "")))
    return out

def gutenberg(q, page):
    d = get_json("https://gutendex.com/books/",
                 {"search": q, "page": page + 1})
    out = []
    for x in d.get("results", []):
        formats = x.get("formats", {})
        img = formats.get("image/jpeg", "")
        authors = x.get("authors", [])
        author_text = authors[0].get("name", "") if authors else ""
        out.append(item("Project Gutenberg", x.get("title"), author_text,
                        "https://www.gutenberg.org/ebooks/" + str(x.get("id", "")),
                        img, "Downloads: " + str(x.get("download_count", 0))))
    return out


# ---------- MODS, GAMES AND COMMUNITY SOURCES ----------

def modrinth(q, page):
    d = get_json("https://api.modrinth.com/v2/search",
                 {"query": q, "limit": PAGE_SIZE, "offset": page * PAGE_SIZE,
                  "index": "relevance"})
    out = []
    for x in d.get("hits", []):
        slug = x.get("slug", "")
        project_id = x.get("project_id", "")
        out.append(item("Modrinth", x.get("title") or x.get("slug"),
                        x.get("description"),
                        "https://modrinth.com/project/" + slug,
                        x.get("icon_url", ""),
                        "Downloads: " + str(x.get("downloads", 0)) +
                        (" · Project: " + project_id if project_id else "")))
    return out

def curseforge(q, page):
    api_key = os.environ.get("CURSEFORGE_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("CurseForge requires CURSEFORGE_API_KEY in the hosting environment.")
    headers = dict(HEADERS)
    headers["x-api-key"] = api_key
    params = {"gameId": 432, "searchFilter": q, "pageSize": PAGE_SIZE,
              "index": page * PAGE_SIZE, "sortField": 2, "sortOrder": "desc"}
    r = requests.get("https://api.curseforge.com/v1/mods/search",
                     params=params, headers=headers, timeout=TIMEOUT, proxies=request_proxies())
    r.raise_for_status()
    d = r.json()
    out = []
    for x in d.get("data", []):
        logo = x.get("logo") or {}
        out.append(item("CurseForge", x.get("name"), x.get("summary"),
                        x.get("links", {}).get("websiteUrl", ""),
                        logo.get("url", ""),
                        "Downloads: " + str(x.get("downloadCount", 0))))
    return out

def nine_minecraft(q, page):
    # Search-indexed public pages; no unofficial download mirror is used.
    return publisher_search("9Minecraft", "9minecraft.net", q, page)

def steam(q, page):
    d = get_json("https://store.steampowered.com/api/storesearch/",
                 {"term": q, "l": "english", "cc": "us"})
    items = d.get("items", [])
    start = page * PAGE_SIZE
    out = []
    for x in items[start:start + PAGE_SIZE]:
        app_id = x.get("id")
        if not app_id:
            continue
        out.append(item("Steam", x.get("name"), x.get("type", "Game"),
                        "https://store.steampowered.com/app/" + str(app_id) + "/",
                        x.get("tiny_image", ""), "Steam app ID: " + str(app_id)))
    return out

# ---------- REGISTRY ----------

SEARCHERS = {
    "YouTube": youtube,
    "GitHub": github,
    "Google Books": books,
    "Wikipedia": wikipedia,
    "Hacker News": hackernews,
    "Stack Exchange": stackexchange,
    "arXiv": arxiv,
    "Aparat": aparat,
    "CurseForge": curseforge,
    "Modrinth": modrinth,
    "9Minecraft": nine_minecraft,
    "Steam": steam,

    "IRNA": lambda q, p: publisher_search("IRNA", "irna.ir", q, p),
    "Fars News": lambda q, p: publisher_search("Fars News", "farsnews.ir", q, p),
    "YJC": lambda q, p: publisher_search("YJC", "yjc.ir", q, p),
    "ISNA": lambda q, p: publisher_search("ISNA", "isna.ir", q, p),
    "Mehr News": lambda q, p: publisher_search("Mehr News", "mehrnews.com", q, p),
    "Tasnim": lambda q, p: publisher_search("Tasnim", "tasnimnews.com", q, p),
    "Tabnak": lambda q, p: publisher_search("Tabnak", "tabnak.ir", q, p),
    "Khabar Online": lambda q, p: publisher_search("Khabar Online", "khabaronline.ir", q, p),
    "Asr Iran": lambda q, p: publisher_search("Asr Iran", "asriran.com", q, p),
    "Fararu": lambda q, p: publisher_search("Fararu", "fararu.com", q, p),
    "Entekhab": lambda q, p: publisher_search("Entekhab", "entekhab.ir", q, p),
    "Hamshahri": lambda q, p: publisher_search("Hamshahri", "hamshahrionline.ir", q, p),
    "Mashregh News": lambda q, p: publisher_search("Mashregh News", "mashreghnews.ir", q, p),
    "ILNA": lambda q, p: publisher_search("ILNA", "ilna.ir", q, p),
    "Radio Farda": lambda q, p: publisher_search("Radio Farda", "radiofarda.com", q, p),
    "BBC Persian": lambda q, p: publisher_search("BBC Persian", "bbc.com/persian", q, p),
    "DW Persian": lambda q, p: publisher_search("DW Persian", "dw.com/fa-ir", q, p),

    "Open Library": openlibrary,
    "Internet Archive": internet_archive,
    "Crossref": crossref,
    "OpenAlex": openalex,
    "Semantic Scholar": semantic_scholar,
    "PubMed": pubmed,
    "Europe PMC": europepmc,
    "DOAJ": doaj,
    "Wikidata": wikidata,
    "Wikimedia Commons": wikimedia,
    "GDELT": gdelt,
    "Project Gutenberg": gutenberg
}

# ---------- WEB UI ----------

HTML = r"""
<!doctype html><html lang="fa" dir="rtl"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Research Engine</title>
<style>
:root{--accent:#7867ff;--bg:#0b1020;--panel:#151d31;--line:#29344e;--text:#f4f6ff;--muted:#9caac5;--radius:18px}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font-family:Tahoma,"Segoe UI",Arial,sans-serif;min-height:100vh;background-image:linear-gradient(180deg,rgba(3,8,25,.68) 0%,rgba(5,12,32,.82) 48%,rgba(4,8,22,.94) 100%),url("/static/moon-forest.webp");background-position:center top;background-size:cover;background-repeat:no-repeat;background-attachment:fixed}
body:before{content:"";position:fixed;inset:0;pointer-events:none;z-index:-1;background:radial-gradient(ellipse at 50% 24%,rgba(37,124,221,.22),transparent 52%)}
nav{display:flex;justify-content:space-between;align-items:center;padding:15px 5%;border-bottom:1px solid #2c4c79;background:rgba(3,9,26,.72);backdrop-filter:blur(16px);position:sticky;top:0;z-index:5;box-shadow:0 8px 30px #0003}
nav a{color:#c9c3ff;text-decoration:none;margin-inline-start:12px;font-size:13px}.brand{font-weight:800;letter-spacing:.3px}
.hero{text-align:center;padding:75px 16px 36px;text-shadow:0 4px 22px #000b}.hero h1{font-size:clamp(30px,5vw,54px);margin:0 0 12px;background:linear-gradient(90deg,#fff,var(--accent));background-clip:text;color:transparent}.hero p{color:var(--muted);font-size:16px}
.wrap{max-width:1250px;margin:auto;padding:12px 20px 60px}.searchbox{display:flex;gap:10px;padding:10px;background:rgba(10,20,43,.78);border:1px solid #385a8a;border-radius:22px;box-shadow:0 20px 60px #0007;backdrop-filter:blur(14px)}
.searchbox input{flex:1;min-width:0;background:transparent;border:0;outline:0;color:white;padding:15px;font-size:17px}
button{border:0;border-radius:13px;padding:13px 23px;background:var(--accent);color:white;font-weight:800;cursor:pointer;transition:.2s}button:hover{filter:brightness(1.13);transform:translateY(-1px)}button.secondary{background:#222d45;color:#dbe3ff}
.tools{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:20px 0}.tools span{color:var(--muted);font-size:13px}
.groups{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 24px}.group{background:#151e31;border:1px solid var(--line);border-radius:12px;padding:9px 12px;font-size:13px;color:#dce3f7;cursor:pointer}.group:has(input:checked){border-color:var(--accent);background:color-mix(in srgb,var(--accent) 18%,#151e31)}.group input{accent-color:var(--accent);margin-left:5px}
#status{color:var(--muted);font-size:13px;margin:16px 0}#loading{display:none;color:#c6bfff;padding:15px}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));gap:14px}
.result{display:flex;gap:13px;padding:16px;background:linear-gradient(145deg,rgba(22,39,69,.88),rgba(7,15,32,.88));border:1px solid #29476c;border-radius:var(--radius);min-width:0;transition:.2s;box-shadow:0 8px 24px #0004;backdrop-filter:blur(10px)}.result:hover{transform:translateY(-3px);border-color:color-mix(in srgb,var(--accent) 65%,var(--line))}
.result img{width:105px;height:100px;object-fit:cover;border-radius:12px;background:#263149;flex-shrink:0}.content{min-width:0;flex:1}.tag{font-size:11px;color:#d6d0ff;background:#302b58;border-radius:20px;padding:5px 9px;display:inline-block}
h3{font-size:15px;line-height:1.5;margin:9px 0}.result a{color:#f3f4fa;text-decoration:none}.result a:hover{color:#b9afff}.desc{font-size:12px;line-height:1.65;color:#aeb8ce;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}.meta{font-size:11px;color:#8997b2;margin-top:8px}
#more{display:none;margin:25px auto}.foot{text-align:center;color:#697794;font-size:12px;padding:20px}
@media(max-width:650px){.hero{padding-top:38px}.searchbox{flex-direction:column}.searchbox button{width:100%}.grid{grid-template-columns:1fr}.result{padding:12px}.result img{width:80px;height:85px}}
</style></head><body>
<nav><div class="brand">✦ RESEARCH ENGINE</div><div>__NAV__</div></nav>
<section class="hero"><h1>Research Engine</h1><p>جست‌وجوی هوشمند در منابع علمی، خبر، ویدیو و انجمن‌ها</p></section>
<div class="wrap">
<div class="searchbox"><input id="q" placeholder="موضوع یا عبارت موردنظر را جست‌وجو کن…" autocomplete="off"><button onclick="startSearch()">جست‌وجو ↵</button></div>
<div class="tools"><span>منابع جست‌وجو:</span><button class="secondary" onclick="selectSources(true)">انتخاب همه</button><button class="secondary" onclick="selectSources(false)">پاک‌کردن انتخاب</button></div>
<div class="groups" id="sources"></div>
<div id="status">عبارت را وارد کن و منابع دلخواهت را انتخاب کن.</div><div id="loading">در حال جست‌وجو در منابع…</div>
<div id="results" class="grid"></div><button id="more" onclick="loadMore()">نتایج بیشتر</button>
<div class="foot">Research Engine · جست‌وجو در منابع عمومی</div></div>
<script>
const names=__SOURCE_NAMES__;
const defaultsOn=["CurseForge","Modrinth","Steam","YouTube","Aparat","IRNA","Fars News","YJC","ISNA","Mehr News","Tasnim","Wikipedia","Google Books","Open Library","Internet Archive","Crossref","OpenAlex","Semantic Scholar","PubMed","Europe PMC","DOAJ","Wikimedia Commons","GDELT"];
const sourceBox=document.getElementById("sources");
names.forEach(n=>{let l=document.createElement("label");l.className="group";let c=document.createElement("input");c.type="checkbox";c.value=n;c.checked=defaultsOn.includes(n);l.appendChild(c);l.appendChild(document.createTextNode(n));sourceBox.appendChild(l)});
function selectSources(v){document.querySelectorAll("#sources input").forEach(c=>c.checked=v)}
let keyword="",page=0,active=[],done=0,total=0,seen=new Set(),count=0,requestId=0,sourceErrors=[];
function add(x){let key=x.url||x.source+x.title;if(seen.has(key))return;seen.add(key);
 let card=document.createElement("article");card.className="result";
 if(x.image){let im=document.createElement("img");im.src=x.image;im.loading="lazy";im.alt="";im.referrerPolicy="no-referrer";im.onerror=()=>im.remove();card.appendChild(im)}
 let c=document.createElement("div");c.className="content";let tag=document.createElement("span");tag.className="tag";tag.textContent=x.source||"Source";
 let h=document.createElement("h3"),a=document.createElement("a");a.textContent=x.title||"بدون عنوان";a.href=x.url||"#";a.target="_blank";a.rel="noopener noreferrer";h.appendChild(a);
 let d=document.createElement("div");d.className="desc";d.textContent=x.description||"";
 let m=document.createElement("div");m.className="meta";m.textContent=x.extra||"";
 c.append(tag,h,d,m);card.appendChild(c);document.getElementById("results").appendChild(card);count++}
async function runSource(s,p,id){try{let r=await fetch("/api/search/"+encodeURIComponent(s)+"?q="+encodeURIComponent(keyword)+"&page="+p);let d=await r.json();if(id!==requestId)return;(d.results||[]).forEach(add);if(d.error)sourceErrors.push(s+": "+d.error)}
catch(e){if(id===requestId)sourceErrors.push(s+": اتصال برقرار نشد")}
if(id!==requestId)return;done++;document.getElementById("status").textContent=s+" · "+count+" نتیجه · "+done+"/"+total;
if(done===total){document.getElementById("loading").style.display="none";document.getElementById("more").style.display=count?"block":"none";document.getElementById("status").textContent="پایان جست‌وجو · "+count+" نتیجه · "+sourceErrors.length+" منبع با خطا."}}
function startSearch(){keyword=document.getElementById("q").value.trim();if(!keyword)return;requestId++;page=0;count=0;sourceErrors=[];seen.clear();document.getElementById("results").innerHTML="";
active=Array.from(document.querySelectorAll("#sources input:checked")).map(x=>x.value);if(!active.length){document.getElementById("status").textContent="حداقل یک منبع انتخاب کن.";return}
document.getElementById("more").style.display="none";document.getElementById("loading").style.display="block";done=0;total=active.length;document.getElementById("status").textContent="جست‌وجو در "+total+" منبع…";active.forEach(s=>runSource(s,0,requestId))}
function loadMore(){page++;done=0;sourceErrors=[];total=active.length;document.getElementById("more").style.display="none";document.getElementById("loading").style.display="block";active.forEach(s=>runSource(s,page,requestId))}
document.getElementById("q").addEventListener("keydown",e=>{if(e.key==="Enter")startSearch()});
</script></body></html>
"""

@app.route("/health")
def health():
    return jsonify({"status": "ok", "sources": len(SEARCHERS)})

@app.route("/")
def home():
    page = HTML.replace("__SOURCE_NAMES__", json.dumps(list(SEARCHERS.keys()), ensure_ascii=False))
    settings = site_settings()
    nav = ""
    if session.get("user_id"):
        nav += 'حساب: ' + html.escape(session.get("username","")) + ' · <a href="/logout">خروج</a>'
        if session.get("role") == "admin":
            nav += ' · <a href="/admin/design">طراحی سایت</a>'
    else:
        nav += '<a href="/login">ورود</a> · <a href="/register">ثبت‌نام</a>'
    page = page.replace("__NAV__", nav)
    page = page.replace('<title>Research Engine</title>', '<title>' + html.escape(settings.get("site_title","Research Engine")) + '</title>')
    page = page.replace('<h1>Research Engine</h1>', '<h1>' + html.escape(settings.get("site_title","Research Engine")) + '</h1>')
    page = page.replace('جست‌وجوی هوشمند در منابع علمی، خبر، ویدیو و انجمن‌ها', html.escape(settings.get("site_subtitle","جست‌وجوی هوشمند در منابع علمی، خبر، ویدیو و انجمن‌ها")))
    page = page.replace('--accent:#7867ff', '--accent:' + settings.get("accent","#7867ff"))
    page = page.replace('--bg:#0b1020', '--bg:' + settings.get("background","#0b1020"))
    page = page.replace('background:#10131b', 'background:' + settings.get("background","#10131b"))
    page = page.replace('background:#695cff', 'background:' + settings.get("accent","#695cff"))
    return render_template_string(page)


AUTH_STYLE = """
<style>
body{background:#10131b;color:#f1f3f8;font-family:Arial;margin:0;padding:35px}
.panel{max-width:520px;margin:35px auto;background:#1a202d;border:1px solid #343b4d;border-radius:16px;padding:25px}
input{width:100%;box-sizing:border-box;margin:7px 0 15px;padding:12px;border-radius:8px;border:1px solid #424b60;background:#111722;color:white}
button{padding:12px 20px;background:#695cff;color:white;border:0;border-radius:8px;cursor:pointer}
a{color:#b9b4ff}.muted{color:#aeb5c5;font-size:13px}.error{color:#ff9a9a}
</style>
"""
def auth_page(title, body):
    return render_template_string("<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{{title}}</title>"+AUTH_STYLE+"</head><body><div class='panel'><h2>{{title}}</h2>"+body+"</div></body></html>", title=title)

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username","").strip()
        password = request.form.get("password","")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", username) or len(password) < 8:
            return auth_page("Create account", "<p class='error'>Username must be 3–32 characters; password at least 8 characters.</p>"+register_form()), 400
        conn=db()
        try:
            cur=conn.execute("INSERT INTO accounts(username,password_hash,role) VALUES(?,?,?)",
                             (username,generate_password_hash(password),"user"))
            conn.commit()
            session.clear(); session["user_id"]=cur.lastrowid; session["username"]=username; session["role"]="user"
            return redirect(url_for("home"))
        except sqlite3.IntegrityError:
            return auth_page("Create account", "<p class='error'>Username already exists.</p>"+register_form()), 409
        finally: conn.close()
    return auth_page("Create account", register_form())

def register_form():
    return """<form method='post'><label>Username</label><input name='username' required minlength='3' maxlength='32' pattern='[A-Za-z0-9_.-]+'><label>Password</label><input name='password' type='password' required minlength='8'><button>Create account</button></form><p><a href='/login'>Login</a> · <a href='/'>Home</a></p>"""

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        username=request.form.get("username","").strip()
        password=request.form.get("password","")
        conn=db(); user=conn.execute("SELECT * FROM accounts WHERE username=?",(username,)).fetchone(); conn.close()
        if user and check_password_hash(user["password_hash"],password):
            session.clear(); session["user_id"]=user["id"]; session["username"]=user["username"]; session["role"]=user["role"]
            target=request.args.get("next","/")
            if not target.startswith("/") or target.startswith("//"): target="/"
            return redirect(target)
        return auth_page("Login", "<p class='error'>Incorrect username or password.</p>"+login_form()), 401
    return auth_page("Login", login_form())

def login_form():
    return """<form method='post'><label>Username</label><input name='username' required autocomplete='username'><label>Password</label><input name='password' type='password' required autocomplete='current-password'><button>Login</button></form><p><a href='/register'>Create account</a> · <a href='/'>Home</a></p>"""

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))

@app.route("/admin/design", methods=["GET","POST"])
@login_required
@admin_required
def admin_design():
    settings=site_settings()
    if request.method=="POST":
        title=request.form.get("site_title","Research Engine").strip()[:80] or "Research Engine"
        subtitle=request.form.get("site_subtitle","").strip()[:180]
        accent=request.form.get("accent","#695cff")
        background=request.form.get("background","#10131b")
        for value in (accent,background):
            if not re.fullmatch(r"#[0-9a-fA-F]{6}",value):
                abort(400)
        conn=db()
        for key,value in {"site_title":title,"site_subtitle":subtitle,"accent":accent,"background":background}.items():
            conn.execute("INSERT INTO site_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(key,value))
        conn.commit(); conn.close()
        return redirect(url_for("admin_design"))
    body="""<p class='muted'>Admin design controls · changes apply to the search homepage.</p>
    <form method='post'>
    <label>Website title</label><input name='site_title' maxlength='80' value='{{s.site_title}}' required>
    <label>Subtitle</label><input name='site_subtitle' maxlength='180' value='{{s.site_subtitle}}'>
    <label>Accent color</label><input type='color' name='accent' value='{{s.accent}}'>
    <label>Background color</label><input type='color' name='background' value='{{s.background}}'>
    <button>Save design</button></form><p><a href='/'>View website</a> · <a href='/logout'>Logout</a></p>"""
    return render_template_string("<!doctype html><html><head><meta charset='utf-8'>"+AUTH_STYLE+"</head><body><div class='panel'><h2>Design panel</h2>"+body+"</div></body></html>",s=settings)

@app.route("/api/search/<source>")
def api_search(source):
    q = request.args.get("q", "").strip()
    try:
        page = max(0, int(request.args.get("page", 0)))
    except ValueError:
        page = 0
    if not q:
        return jsonify({"results": []})
    fn = SEARCHERS.get(source)
    if not fn:
        return jsonify({"results": [], "error": "Unknown source"}), 404
    try:
        results = fn(q, page)
        return jsonify({"source": source, "results": results, "count": len(results)})
    except Exception as e:
        print("[{}] {}".format(source, e))
        return jsonify({"source": source, "results": [], "error": str(e)}), 200

if __name__ == "__main__":
    print("=" * 55)
    print("RESEARCH ENGINE - 37 SOURCES - FIXED APARAT / FASTER YOUTUBE")
    print("Open http://127.0.0.1:5000")
    print("YouTube proxy:", YOUTUBE_PROXY or "disabled")
    print("=" * 55)
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), debug=False, threaded=True)
