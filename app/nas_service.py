"""NAS 排程與唯讀結果頁，只用 Python 標準函式庫。"""
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from dashboard import render
from github_publish import publish as publish_github

TAIPEI = timezone(timedelta(hours=8))
DATA = Path(os.environ.get('LOTTO_DATA_DIR', '/data'))
APP = Path(__file__).resolve().parent


def slots(now):
    result = []
    for offset in range(8):
        day = now - timedelta(days=offset)
        hours = [(21, 0), (21, 30), (22, 0)] if day.weekday() in (1, 4) else (
            [(9, 0)] if day.weekday() in (2, 5) else [])
        for hour, minute in hours:
            slot = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if slot <= now:
                result.append(slot)
    return sorted(result)


def save_json(name, value):
    target = DATA / name
    tmp = target.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(target)


def update():
    started = datetime.now(TAIPEI).isoformat()
    save_json('status.json', {'state': 'running', 'started': started})
    try:
        proc = subprocess.run([sys.executable, '-u', str(APP / 'lotto649.py'), '--research'],
                              capture_output=True, text=True, encoding='utf-8', timeout=1200)
        (DATA / 'last_run.log').write_text(proc.stdout + '\n' + proc.stderr, encoding='utf-8')
        status = {'state': 'ok' if proc.returncode == 0 else 'error', 'started': started,
                  'finished': datetime.now(TAIPEI).isoformat(), 'exit_code': proc.returncode}
        if proc.returncode:
            status['error'] = proc.stderr[-2000:]
    except (OSError, subprocess.TimeoutExpired) as exc:
        status = {'state': 'error', 'started': started, 'error': str(exc)}
    save_json('status.json', status)
    if status['state'] == 'ok':
        gh_result = publish_github(DATA)
        status['github_pages'] = gh_result
        save_json('status.json', status)
    print(json.dumps(status, ensure_ascii=False), flush=True)
    return status['state'] == 'ok'


def scheduler():
    # 啟動時補抓一次，之後每個時段最多執行一次。單一執行緒避免互相覆寫。
    update()
    state = DATA / 'scheduler.json'
    last_slot = slots(datetime.now(TAIPEI))[-1].isoformat()
    save_json('scheduler.json', {'last_slot': last_slot})
    while True:
        now = datetime.now(TAIPEI)
        due = slots(now)[-1].isoformat()
        if due > last_slot:
            update()
            last_slot = due
            save_json('scheduler.json', {'last_slot': last_slot})
        time.sleep(20)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        route = self.path.split('?', 1)[0]
        if route not in ('/', '/report', '/status'):
            self.send_error(404)
            return
        status = (DATA / 'status.json').read_text(encoding='utf-8') if (DATA / 'status.json').exists() else '尚未執行'
        if route == '/':
            body = render(DATA)
        elif route == '/status':
            body = status
        else:
            report = DATA / 'research_report.txt'
            body = ('大樂透 NAS 自動研究（六號單注版）\n週二、五 21:00 / 21:30 / 22:00；週三、六 09:00 補查（台灣時間）。\n'
                    '每組六號單注50元，可自行挑一組；不是中獎保證。\n'
                    '若執行狀態為 error，以下為之前成功的報告，請核對資料日期。\n'
                    '執行狀態：\n' + status + '\n\n' +
                    (report.read_text(encoding='utf-8-sig') if report.exists() else '首次下載中，請稍後重新整理。'))
        data = body.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8' if route == '/' else 'text/plain; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    DATA.mkdir(parents=True, exist_ok=True)
    # Linux NAS 上避免兩個容器同時寫入同一份紀錄。
    import fcntl
    lock = (DATA / 'service.lock').open('w')
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    threading.Thread(target=scheduler, daemon=True).start()
    print('報告服務：8787；請用瀏覽器開啟 NAS 的IP:8787', flush=True)
    ThreadingHTTPServer(('0.0.0.0', 8787), Handler).serve_forever()


if __name__ == '__main__':
    main()
