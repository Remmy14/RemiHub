"""Bounded provider adapters; isolated QA uses bundled, deterministic samples."""
from concurrent.futures import ThreadPoolExecutor
import json
from html.parser import HTMLParser
import re
import unicodedata
from urllib.parse import quote, urlencode, urlparse
import requests

from backend.core.qa_isolation import qa_isolated
from backend.services.humidor_labels import variant_label

SHELF = "https://www.thecigarshelf.com"
ELITE = "https://www.elitecigarlibrary.com"
QA_MATCHES = [
    {"provider": "cigar_shelf", "source_id": "qa-padron-1964", "label": "Padrón 1964 Anniversary Maduro", "source_url": SHELF + "/cigars/qa-padron-1964", "simulated": True},
    {"provider": "elite", "source_id": "qa-1964", "display_text": "Padrón 1964 Anniversary Series", "label": "Padrón 1964 Anniversary Series", "source_url": ELITE + "/cigars/64201/", "simulated": True},
]


def normalize_query(value):
    return " ".join("".join(char for char in unicodedata.normalize("NFKD", value)
                            if not unicodedata.combining(char)).split())


def _json(url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {"www.thecigarshelf.com", "www.elitecigarlibrary.com"}:
        raise ValueError("Unsupported provider URL")
    with requests.get(url, timeout=(2, 4), allow_redirects=False, stream=True, headers={"Accept": "application/json"}) as response:
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("Provider response unavailable")
        chunks = []
        size = 0
        for chunk in response.iter_content(16384):
            size += len(chunk)
            if size > 512000:
                raise ValueError("Provider response too large")
            chunks.append(chunk)
    return json.loads(b"".join(chunks))


def _text(url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != "www.elitecigarlibrary.com":
        raise ValueError("Unsupported provider URL")
    with requests.get(url, timeout=(2, 4), allow_redirects=False, stream=True,
                      headers={"Accept": "text/html"}) as response:
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("Provider response unavailable")
        chunks, size = [], 0
        for chunk in response.iter_content(16384):
            size += len(chunk)
            if size > 512000:
                raise ValueError("Provider response too large")
            chunks.append(chunk)
    return b"".join(chunks).decode("utf-8", errors="replace")


def _label(*values):
    words = []
    for value in values:
        if not value:
            continue
        incoming = str(value).strip().split()
        if not incoming:
            continue
        existing = [word.casefold() for word in words]
        lower = [word.casefold() for word in incoming]
        overlap = next((length for length in range(min(len(existing), len(lower)), 0, -1)
                        if existing[-length:] == lower[:length]), 0)
        if lower and len(lower) <= len(existing) and any(existing[i:i + len(lower)] == lower for i in range(len(existing) - len(lower) + 1)):
            continue
        words.extend(incoming[overlap:])
    return " ".join(words)


def _name(row):
    value = row.get("name") or row.get("title")
    if value:
        words = str(value).split()
        for prefix in (row.get("brand"), row.get("line")):
            parts = str(prefix or "").split()
            if parts and [word.casefold() for word in words[:len(parts)]] == [word.casefold() for word in parts]:
                words = words[len(parts):]
        return " ".join(words) or str(value)
    return str(row.get("vitola") or row.get("line") or row.get("slug", "").replace("-", " ")).strip()


def _flavors(value):
    if not isinstance(value, list):
        return []
    return [str(item.get("name") if isinstance(item, dict) else item) for item in value
            if (item.get("name") if isinstance(item, dict) else item)]


def _countries(value):
    if isinstance(value, list):
        return ", ".join(str(item) for item in value if item) or None
    return value


def shelf_search(query):
    response = _json(SHELF + "/api/v1/cigars?" + urlencode({"q": normalize_query(query), "limit": 200}))
    rows = response.get("cigars", response.get("results", [])) if isinstance(response, dict) else response
    if not isinstance(rows, list):
        raise ValueError("Invalid Cigar Shelf search response")
    total = response.get("total", response.get("count")) if isinstance(response, dict) else None
    if total is not None and (not isinstance(total, int) or isinstance(total, bool) or total < 0):
        raise ValueError("Invalid Cigar Shelf total")
    limited = rows[:200]
    matches = [{"provider": "cigar_shelf", "source_id": str(r["slug"]),
                "label": _label(r.get("brand"), r.get("line"), r.get("vitola") or _name(r), r.get("wrapper_shade")),
                "source_url": SHELF + "/api/v1/cigars/" + quote(str(r["slug"]), safe=""), "simulated": False}
               for r in limited if isinstance(r, dict) and r.get("slug")]
    return {"matches": matches, "more": (total is not None and total > len(matches)) or len(rows) > 200,
            "total": total, "returned": len(matches)}


def elite_search(query):
    # Automated Elite reuse is unconfirmed. Keep this adapter fixture-tested but never call it live.
    rows = _json(ELITE + "/api/dropdown-options/?" + urlencode({"term": normalize_query(query)}))
    if isinstance(rows, dict):
        rows = rows.get("results", [])
    if not isinstance(rows, list):
        raise ValueError("Invalid Elite search response")
    return [{"provider": "elite", "source_id": str(r["id"]), "display_text": str(r["text"]), "label": str(r["text"]),
             "source_url": None, "simulated": False} for r in rows if isinstance(r, dict) and r.get("id") is not None and r.get("text")]


def search_sources(query, adapters):
    """Merge allowed adapters concurrently while preserving each provider's failure."""
    matches, errors, more = [], [], {}
    with ThreadPoolExecutor(max_workers=max(1, len(adapters))) as pool:
        futures = [(key, pool.submit(adapter, query)) for key, adapter in adapters]
        for key, future in futures:
            try:
                result = future.result(timeout=7)
                if isinstance(result, dict):
                    matches.extend(result["matches"])
                    more[key] = {field: result.get(field) for field in ("more", "total", "returned")}
                else:
                    matches.extend(result)
            except Exception:
                errors.append(key)
    return {"matches": matches, "errors": errors, "more": more}


def search(query):
    if qa_isolated():
        normalized = normalize_query(query).casefold()
        def sample(index, provider):
            def adapter(_query):
                if "failure" in normalized and (provider in normalized or
                                                ("shelf" in normalized and provider == "cigar_shelf") or
                                                ("provider" in normalized)):
                    raise ValueError("Synthetic provider failure")
                return [QA_MATCHES[index]] if "padron" in normalized or "failure" in normalized else []
            return adapter
        return search_sources(query, (("cigar_shelf", sample(0, "cigar_shelf")),
                                      ("elite", sample(1, "elite"))))
    # Elite remains excluded from live requests until automated reuse is authorized.
    return search_sources(query, (("cigar_shelf", shelf_search),))


def details(provider, source_id, display_text=None):
    if qa_isolated():
        match = next((r for r in QA_MATCHES if r["provider"] == provider and r["source_id"] == source_id), None)
        if not match:
            raise ValueError("Sample provider record not found")
        sample = {"brand": "Padrón", "line": "1964 Anniversary", "name": "Maduro", "vitola": "Torpedo", "length": "6 in", "ring": 52,
                "wrapper": "Nicaraguan", "binder": "Nicaraguan", "filler": "Nicaraguan", "origin": "Nicaragua", "strength": "Full",
                "flavors": ["cocoa"], "provider": provider, "source_id": source_id, "source_url": match["source_url"], "simulated": True}
        if provider == "elite":
            if display_text != match["label"]:
                raise ValueError("Elite display text mismatch")
            sample["source_id"] = "64201"
            sample["display_label"] = variant_label(sample)
            return {"variants": [sample]}
        return sample
    if provider != "cigar_shelf" or not source_id or len(source_id) > 200 or "/" in source_id:
        raise ValueError("Provider detail unavailable")
    row = _json(SHELF + "/api/v1/cigars/" + quote(source_id, safe=""))
    if not isinstance(row, dict) or row.get("slug") != source_id:
        raise ValueError("Provider detail unavailable")
    wrapper = _label(row.get("wrapper_leaf"), row.get("wrapper_country"), row.get("wrapper_shade")) or row.get("wrapper")
    length = row.get("length_inches") or row.get("length")
    return {"brand": str(row.get("brand") or "Unknown"), "line": row.get("line"), "name": _name(row) or source_id.replace("-", " "),
            "vitola": row.get("vitola"), "length": f"{length} in" if length and row.get("length_inches") else (str(length) if length else None),
            "ring": row.get("ring_gauge") or row.get("ring"), "wrapper": wrapper, "binder": row.get("binder_country") or row.get("binder"),
            "filler": _countries(row.get("filler_countries")) or row.get("filler"), "origin": row.get("origin_country") or row.get("country_of_origin") or row.get("origin"),
            "strength": row.get("strength"), "flavors": _flavors(row.get("flavour_tags") or row.get("flavors")),
            "provider": provider, "source_id": source_id, "source_url": SHELF + "/api/v1/cigars/" + quote(source_id, safe=""), "simulated": False}


class _EliteTable(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.row = None
        self.cell = None
        self.link = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in {"td", "th"} and self.row is not None:
            self.cell = {"text": "", "link": None, "header": tag == "th"}
        elif tag == "a" and self.cell is not None:
            self.cell["link"] = dict(attrs).get("href")

    def handle_data(self, data):
        if self.cell is not None:
            self.cell["text"] += data

    def handle_endtag(self, tag):
        if tag in {"td", "th"} and self.cell is not None:
            self.cell["text"] = " ".join(self.cell["text"].split())
            self.row.append(self.cell)
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None


def elite_details_fixture(html, lookup_id, display_text):
    """Parse exact HTML results without equating dropdown IDs with cigar links."""
    if not isinstance(html, str) or not display_text or not lookup_id:
        raise ValueError("Elite exact HTML unavailable")
    table = _EliteTable()
    table.feed(html)
    headers = next((row for row in table.rows if all(any(cell["header"] and cell["text"].casefold() == name for cell in row)
                                                  for name in ("cigar", "wrapper"))), None)
    if headers is None:
        raise ValueError("Elite Cigar and Wrapper columns unavailable")
    columns = {cell["text"].casefold(): i for i, cell in enumerate(headers)}
    results = []
    for row in table.rows[table.rows.index(headers) + 1:]:
        if len(row) <= columns["cigar"] or row[columns["cigar"]]["text"] != display_text:
            continue
        if len(row) != len(headers):
            raise ValueError("Elite exact row width mismatch")
        link = row[columns["cigar"]]["link"] or ""
        matched = re.fullmatch(r"/cigars/([0-9]+)/?", link)
        if not matched:
            raise ValueError("Elite exact row link mismatch")
        value = lambda key: row[columns[key]]["text"] or None if key in columns else None
        ring_text = value("ring gauge")
        ring_match = re.fullmatch(r"\d+", ring_text or "")
        length = value("length")
        name = display_text
        brand = name.split()[0]
        variant = {"brand": brand, "line": None, "name": name, "vitola": value("shape"),
                        "length": f"{length} in" if length and re.fullmatch(r"\d+(?:\.\d+)?", length) else length,
                        "ring": int(ring_text) if ring_match else None,
                        "wrapper": _label(value("wrapper"), value("color")), "binder": value("binder"),
                        "filler": value("filler"), "origin": value("country"), "strength": value("strength"),
                        "flavors": [], "provider": "elite", "source_id": matched.group(1),
                        "source_url": ELITE + link, "simulated": False}
        variant["display_label"] = variant_label(variant)
        results.append(variant)
    if not results:
        raise ValueError("Elite exact row unavailable")
    if len({r["source_id"] for r in results}) != len(results):
        raise ValueError("Elite duplicate cigar links")
    return results


def elite_details(source_id, display_text):
    """Exact-row adapter for fixture qualification. Never enabled in live routing."""
    if not source_id or len(source_id) > 200 or not display_text or len(display_text) > 300:
        raise ValueError("Invalid Elite source ID")
    return elite_details_fixture(_text(ELITE + "/search/?" + urlencode({"cigar": source_id})), source_id, display_text)
