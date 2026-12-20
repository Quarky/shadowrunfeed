#!/usr/bin/env python3
"""Offline and optional live checks for the independent Charlie Moraband listening feed.

No original subscriber RSS is modified. No media file is downloaded or rehosted:
live probes are HEAD or bounded 0-1-byte HTTP range requests only.
"""
import argparse
import collections
import concurrent.futures
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
RSS = HERE / "feed.xml"
PUBLISHERS = REPO / "moraband" / "feed.xml"
DISCOVERY = REPO / "star-wars" / "deep-match-v2-discovery.json"
NEW_SOURCE_EVIDENCE = HERE / "source-evidence.json"
OPML = HERE / "subscribe.opml"
SELF = "https://raw.githubusercontent.com/Quarky/shadowrunfeed/main/star-wars/charlie-moraband-deep/feed.xml"
CDN = "https://cdn.jsdelivr.net/gh/Quarky/shadowrunfeed@13544b5a5e708f14ec7225d59c01838a1867c7a1/star-wars/charlie-moraband-deep/feed.xml"
ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
ATOM = "{http://www.w3.org/2005/Atom}"


def itemlist(payload):
    root = ET.fromstring(payload)
    assert root.tag == "rss" and root.get("version") == "2.0", "not RSS 2.0"
    channel = root.find("channel")
    assert channel is not None, "missing channel"
    return channel, channel.findall("item")


