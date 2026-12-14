"""使用純 Python 標準庫透過 GitHub Git Data API 原子推送靜態網頁到 GitHub Pages。

不需安裝 git 或 ssh，可在 read-only 的 python:3.12-slim 容器中直接執行。
設定方式（擇一）：
1. 在資料目錄放置 github_publish.json：
   {"enabled": true, "repo": "owner/lotto649-pages", "branch": "main", "token": "github_pat_..."}
2. 或設定環境變數：GITHUB_REPO、GITHUB_TOKEN、GITHUB_BRANCH（預設 main）。
"""
import argparse
import base64
import csv
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dashboard import read_json, render, sanitize_report_text

TAIPEI = timezone(timedelta(hours=8))
GITHUB_API = 'https://api.github.com'


def git_blob_sha(content_bytes):
    """計算與 Git 完全一致的 blob SHA-1，用來比對遠端檔案是否已有變更。"""
    header = f'blob {len(content_bytes)}\0'.encode('ascii')
    return hashlib.sha1(header + content_bytes).hexdigest()


def build_site_files(data_dir):
    """從 data_dir 產出要發佈到 GitHub Pages 的靜態檔案字典（相對路徑 -> UTF-8 bytes）。"""
    data_dir = Path(data_dir)
    html = render(data_dir, static_mode=True)
    report_path = data_dir / 'research_report.txt'
    report_raw = report_path.read_text(encoding='utf-8-sig') if report_path.exists() else '尚無報告\n'
    report_clean = sanitize_report_text(report_raw)

    status = read_json(data_dir / 'status.json', {})
    public_status = {
        k: status[k]
        for k in ('state', 'started', 'finished', 'exit_code')
        if k in status
    }

    files = {
        'docs/.nojekyll': b'',
        'docs/index.html': html.encode('utf-8'),
        'docs/report.txt': report_clean.encode('utf-8'),
        'docs/status.json': (json.dumps(public_status, ensure_ascii=False, indent=2) + '\n').encode('utf-8'),
    }

    # 同步公開的六號事前選號快照與歷史開獎資料（不含任何本機路徑或密鑰）
    for filename in ('forward_v2_w100.json', 'history.csv'):
        src = data_dir / filename
        if src.exists():
            files[f'data/{filename}'] = src.read_bytes()

    return files


def export_site(data_dir, output_root):
    """將靜態網站檔案輸出到本機目錄（供首次建立 Git 專案使用）。"""
    output_root = Path(output_root)
    files = build_site_files(data_dir)
    for rel, content in files.items():
        target = output_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    return list(files.keys())


def load_config(data_dir):
    cfg = read_json(Path(data_dir) / 'github_publish.json', {})
    repo = (cfg.get('repo') or os.environ.get('GITHUB_REPO') or '').strip()
    token = (cfg.get('token') or os.environ.get('GITHUB_TOKEN') or '').strip()
    branch = (cfg.get('branch') or os.environ.get('GITHUB_BRANCH') or 'main').strip()
    enabled = cfg.get('enabled', bool(repo and token))
    return {
        'enabled': bool(enabled and repo and token),
        'repo': repo,
        'branch': branch,
        'token': token,
    }


def _api(method, path, token, payload=None):
    url = f'{GITHUB_API}{path}'
    body = json.dumps(payload).encode('utf-8') if payload is not None else None
    headers = {
        'Accept': 'application/vnd.github+json',
        'Authorization': f'Bearer {token}',
        'User-Agent': 'lotto649-nas-publisher/1.0',
        'X-GitHub-Api-Version': '2022-11-28',
    }
    if body is not None:
        headers['Content-Type'] = 'application/json'
    req = Request(url, data=body, headers=headers, method=method)
    with urlopen(req, timeout=25) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _latest_meta(data_dir):
    journal = read_json(Path(data_dir) / 'forward_v2_w100.json', [])
    issue = max((r['based_on'] for r in journal), default='unknown')
    last_date = ''
    try:
        with (Path(data_dir) / 'history.csv').open(encoding='utf-8-sig', newline='') as f:
            rows = list(csv.DictReader(f))
        last_date = max(r['開獎日期'] for r in rows)
    except (OSError, ValueError, KeyError):
        pass
    return issue, last_date


