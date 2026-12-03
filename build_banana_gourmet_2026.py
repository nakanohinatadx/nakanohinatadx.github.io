#!/usr/bin/env python3
"""Build the static 2026 Banana Gourmet map catalog from TBS archive pages.

The catalog is editorial source data. OSM matches are suggestions only; this
script never creates or edits OpenStreetMap objects.
"""

from __future__ import annotations

import argparse
import html
import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path


BASE = "https://www.tbs.co.jp/sekkaku-h/archive/"
OUT = Path(__file__).parent / "dB" / "banana_gourmet_2026.json"
UA = "BananaGourmetMapCatalog/1.0 (static local catalog; contact via repository)"


class TextExtractor(HTMLParser):
    BLOCKS = {"address", "article", "br", "dd", "div", "dt", "h1", "h2", "h3", "h4", "h5", "li", "p", "section"}
    SKIP = {"script", "style", "noscript", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip_depth += 1
        if not self.skip_depth and tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1
        if not self.skip_depth and tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip_depth:
            self.parts.append(data)


def fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode("utf-8", errors="replace")


def plain_text(source: str) -> list[str]:
    parser = TextExtractor()
    parser.feed(source)
    raw = html.unescape("".join(parser.parts)).replace("\xa0", " ")
    return [re.sub(r"\s+", " ", line).strip() for line in raw.splitlines() if line.strip()]


def archive_index(source: str) -> list[dict]:
    found = []
    pattern = re.compile(
        r'<li\s+class="acv_lst"><a\s+href="\.\./archive/(\d{9})/".*?'
        r'<dt>(.*?)</dt>.*?<div\s+class="acv_title">(.*?)</div>', re.S
    )
    for episode_id, date_text, title_html in pattern.findall(source):
        title = re.sub(r"<br\s*/?>", " ", title_html)
        title = re.sub(r"<[^>]+>", "", title)
        found.append({
            "id": episode_id,
            "date": f"2026-{episode_id[4:6]}-{episode_id[6:8]}",
            "listingDate": html.unescape(re.sub(r"<[^>]+>", "", date_text)).strip(),
            "title": re.sub(r"\s+", " ", html.unescape(title)).strip(),
            "url": BASE + episode_id + "/",
        })
    return found


def page_content(lines: list[str], date: str) -> list[str]:
    date_jp = f"{int(date[5:7])}月{int(date[8:10])}日"
    matches = [i for i, line in enumerate(lines) if date_jp in line and "放送" in line]
    if not matches:
        return []
    # The browser title repeats the date before the visible page body.
    start = matches[-1]
    tail = lines[start + 1:]
    end = next((i for i, line in enumerate(tail) if line == "これまでの放送"), len(tail))
    return tail[:end]


def project_label(content: list[str], title: str) -> str:
    for line in content:
        clean = line.strip("『』「」〖〗")
        if "せっかく" in clean:
            return clean
    return title


def featured_items(content: list[str]) -> list[str]:
    """Keep compact dish/product facts without reproducing episode prose."""
    result = []
    for line in content:
        if line.startswith(("▶", "▷")) or line.startswith("住所"):
            continue
        if any(token in line for token in ("円", "「", "」", "『", "』", "〖", "〗")) or line.startswith(("・", "•")):
            if line not in result:
                result.append(line)
    return result


def extract_venues(episode: dict, content: list[str]) -> list[dict]:
    rows = []
    arrow_re = re.compile(r"^[▶▷]\s*([^▶▷]+?)\s*$")
    address_re = re.compile(r"^住所\s*[：:]\s*(.+)$")
    arrow_indices = [
        i for i, line in enumerate(content)
        if arrow_re.match(line) and "営業" not in arrow_re.match(line).group(1)
    ]
    for n, idx in enumerate(arrow_indices):
        match = arrow_re.match(content[idx])
        name = match.group(1).strip().strip("『』「」")
        stop = arrow_indices[n + 1] if n + 1 < len(arrow_indices) else len(content)
        segment = content[idx + 1:stop]
        address = next((m.group(1).strip() for line in segment if (m := address_re.match(line))), None)
        start = (arrow_indices[n - 1] + 1) if n else 0
        detail_lines = [line for line in content[start:idx] if line not in {"▶", "▶︎", "▷"}]
        # The first item is often a venue description; preserve all preceding
        # food/price notes as the show's original text instead of normalizing.
        details = [
            line for line in detail_lines
            if line and not line.startswith("住所")
            and ("円" in line or any(token in line for token in ("「", "」", "『", "』", "〖", "〗")) or line.startswith(("・", "•")))
        ]
        category = episode["projectId"]
        venue_id = f"{episode['id']}-{len(rows) + 1:02d}"
        tags = {"name": name}
        place_kind = "venue"
        low = name.lower()
        if any(word in name for word in ("旅館", "ホテル", "温泉宿")):
            tags["tourism"] = "hotel"
        elif any(word in name for word in ("喫茶", "珈琲", "カフェ")) or "coffee" in low:
            tags["amenity"] = "cafe"
        elif any(word in name for word in ("食堂", "定食", "料理", "そば", "蕎麦", "寿司", "鮨", "中華", "レストラン", "食事処", "茶屋", "ラーメン")):
            tags["amenity"] = "restaurant"
        elif not address:
            place_kind = "mentioned_place"
        if address:
            # Keep the source's full address available as a candidate tag. A
            # mapper should split/verify components before adding an OSM edit.
            tags["addr:full"] = address
            tags["addr:country"] = "JP"
        rows.append({
            "id": venue_id,
            "name": name,
            "nameJa": name,
            "recordType": place_kind,
            "programProject": {"id": category, "label": episode["projectLabel"]},
            "episode": {"id": episode["id"], "date": episode["date"], "url": episode["url"]},
            "address": address,
            "featuredText": details,
            "location": {"latitude": None, "longitude": None, "accuracyMeters": None},
            "osm": {
                "elementType": None,
                "elementId": None,
                "matchStatus": "unmatched",
                "candidateTags": tags,
                "source": {"publisher": "TBS Television", "url": episode["url"], "date": episode["date"]},
                "addressVerification": "published_by_tbs_unverified",
                "geocoding": {"provider": "Nominatim", "status": "pending" if address else "address_missing"},
            },
        })
    return rows


def geocode(records: list[dict]) -> None:
    cache = {}
    for record in records:
        if not record["address"]:
            continue
        address = record["address"]
        if address in cache:
            result = cache[address]
            record["location"].update(result["location"])
            record["osm"]["geocoding"].update(result["geocoding"])
            continue
        query = urllib.parse.urlencode({"q": address + ", Japan", "format": "jsonv2", "limit": 1})
        url = "https://nominatim.openstreetmap.org/search?" + query
        try:
            request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "ja,en"})
            with urllib.request.urlopen(request, timeout=30) as response:
                hits = json.loads(response.read().decode("utf-8"))
            if hits:
                hit = hits[0]
                record["location"].update({"latitude": float(hit["lat"]), "longitude": float(hit["lon"])})
                record["osm"]["geocoding"].update({
                    "status": "candidate",
                    "displayName": hit.get("display_name"),
                    "osmType": hit.get("osm_type"),
                    "osmId": hit.get("osm_id"),
                    "resultClass": hit.get("class"),
                    "resultType": hit.get("type"),
                    "attribution": "© OpenStreetMap contributors",
                })
                cache[address] = {"location": dict(record["location"]), "geocoding": dict(record["osm"]["geocoding"])}
            else:
                record["osm"]["geocoding"]["status"] = "not_found"
                cache[address] = {"location": dict(record["location"]), "geocoding": dict(record["osm"]["geocoding"])}
        except Exception as exc:
            record["osm"]["geocoding"].update({"status": "error", "message": str(exc)[:180]})
            cache[address] = {"location": dict(record["location"]), "geocoding": dict(record["osm"]["geocoding"])}
        time.sleep(1.1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--geocode", action="store_true", help="look up exact published addresses via public Nominatim")
    args = parser.parse_args()
    index_source = fetch(BASE + "2026.html")
    episodes = archive_index(index_source)
    records = []
    for episode in episodes:
        lines = plain_text(fetch(episode["url"]))
        content = page_content(lines, episode["date"])
        episode["projectLabel"] = project_label(content, episode["title"])
        episode["projectId"] = "project-" + hashlib.sha1(episode["projectLabel"].encode("utf-8")).hexdigest()[:10]
        episode["featuredItems"] = featured_items(content)
        episode["recordCount"] = 0
        rows = extract_venues(episode, content)
        episode["recordCount"] = len(rows)
        records.extend(rows)
        print(f"{episode['date']} lines={len(content)} records={len(rows)}", flush=True)
        time.sleep(0.35)
    if args.geocode:
        geocode(records)
    result = {
        "schemaVersion": 1,
        "catalog": "Banana Gourmet Map 2026",
        "program": "バナナマンの早起きせっかくグルメ！！",
        "year": 2026,
        "source": {"archiveUrl": BASE + "2026.html", "publisher": "TBS Television", "retrievedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
        "osmUsage": "OSM candidate tags and Nominatim coordinates are research metadata only. Verify each place and follow OpenStreetMap attribution and licensing before reuse; this catalog does not edit OSM.",
        "episodes": episodes,
        "records": records,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(episodes)} episodes and {len(records)} records to {OUT}")


if __name__ == "__main__":
    main()