def check_local():
    source = RSS.read_bytes()
    ch, episodes = itemlist(source)
    assert len(episodes) == 46, f"expected 46, got {len(episodes)}"
    assert ch.find(ITUNES + "image") is not None, "missing podcast cover"
    link = ch.find(ATOM + "link")
    assert link is not None and link.attrib.get("href") == SELF, "wrong feed self link"
    assert ch.find(ITUNES + "type").text == "serial"
    roles = collections.Counter()
    guids = set()
    enclosure_urls = set()
    dates = []
    hydian = []
    for index, e in enumerate(episodes, 1):
        title = e.findtext("title") or ""
        role = re.match(r"^(\d{3}) · (LORE|STORY|ACTUAL PLAY|SHARD MOON TRANSITION) · ", title)
        assert role is not None, f"invalid role/rank {index}: {title}"
        assert int(role.group(1)) == index, f"wrong rank {index}: {title}"
        roles[role.group(2)] += 1
        assert e.findtext(ITUNES + "episode") == str(index), f"wrong episode number {index}"
        guid = e.findtext("guid")
        assert guid and guid not in guids, f"duplicate guid {index}"
        guids.add(guid)
        assert (e.findtext("link") or "").startswith("https://"), f"missing publisher link {index}"
        desc = e.findtext("description") or ""
        assert "Original source:" in desc and "Publisher date:" in desc, f"missing source attribution {index}"
        enc = e.find("enclosure")
        assert enc is not None, f"missing enclosure {index}"
        url = enc.get("url", "")
        assert url.startswith("https://") and urllib.parse.urlsplit(url).hostname, f"bad source url {index}"
        assert url not in enclosure_urls, f"duplicate audio enclosure {index}"
        enclosure_urls.add(url)
        assert int(enc.get("length", "0")) > 0, f"missing publisher size {index}"
        assert enc.get("type") in {"audio/mpeg", "audio/mp4", "audio/x-m4a"}, f"unsupported MIME {index}"
        args = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        assert not {"timetoken", "Expires", "expires", "Signature", "X-Amz-Signature"}.intersection(args), f"volatile signed URL {index}"
        pd = parsedate_to_datetime(e.findtext("pubDate"))
        assert pd.tzinfo is not None
        dates.append(pd.astimezone(timezone.utc))
        if "Chronicles of the Gatekeeper Act III" in title:
            hydian.append((index, enc.attrib))
    assert roles == {"LORE": 17, "ACTUAL PLAY": 25, "STORY": 3, "SHARD MOON TRANSITION": 1}, roles
    assert ch.find(ITUNES + "explicit").text == "yes", "source podcast includes explicit content; never advertise as clean"
    podcatcher_import = ET.fromstring(OPML.read_bytes())
    assert podcatcher_import.tag == "opml" and podcatcher_import.get("version") == "2.0"
    outlines = podcatcher_import.findall("./body/outline")
    assert len(outlines) == 1, "OPML must add exactly one new campaign feed"
    assert outlines[0].get("type") == "rss" and outlines[0].get("xmlUrl") == SELF
    assert all(episodes[i].findtext("title", "").startswith(str(i+1).zfill(3)+" · LORE · ") for i in range(17)), "dense lore must occupy first 17 positions"
    assert "Artifact of Vengeance" in episodes[17].findtext("title", ""), "Moraband holocron audio drama not featured"
    assert "Tombstone Blues" in episodes[18].findtext("title", ""), "Sith graveyard and clone bridge actual play not featured"
    assert [i for i, e in enumerate(episodes, 1) if "Skeleton Crew" in e.findtext("title", "")] == list(range(32, 39)), "Seven Skeleton Crew Korriban episodes must remain contiguous"
    assert len({e.find("enclosure").get("url") for e in episodes}) == len(episodes), "source duplicates"
    assert len([e for e in episodes if " SHARD MOON TRANSITION · " in e.findtext("title", "")]) == 1, "too much Shard Moon"
    assert dates == sorted(dates, reverse=True), "rank dates not descending"
    assert len(hydian) == 11, f"Hydian arc count {len(hydian)}"
    assert [i for i, _ in hydian] == list(range(21, 32)), "Hydian arc broken/in wrong order"
    _, original = itemlist(PUBLISHERS.read_bytes())
    assert len(original) == 11
    for source_episode, (_, new_attrs) in zip(original, hydian):
        old = source_episode.find("enclosure")
        assert old is not None
        for key in ("url", "length", "type"):
            assert new_attrs[key] == old.attrib[key], f"original Hydian {key} modified"
    assert "Korriban" in episodes[0].findtext("title")
    assert episodes[-1].findtext("title").startswith("046 · SHARD MOON TRANSITION")
    # Publisher-origin GUIDs remain separately recorded in the source-evidence ledger
    # even though this independent listening feed uses stable curation GUIDs.
    evidence = json.loads(NEW_SOURCE_EVIDENCE.read_text())
    assert evidence["newly_included_original_source_episodes"] == 20
    assert evidence["original_source_rss_records_matched"] == 24
    assert evidence["original_source_catalog_sources"] == 12
    assert len(evidence["selected"]) == 20
    assert len(evidence["excluded"]) == 4
    included = {row["selected_rank"]: row for row in evidence["selected"]}
    assert len(included) == 20
    assert all(1 <= i <= len(episodes) for i in included)
    assert all(row["source_original_guid"] and row["original_title"]
               and row["source_rss"].startswith("https://")
               and row["publisher_date"] for row in included.values())
    for rank, record in included.items():
        rss_item = episodes[rank - 1]
        source_enc = rss_item.find("enclosure")
        assert source_enc.get("url") == record["enclosure_url"], f"source URL changed at rank {rank}"
        assert int(source_enc.get("length")) == record["enclosure_bytes"], f"source bytes changed at rank {rank}"
        assert source_enc.get("type") == record["mime_type"], f"source MIME changed at rank {rank}"
        assert record["original_title"] in rss_item.findtext("description", ""), f"source original title missing at rank {rank}"
        assert record["publisher_date"] in rss_item.findtext("description", ""), f"source original date missing at rank {rank}"
    entry = next(x for x in json.loads(DISCOVERY.read_text())["candidates"]
                 if x["title"] == "121: Korriban & the Jedi Enclave (KOTOR II 12)")
    assert episodes[8].find("enclosure").get("url") == entry["publisher_enclosure_url"]
    assert episodes[8].find("enclosure").get("length") == str(entry["declared_bytes"])
    try:
        import feedparser
    except ImportError:
        pass
    else:
        f = feedparser.parse(source)
        assert not f.bozo, f.bozo_exception
        assert len(f.entries) == 46
    return {"offline": "PASS", "rss_bytes": len(source), "episode_count": len(episodes),
            "roles": dict(roles), "hydian_exact_original_media_count": len(hydian),
            "original_feed_changed": False,
            "first": episodes[0].findtext("title"),
            "last": episodes[-1].findtext("title")}


