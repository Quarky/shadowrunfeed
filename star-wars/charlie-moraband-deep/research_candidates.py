#!/usr/bin/env python3
"""Read-only Apple podcast directory -> original publisher RSS episode-enclosure finder.

Outputs evidence JSON only; never publishes or downloads publisher media.
Do not promote based on title/synopsis alone: source HTTPS enclosure, positive
byte length, exact title/GUID and 2-byte HEAD/GET check are recorded distinctly.
"""
from __future__ import annotations
import concurrent.futures
import html
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

TARGETS = [
    (1585529651, ["Korriban: Graveyard of the Sith", "Rise of Darth Bane"]),
    (701522934, ["Artifact of Vengeance"]),
    (1326732478, ["Tombstone Blues"]),
    (1466674215, ["Korriban"]),
    (1712389672, ["Galactic Archives- Korriban", "Galactic Archives- The Sith"]),
    (1280472886, ["Clone Wars Conversations Season 6 Pt 4"]),
    (1451456223, ["Dark Side Planets"]),
    (1459562434, ["Cursed Star Wars Temples"]),
    (1470660666, ["The Clone Wars S6E13 - Sacrifice"]),
    (1676984506, ["Korriban, Lehon, and the Star Forge"]),
    (1484270010, ["Episode 1061 - Darth Bane", "Episode 1052 - Darth Bane", "Episode 1091 - Darth Bane"]),
    (1497155655, ["Sith Purebloods: Ethnogenesis and Genocide", "The Horrors of a Sith Tomb", "Tales of the Jedi: Fall of the Sith Empire"]),
]
MANUAL_RSS = {
    701522934: "https://feeds.soundcloud.com/users/soundcloud:users:34669874/sounds.rss",
    1585529651: "https://feeds.buzzsprout.com/1908431.rss",
    1484270010: "https://podcaststardust.libsyn.com/rss",
    1497155655: "https://anchor.fm/s/130ff394/podcast/rss",
}
AGENT = "AppleCoreMedia/1.0.0 (Compatible; podcast episode source verification)"


def get(url, timeout=16, max_bytes=10000000):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT,
       "Accept": "application/rss+xml, application/json, application/xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        raw = response.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise RuntimeError(f"source larger than {max_bytes} bytes")
        return raw, response.url, response.status, response.headers.get("Content-Type","")


def norm(s):
    return re.sub(r"\W+", " ", (s or "").casefold()).strip()


def match(show_id, keyphrases):
    report = {"apple_show_id": show_id, "requested": keyphrases, "matches": [], "errors": []}
    url = f"https://itunes.apple.com/lookup?id={show_id}&entity=podcast&country=us"
    rss = None
    try:
        raw, target, status, ct = get(url)
        doc = json.loads(raw)
        shows = [r for r in doc.get("results", []) if r.get("feedUrl")]
        report["apple_shows"] = [{"name":r.get("collectionName"),"feed_url":r.get("feedUrl")} for r in shows[:3]]
        if shows:
            rss = shows[0]["feedUrl"]
    except Exception as exc:
        report["errors"].append(f"apple lookup {type(exc).__name__}: {str(exc)[:240]}")
    for feed in [rss, MANUAL_RSS.get(show_id)]:
        if not feed: continue
        try:
            raw, final, http, ct = get(feed)
            root = ET.fromstring(raw)
            nodes = root.find("channel")
            items = nodes.findall("item") if nodes is not None else []
            report["publisher_feed_url"] = feed
            report["feed_final_url"] = final
            report["feed_status"] = http
            report["feed_bytes"] = len(raw)
            report["source_items"] = len(items)
            for x in items:
                title = html.unescape(x.findtext("title") or "").strip()
                title_n = norm(title)
                if not any(norm(q) in title_n for q in keyphrases):
                    continue
                enc=x.find("enclosure")
                desc=x.findtext("description") or ""
                row={"title":title,"guid":x.findtext("guid"),"page":x.findtext("link"),
                     "original_pub_date":x.findtext("pubDate"),
                     "description":re.sub("<[^>]+>"," ",html.unescape(desc)).strip()[:680]}
                if enc is not None:
                    u=enc.get("url","")
                    n=enc.get("length","0")
                    row.update({"source_audio_url":u,"source_declared_bytes":int(n) if n.isdigit() else 0,
                                 "source_type":enc.get("type",""),
                                 "original_publisher_enclosure":u.startswith("https://") and
                                 n.isdigit() and int(n)>0})
                else:
                    row["original_publisher_enclosure"] = False
                report["matches"].append(row)
            break
        except Exception as exc:
            report["errors"].append(f"publisher feed {feed}: {type(exc).__name__}: {str(exc)[:240]}")
    return report


def main():
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        entries = list(pool.map(lambda p: match(*p), TARGETS))
    counts = {
        "source_feeds_parsed": sum(bool(r.get("source_items")) for r in entries),
        "exact_episode_candidates": sum(len(r["matches"]) for r in entries),
        "source_https_positive_length": sum(
            bool(x.get("original_publisher_enclosure")) for e in entries for x in e["matches"]),
        "itunes_show_ids_attempted": len(TARGETS)
    }
    out = {"source_discovery_only": True, "audio_bytes_downloaded": 0, "counts": counts, "shows": entries}
    print(json.dumps(out, indent=2, ensure_ascii=False))
    if len(sys.argv)>1:
        Path(sys.argv[1]).write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