def publish(data_dir):
    """若已設定 GitHub repo 與 token，將有變更的靜態檔案以單一 commit 推送至 GitHub。"""
    data_dir = Path(data_dir)
    cfg = load_config(data_dir)
    if not cfg['enabled']:
        return {'state': 'disabled', 'message': '未啟用或尚未設定 github_publish.json'}

    repo, branch, token = cfg['repo'], cfg['branch'], cfg['token']
    try:
        files = build_site_files(data_dir)
        ref = _api('GET', f'/repos/{repo}/git/ref/heads/{branch}', token)
        head_sha = ref['object']['sha']
        commit = _api('GET', f'/repos/{repo}/git/commits/{head_sha}', token)
        base_tree_sha = commit['tree']['sha']
        tree = _api('GET', f'/repos/{repo}/git/trees/{base_tree_sha}?recursive=1', token)
        remote_shas = {
            item['path']: item['sha']
            for item in tree.get('tree', [])
            if item.get('type') == 'blob'
        }

        changed = {
            path: content
            for path, content in files.items()
            if remote_shas.get(path) != git_blob_sha(content)
        }
        if not changed:
            return {
                'state': 'unchanged',
                'repo': repo,
                'branch': branch,
                'checked_at': datetime.now(TAIPEI).isoformat(timespec='seconds'),
            }

        tree_entries = []
        for path, content in changed.items():
            blob = _api(
                'POST',
                f'/repos/{repo}/git/blobs',
                token,
                {'content': base64.b64encode(content).decode('ascii'), 'encoding': 'base64'},
            )
            tree_entries.append({
                'path': path,
                'mode': '100644',
                'type': 'blob',
                'sha': blob['sha'],
            })

        new_tree = _api(
            'POST',
            f'/repos/{repo}/git/trees',
            token,
            {'base_tree': base_tree_sha, 'tree': tree_entries},
        )
        issue, last_date = _latest_meta(data_dir)
        stamp = datetime.now(TAIPEI).strftime('%Y-%m-%d %H:%M')
        msg = f'chore: update lotto649 ({issue} / {last_date or stamp})'
        new_commit = _api(
            'POST',
            f'/repos/{repo}/git/commits',
            token,
            {'message': msg, 'tree': new_tree['sha'], 'parents': [head_sha]},
        )
        _api(
            'PATCH',
            f'/repos/{repo}/git/refs/heads/{branch}',
            token,
            {'sha': new_commit['sha'], 'force': False},
        )
        owner, _, name = repo.partition('/')
        pages_url = f'https://{owner}.github.io/{name}/' if name else ''
        return {
            'state': 'published',
            'repo': repo,
            'branch': branch,
            'commit': new_commit['sha'][:7],
            'files': sorted(changed.keys()),
            'url': pages_url,
            'published_at': datetime.now(TAIPEI).isoformat(timespec='seconds'),
        }
    except HTTPError as exc:
        detail = ''
        try:
            detail = exc.read().decode('utf-8', errors='replace')[:300]
        except OSError:
            pass
        return {'state': 'error', 'repo': repo, 'error': f'HTTP {exc.code}: {detail or exc.reason}'}
    except (URLError, OSError, ValueError, KeyError) as exc:
        return {'state': 'error', 'repo': repo, 'error': str(exc)}


def main():
    parser = argparse.ArgumentParser(description='輸出靜態頁面或推送至 GitHub Pages')
    parser.add_argument('--data', default=os.environ.get('LOTTO_DATA_DIR', '/data'), help='資料目錄')
    parser.add_argument('--export-only', help='只輸出靜態檔案到指定目錄，不推送 GitHub')
    args = parser.parse_args()
    if args.export_only:
        written = export_site(args.data, args.export_only)
        print(json.dumps({'exported': written}, ensure_ascii=False, indent=2))
        return
    result = publish(args.data)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