def request(url, method, timeout):
    headers = {"User-Agent": "PodbeanPodcast/Android",
               "Accept": "audio/*, application/rss+xml, application/xml, */*"}
    if method == "GET":
        headers["Range"] = "bytes=0-1"
    req = urllib.request.Request(url, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as res:
        ct = res.headers.get("Content-Type", "").lower()
        res.read(2) if method == "GET" else None
        return {"status": res.status, "content_type": ct,
                "url": res.url[:180], "method": method}


def media_probe(index, item, timeout):
    url = item.find("enclosure").get("url")
    errs = []
    # Actually open bounded media bytes first; HEAD-only is a lower-confidence fallback.
    for method in ("GET", "HEAD"):
        try:
            r = request(url, method, timeout)
            if r["status"] in (200, 206) and ("audio/" in r["content_type"] or
                                              "application/octet-stream" in r["content_type"]):
                return {"index": index, "ok": True, **r, "media_bytes_probed": method == "GET", "declared_partial_range": method == "GET" and r["status"] == 206}
            errs.append(f"{method}: suspicious status/content-type {r}")
        except Exception as exc:
            errs.append(f"{method}: {type(exc).__name__} {str(exc)[:160]}")
    return {"index": index, "ok": False, "errors": errs}


def run_live(do_media, do_cdn, timeout):
    _, rows = itemlist(RSS.read_bytes())
    out = {}
    if do_media:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            probes = list(pool.map(lambda p: media_probe(p[0], p[1], timeout),
                                   enumerate(rows, 1)))
        out["media"] = {"ok_count": sum(p["ok"] for p in probes),
                        "failed_count": sum(not p["ok"] for p in probes),
                        "byte_get_count": sum(p.get("media_bytes_probed", False) for p in probes),
                        "byte_range_206_count": sum(p.get("declared_partial_range", False) for p in probes),
                        "header_only_count": sum(p["ok"] and not p.get("media_bytes_probed", False) for p in probes),
                        "results": probes}
    if do_cdn:
        mirrors = [SELF, CDN, CDN.replace("cdn.jsdelivr.net", "fastly.jsdelivr.net"),
                   CDN.replace("cdn.jsdelivr.net", "gcore.jsdelivr.net")]
        checks = []
        ids = [e.findtext("guid") for e in rows]
        for u in mirrors:
            try:
                req = urllib.request.Request(u, headers={"User-Agent": "PodbeanPodcast/Android",
                    "Accept": "application/rss+xml,application/xml,text/xml,*/*"})
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw = resp.read(1048576)
                    _, theirs = itemlist(raw)
                    same = [x.findtext("guid") for x in theirs] == ids
                    checks.append({"url": u, "http": resp.status,
                                   "content_type": resp.headers.get("Content-Type"),
                                   "episodes": len(theirs), "guid_list_matches": same})
            except Exception as exc:
                checks.append({"url": u, "error": str(exc)[:240]})
        out["cdn"] = checks
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--probe-media", action="store_true")
    p.add_argument("--check-cdn", action="store_true")
    p.add_argument("--timeout", type=int, default=9)
    p.add_argument("--json-report", default="")
    args = p.parse_args()
    report = check_local()
    report.update(run_live(args.probe_media, args.check_cdn, args.timeout))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.json_report:
        Path(args.json_report).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    if args.check_cdn and not all(x.get("guid_list_matches") for x in report["cdn"]):
        bad = [x.get("url") for x in report["cdn"] if not x.get("guid_list_matches")]
        sys.exit(f"FAIL: stale or inaccessible public RSS mirrors: {bad}; primary alone is not sufficient")
