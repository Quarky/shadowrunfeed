#!/usr/bin/env python3
"""Regression gate for Shadowrun's mixed context-curated RSS; no GM secrets."""
from __future__ import annotations
import argparse
import collections
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

ITS = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
TITLE = re.compile(r"^(\d{3}) · (STORY|ACTUAL PLAY|LORE) · (.+?) — (.+)$")
COUNTS = {"STORY": 50, "ACTUAL PLAY": 60, "LORE": 10}
PUBLIC_REDACTIONS = ("tiger-to-girl", "otaku child scene", "the child is definitely", "gm only")
def load(arg: str) -> ET.Element:
    if arg.startswith("https://"):
        request = urllib.request.Request(arg, headers={"User-Agent": "AppleCoreMedia/1.0"})
        with urllib.request.urlopen(request, timeout=20) as res:
            return ET.fromstring(res.read())
    with open(arg, "rb") as f:
        return ET.parse(f).getroot()

def validate(path: str) -> dict:
    root = load(path)
    items = root.findall("./channel/item")
    counts = collections.Counter()
    sources = {"STORY": set(), "ACTUAL PLAY": set(), "LORE": set()}
    guids: set[str] = set()
    enclosures: set[str] = set()
    errors: list[str] = []
    if len(items) != 120:
        errors.append(f"Expected 120 items, got {len(items)}")
    for pos, item in enumerate(items, 1):
        title = item.findtext("title", "")
        match = TITLE.fullmatch(title)
        if not match:
            errors.append(f"#{pos}: missing type/source/position in title")
            continue
        num, kind, source, episode = match.groups()
        if int(num) != pos:
            errors.append(f"#{pos}: incorrect sequence prefix {num}")
        counts[kind] += 1
        sources[kind].add(source)
        expected = ("STORY" if pos <= 20 and pos % 2 else "ACTUAL PLAY" if pos <= 20
                    else "LORE" if pos <= 40 and pos % 2 else "ACTUAL PLAY" if pos <= 40
                    else "ACTUAL PLAY" if pos % 2 else "STORY")
        if kind != expected:
            errors.append(f"#{pos}: {kind}, expected {expected}")
        desc = item.findtext("description", "")
        metadata_evidence = (
            "selected as a comparison for" in desc
            and "transcripts" in desc
        )
        creator_script_evidence = (
            "PRIMARY CREATOR-SCRIPT SAMPLE:" in desc
            and "CAMPAIGN LISTENING FOCUS:" in desc
            and "CREATOR'S ORIGINAL SCRIPT: https://" in desc
            and "EVIDENCE AND LIMITS:" in desc
            and "full audio" in desc
        )
        if len(desc) < 190 or not (metadata_evidence or creator_script_evidence):
            errors.append(f"#{pos}: insufficient episode-specific editorial evidence/uncertainty")
        if any(s in desc.lower() for s in PUBLIC_REDACTIONS):
            errors.append(f"#{pos}: private proposed GM content exposed")
        if item.findtext(ITS + "explicit", "").lower() not in ("yes", "no", "true", "false"):
            errors.append(f"#{pos}: invalid explicit label")
        g = item.findtext("guid", "")
        if not g or g in guids:
            errors.append(f"#{pos}: missing/duplicate GUID")
        guids.add(g)
        enclosure = item.find("enclosure")
        if enclosure is None:
            errors.append(f"#{pos}: missing audio enclosure")
            continue
        url = enclosure.get("url", "")
        n = enclosure.get("length", "0")
        if not url.startswith("https://") or not n.isdigit() or int(n) < 30000:
            errors.append(f"#{pos}: invalid publisher audio link/length")
        if url in enclosures:
            errors.append(f"#{pos}: duplicate enclosure")
        enclosures.add(url)
    # Channel-level explicit content advisory must not be inherited as the
    # episode rating: selected originals include both explicit and clean items.
    flags = collections.Counter(
        item.findtext(ITS + "explicit", "").strip().lower() for item in items
    )
    if flags["yes"] + flags["no"] + flags["true"] + flags["false"] != len(items):
        errors.append("Every item must retain its own publisher explicit rating")
    if flags["yes"] + flags["true"] == 0 or flags["no"] + flags["false"] == 0:
        errors.append("Blanket explicit rating: both explicit and clean episodes expected")
    # Creator-authored advisories from independently inspected original scripts.
    # Do not silently override the publisher's item-level explicit tag.
    woe_advisories = {
        2: "body gore", 3: "animal slaughter", 4: "murder",
        5: "police brutality", 6: "self-harm",
    }
    for item in items:
        title = item.findtext("title", "")
        match = re.search(r"WOE\\.BEGONE — ([2-6]):", title)
        if match:
            episode = int(match.group(1))
            content = item.findtext("description", "").lower()
            if "content advisory (creator" not in content or woe_advisories[episode] not in content:
                errors.append(f"Creator content advisory missing for WOE.BEGONE episode {episode}")
    if dict(counts) != COUNTS:
        errors.append(f"Wrong mix: {dict(counts)}; expected {COUNTS}")
    if len(set.union(*sources.values())) < 12:
        errors.append("Insufficient independent source variety")
    if len(sources["STORY"]) < 4 or len(sources["ACTUAL PLAY"]) < 5 or len(sources["LORE"]) < 2:
        errors.append("Inadequate source variety in one role")
    return {"ok": not errors, "total": len(items), "roles": dict(counts),
            "publisher_count": len(set.union(*sources.values())),
            "unique_guids": len(guids), "unique_audio": len(enclosures),
            "errors": errors[:40]}

def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("rss")
    a = p.parse_args()
    result = validate(a.rss)
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1

if __name__ == "__main__":
    sys.exit(main())
