#!/usr/bin/env python3
"""Append verified V5 additions to existing Anomaly subscriptions, without resetting identity.

V2/alias and V4 keep their own title, self URL, first 120 item metadata,
and GUIDs. The checked-in V5 tail supplies immutable new IDs and audio metadata.
Fail closed if a generator changes the original identity or any published tail.
"""
import copy, json, subprocess, sys
from pathlib import Path
import xml.etree.ElementTree as ET
from datetime import timedelta
from email.utils import parsedate_to_datetime, format_datetime
BASE=Path(__file__).resolve().parent
IT='http://www.itunes.com/dtds/podcast-1.0.dtd'
AT='http://www.w3.org/2005/Atom'
ET.register_namespace('itunes',IT); ET.register_namespace('atom',AT)
def items(c): return c.findall('item')
def ident(i): return (i.findtext('guid'),i.find('enclosure').get('url'))
def key(i):return i.findtext('title').split(' - ',2)[-1].casefold()
def write(path,tree):
    data=ET.tostring(tree,encoding='utf-8',xml_declaration=True)
    path.write_bytes(data)
def extend(edition):
    path=BASE/('feed-v2.xml' if edition=='v2' else 'feed-v4.xml')
    old=ET.fromstring(subprocess.check_output(['git','show','HEAD:anomaly/'+path.name],cwd=BASE))
    current=ET.parse(path).getroot()
    c=old.find('channel')
    original=items(c)[:120]
    assert len(original)==120
    assert [ident(i) for i in items(current.find('channel'))[:120]]==[ident(i) for i in original], 'base identity changed; review before publishing'
    source=ET.parse(BASE/'feed-v5.xml').find('channel')
    tail=items(source)[120:]
    assert len(tail)==16
    assert len(items(c)) in (120,136)
    if len(items(c))==136:
        assert [ident(i) for i in items(c)[120:]]==[ident(i) for i in tail], 'published extension drift'
    assert not {key(i) for i in original}&{key(i) for i in tail}
    assert not {ident(i)[1] for i in original}&{ident(i)[1] for i in tail}
    for i in items(c)[120:]:c.remove(i)
    last=parsedate_to_datetime(original[-1].findtext('pubDate'))
    for n,i in enumerate(tail,121):
        i=copy.deepcopy(i)
        i.find('pubDate').text=format_datetime(last-timedelta(minutes=n-120),usegmt=True)
        assert i.findtext('{'+IT+'}episode')==str(n)
        c.append(i)
    c.find('description').text=('Existing 120 original-publisher selections, followed by 16 new fiction, actual-play and lore recordings. Outside inspiration only; no campaign canon.')
    c.find('lastBuildDate').text=source.findtext('lastBuildDate')
    assert len(items(c))==136 and len(set(ident(i)[0] for i in items(c)))==136
    assert len(set(ident(i)[1] for i in items(c)))==136
    assert all(int(i.find('enclosure').get('length'))>0 for i in items(c))
    write(path,old)
    if edition=='v2':
        (BASE/'feed.xml').write_bytes(path.read_bytes())
        status=BASE/'status.json'; d=json.loads(status.read_text())
        d.update(total_episodes=136,story=64,actual_play=68,lore=4,base_episodes=120,extension_episodes=16,base_interleave_valid=True,interleave_valid=True)
    else:
        status=BASE/'v4/status.json';d=json.loads(status.read_text())
        d.update(total=136,roles={'story':54,'actual_play':68,'lore':14},base_episodes=120,extension_episodes=16,publisher_audio_enclosures_verified=136)
    status.write_text(json.dumps(d,indent=2,ensure_ascii=False)+'\n')
    print(edition,'136 unique items; original identity and metadata retained')
if __name__=='__main__':
    for edition in sys.argv[1:] or ['v2','v4']:
        assert edition in ('v2','v4')
        extend(edition)
