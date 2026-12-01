import json, re, hashlib
from pathlib import Path
from urllib.parse import urljoin, quote
import feedparser, httpx
from bs4 import BeautifulSoup

CONFIG = Path(__file__).resolve().parents[1] / "sources.json"

def load_sources():
    if not CONFIG.exists():
        return []
    text = CONFIG.read_text(encoding="utf-8").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(data, dict):
        for key in ("sources", "items", "jobs"):
            if isinstance(data.get(key), list):
                return data[key]
        return []
    if isinstance(data, list):
        return data
    return []

def extract_email(text):
    found = re.findall(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", text or "", re.I)
    return found[0] if found else ""

async def scan_sources():
    jobs = []
    headers = {"User-Agent": "PersonalJobResearchBot/1.0 (respect site policies)"}
    async with httpx.AsyncClient(timeout=25, follow_redirects=True, headers=headers) as client:
        for source in load_sources():
            if not isinstance(source, dict):
                continue
            if not source.get("enabled"):
                continue
            if source.get("type") == "html" and not isinstance(source.get("selectors"), dict):
                print(f"Source {source.get('name')} skipped: missing or invalid selectors")
                continue
            if source.get("type") not in ("rss", "html", "technopark"):
                print(f"Source {source.get('name')} skipped: unknown type {source.get('type')!r}")
                continue
            try:
                if source["type"] == "rss":
                    feed = feedparser.parse(source["url"])
                    for item in feed.entries:
                        title = item.get("title", "Untitled")
                        link = item.get("link", "")
                        desc = BeautifulSoup(item.get("summary", ""), "html.parser").get_text(" ", strip=True)
                        raw = f"{title} {desc}"
                        jobs.append({
                            "source": source["name"], "external_id": link or hashlib.sha256(raw.encode()).hexdigest(),
                            "title": title, "company": source.get("company", "Unknown"),
                            "location": source.get("location", "Not specified"), "url": link,
                            "email": extract_email(raw), "description": desc
                        })
                elif source["type"] == "html":
                    sel = source["selectors"]
                    max_pages = int(source.get("max_pages", 1) or 1)
                    for page in range(1, max_pages + 1):
                        page_url = source["url"]
                        if page > 1:
                            separator = "&" if "?" in page_url else "?"
                            page_url = f"{page_url}{separator}page={page}"
                        response = await client.get(page_url)
                        response.raise_for_status()
                        soup = BeautifulSoup(response.text, "html.parser")
                        items = soup.select(sel["items"])
                        if not items:
                            break
                        for item in items:
                            def get(key):
                                selector = sel.get(key)
                                if not selector: return ""
                                node = item.select_one(selector)
                                return node.get_text(" ", strip=True) if node else ""
                            link_node = item.select_one(sel.get("link", "a"))
                            link = urljoin(source["url"], link_node.get("href", "")) if link_node else source["url"]
                            title = get("title") or "Untitled"
                            desc = get("description")
                            raw = item.get_text(" ", strip=True)
                            detail_text = ""
                            if link and link != source["url"]:
                                try:
                                    detail_response = await client.get(link)
                                    detail_response.raise_for_status()
                                    detail_soup = BeautifulSoup(detail_response.text, "html.parser")
                                    detail_text = detail_soup.get_text(" ", strip=True)
                                except Exception:
                                    detail_text = ""
                            description = desc or (detail_text[:3000] if detail_text else raw)
                            jobs.append({
                                "source": source["name"], "external_id": link,
                                "title": title, "company": get("company") or source.get("company", "Unknown"),
                                "location": get("location") or source.get("location", "Not specified"), "url": link,
                                "email": extract_email(detail_text or raw), "description": description
                            })
                elif source["type"] == "technopark":
                    base_url = "https://technopark.in"
                    api_url = source.get("api_url", f"{base_url}/api/paginated-jobs")
                    max_pages = int(source.get("max_pages", 1) or 1)
                    page = 1
                    while page <= max_pages:
                        response = await client.get(api_url, params={"page": page, "search": "", "type": ""})
                        response.raise_for_status()
                        payload = response.json()
                        items = payload.get("data", []) if isinstance(payload, dict) else []
                        for item in items:
                            title = item.get("job_title") or "Untitled"
                            company = (item.get("company") or {}).get("company") or source.get("company", "Unknown")
                            job_id = item.get("id")
                            detail_url = f"{base_url}/job-details/{job_id}?job={quote(str(title))}" if job_id is not None else base_url
                            detail_text = ""
                            if job_id is not None:
                                try:
                                    detail_response = await client.get(detail_url)
                                    detail_response.raise_for_status()
                                    detail_text = BeautifulSoup(detail_response.text, "html.parser").get_text(" ", strip=True)
                                except Exception:
                                    detail_text = ""
                            raw = f"{title} {company}"
                            jobs.append({
                                "source": source["name"], "external_id": detail_url,
                                "title": title, "company": company,
                                "location": source.get("location", "Not specified"), "url": detail_url,
                                "email": extract_email(detail_text or raw), "description": detail_text[:3000] if detail_text else raw
                            })
                        current_page = payload.get("current_page", page) if isinstance(payload, dict) else page
                        last_page = payload.get("last_page", page) if isinstance(payload, dict) else page
                        if not items or current_page >= last_page:
                            break
                        page += 1
            except Exception as exc:
                print(f"Source {source.get('name')} failed: {exc}")
    return jobs
