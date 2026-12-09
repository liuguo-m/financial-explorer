"""Publish owner-authored, explicitly labelled notes; never execute issue text."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import requests

ROOT = Path(__file__).resolve().parents[1]
MARKER = re.compile(r'<!-- financial-note:\s*(\{[^\n]*\})\s*-->')
WATCH_MARKER = re.compile(r'<!-- financial-watchlist:\s*(\{[^\n]*\})\s*-->')
WATCH_GROUP_LINE = re.compile(r'^分组[：:][ \t]*([^\r\n]*)', re.MULTILINE)
WATCH_GROUP_SEPARATOR = re.compile(r'[,，、;；/／|｜]+')


def accepted_note(issue, config, catalog):
    if ('pull_request' in issue or issue.get('state') != 'open'
            or issue.get('user', {}).get('id') != config['owner_id']
            or config['label'] not in [v.get('name') for v in issue.get('labels', [])]):
        return None
    body = issue.get('body') or ''
    matches = list(MARKER.finditer(body))
    if len(matches) != 1:
        return None
    try:
        target = json.loads(matches[0].group(1))
    except ValueError:
        return None
    if not isinstance(target, dict):
        return None
    kind, key = target.get('kind'), target.get('key')
    valid = ({s['code'] for s in catalog['stocks']} if kind == 'stock'
             else {g['id'] for g in catalog['groups']} if kind == 'industry' else set())
    if not isinstance(key, str) or key not in valid:
        return None
    number = int(issue['number'])
    return dict(number=number, kind=kind, key=key, title=issue.get('title') or '未命名心得',
                body=MARKER.sub('', body).strip(), created_at=issue['created_at'], updated_at=issue['updated_at'],
                url=f"https://github.com/{config['repository']}/issues/{number}")


def accepted_watch(issue, config, catalog):
    if 'pull_request' in issue or issue.get('state') not in ('open','closed'):
        return None
    author = (issue.get('user') or {}).get('id')
    labeled = config.get('watchlist_label','investment-watchlist') in [v.get('name') for v in issue.get('labels', [])]
    contributor = author in config.get('watchlist_contributors', {}).values()
    if not ((author == config['owner_id'] and labeled)
            or (contributor and (labeled or (issue.get('title') or '').startswith('[自选] ')))):
        return None
    body = issue.get('body') or ''
    matches = list(WATCH_MARKER.finditer(body))
    if len(matches) != 1:
        return None
    try:
        target = json.loads(matches[0].group(1))
    except ValueError:
        return None
    code = target.get('code') if isinstance(target, dict) else None
    if not isinstance(code,str) or code not in {s['code'] for s in catalog['stocks']}:
        return None
    group_line = WATCH_GROUP_LINE.search(body)
    names = WATCH_GROUP_SEPARATOR.split(group_line.group(1)) if group_line else []
    groups = list(dict.fromkeys(name.strip() for name in names if name.strip())) or ['观察']
    return dict(code=code,number=int(issue['number']),state=issue['state'],group=groups[0],groups=groups,
                body=WATCH_MARKER.sub('',body).strip(),created_at=issue['created_at'],updated_at=issue['updated_at'],
                url=f"https://github.com/{config['repository']}/issues/{int(issue['number'])}")


def canonical_watchlist(entries):
    # One record per stock. Closing the newest record removes the
    # stock even if an accidentally duplicated older record is still open.
    by_code = {}
    for entry in sorted(entries,key=lambda n:(n['created_at'],n['number'])):
        by_code[entry['code']] = entry
    return sorted(by_code.values(),key=lambda n:(n['created_at'],n['number']),reverse=True)


def export(root=ROOT):
    config = json.loads((root/'notes-config.json').read_text(encoding='utf-8'))
    catalog = json.loads((root/'data/catalog.json').read_text(encoding='utf-8'))
    session = requests.Session()
    session.headers['Accept'] = 'application/vnd.github+json'
    if os.environ.get('GH_TOKEN'):
        session.headers['Authorization'] = 'Bearer '+os.environ['GH_TOKEN']
    def collect(creator,label,state,accept):
        items,page=[],1
        while True:
            params = dict(creator=creator,state=state,per_page=100,page=page,sort='created',direction='asc')
            if label:
                params['labels'] = label
            response=session.get(f"https://api.github.com/repos/{config['repository']}/issues",
                params=params,timeout=60)
            response.raise_for_status();issues=response.json()
            if not isinstance(issues,list):raise ValueError('Invalid issues response; preserving previous publication')
            for issue in issues:
                item=accept(issue,config,catalog)
                if item is not None:items.append(item)
            if len(issues)<100:break
            page+=1
        return items
    notes=collect(config['owner_login'],config['label'],'open',accepted_note)
    entries=collect(config['owner_login'],config.get('watchlist_label','investment-watchlist'),'all',accepted_watch)
    for login in config.get('watchlist_contributors', {}):
        entries.extend(collect(login,None,'all',accepted_watch))
    watchlist=canonical_watchlist(entries)
    notes.sort(key=lambda n: (n['created_at'], n['number']), reverse=True)
    payload = dict(config=config, notes=notes, watchlist=watchlist, synced_at=datetime.now(timezone.utc).isoformat(timespec='seconds'))
    (root/'data/notes.json').write_text(json.dumps(payload, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(f'Published {len(notes)} owner-authored notes and {sum(w["state"]=="open" for w in watchlist)} active watchlist stocks', flush=True)


if __name__ == '__main__':
    export()
