"""Server-rendered and static dashboard: no external fonts, scripts or services."""
import csv
import json
import re
from html import escape

from lotto649 import EXPECTED_HITS_PER_DRAW, SINGLE6_WIN_PROBABILITY, TICKET_PRICE, binom_sf

LABELS = {
    'random': '隨機一',
    'hot': '歷史熱門',
    'cold': '歷史冷門',
    'recent': '近期加權',
    'unpopular': '避熱防均分',
    'random2': '隨機二',
    'adaptive': '自動切換',
}
DESCRIPTIONS = {
    'random': '固定種子・均勻隨機對照',
    'hot': '近100期高頻・平手比近期與隨機',
    'cold': '近100期低頻・平手比遺漏與隨機',
    'recent': '近100期指數衰減加權（半衰期15期）',
    'unpopular': '避開生日號集中與規律・降低撞號均分',
    'random2': '固定種子・均勻隨機對照二',
}


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def sanitize_report_text(text):
    """移除本機或容器內部檔案路徑，避免公開頁面暴露主機路徑。"""
    return re.sub(r'(資料(?:來源)?：)[^\r\n；]+?(history\.csv)', r'\1\2', text)


def render(folder, static_mode=False):
    status = read_json(folder / 'status.json', {})
    journal = read_json(folder / 'forward_v2_w100.json', [])
    audit = read_json(folder / 'research_audit.json', [])
    latest = max(journal, key=lambda r: r['based_on']) if journal else {}
    state = status.get('state', 'waiting')
    state_label = {'ok': '更新完成', 'running': '資料更新中', 'error': '更新失敗'}.get(state, '等待首次更新')
    stamp = escape(status.get('finished', status.get('started', '尚未更新')).replace('T', ' ')[:19])
    last_date = '—'
    try:
        with (folder / 'history.csv').open(encoding='utf-8-sig', newline='') as f:
            rows = list(csv.DictReader(f))
        last_date = max(r['開獎日期'] for r in rows)
    except (OSError, ValueError, KeyError):
        pass
    cards = ''
    selected = latest.get('strategy')
    for i, (name, numbers) in enumerate(latest.get('candidates', {}).items(), 1):
        chosen = name == selected
        nums = [int(n) for n in numbers]
        balls = ''.join(f'<span class="ball">{n:02d}</span>' for n in nums)
        odd = sum(n % 2 == 1 for n in nums)
        high = sum(n > 31 for n in nums)
        meta = f'奇偶 {odd}:{len(nums)-odd} · 大號(&gt;31) {high} 個 · 和值 {sum(nums)}'
        cards += f'''<article class="card {'selected' if chosen else ''}"><div class="cardtop"><span class="eyebrow">組合 {i:02d}</span>{'<span class="badge">程式選定</span>' if chosen else f'<span class="muted">單注 · NT${TICKET_PRICE}</span>'}</div><h3>{escape(LABELS.get(name, name))}</h3><p class="muted">{escape(DESCRIPTIONS.get(name, '固定種子・可重現的隨機選號'))}</p><div class="balls">{balls}</div><div class="meta">{meta}</div></article>'''
    if not cards:
        cards = '<article class="card">正在準備第一份六號候選。請稍後重新整理。</article>'
    table = ''
    for name in (*LABELS,):
        vals = [r['winning_tickets'].get(r['selected'] if name == 'adaptive' else name, 0) for r in audit]
        wins = sum(v > 0 for v in vals)
        rate = wins / len(vals) * 100 if vals else 0
        p_value = binom_sf(wins, len(vals), SINGLE6_WIN_PROBABILITY) if vals else 1
        hits_list = [r.get('hits', {}).get(r['selected'] if name == 'adaptive' else name) for r in audit]
        avg_hits = '—' if not hits_list or None in hits_list else f'{sum(hits_list) / len(hits_list):.2f} 球'
        pays = [r.get('fixed_payout', {}).get(r['selected'] if name == 'adaptive' else name) for r in audit]
        paid = '—' if not pays or None in pays else f'{sum(pays) / (len(pays) * TICKET_PRICE):.0%}'
        table += f'<tr><td>{LABELS[name]}</td><td>{wins} / {len(vals)}</td><td><div class="meter"><i style="width:{min(100, rate * 5)}%"></i></div><strong>{rate:.1f}%</strong></td><td>{avg_hits}</td><td>{p_value:.2f}</td><td>{paid}</td></tr>'
    report = folder / 'research_report.txt'
    text = report.read_text(encoding='utf-8-sig') if report.exists() else '尚無報告'
    if static_mode:
        text = sanitize_report_text(text)
    notice = '<div class="notice error" role="alert">更新失敗：下方保留上次成功的結果，請核對截止日期。可在容器日誌查看原因。</div>' if state == 'error' else ''
    if state == 'running':
        notice = '<div class="notice">正在更新資料，下方可能仍是上次結果。稍後請按「重新整理」。</div>'
    report_href = './report.txt' if static_mode else '/report'
    refresh_href = './' if static_mode else '/'
    host_label = 'GitHub Pages · NAS 自動同步' if static_mode else '自架於 NAS'
    return '''<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#102b40"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="大樂透研究室"><title>大樂透研究室 · 六號單注</title><style>
    :root{--bg:#f3f6f8;--ink:#12273b;--muted:#637587;--green:#087c66;--line:#dbe4ea}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 system-ui,-apple-system,'Microsoft JhengHei',sans-serif}header{background:#102b40;color:white}nav{max-width:1180px;margin:auto;padding:20px 28px;display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #ffffff20}.brand{font-size:18px;font-weight:750;letter-spacing:1px}.brand b{display:inline-grid;place-items:center;width:34px;height:34px;background:#b5f2d8;color:#102b40;border-radius:50%;margin-right:10px}a{color:inherit}.navlink{font-size:13px;color:#c4d8e5}.hero{max-width:1180px;margin:auto;padding:44px 28px 54px;display:flex;justify-content:space-between;align-items:center;gap:20px}.eyebrow{font-size:12px;font-weight:700;letter-spacing:1.5px;color:var(--muted)}.hero .eyebrow{color:#9cdbc7}h1{font-size:38px;line-height:1.3;letter-spacing:-1px;margin:12px 0}h2{font-size:23px;margin:0}h3{font-size:22px;margin:12px 0 0}.hero p{color:#bed0dd;margin:8px 0}.heroaside{text-align:right;min-width:190px}.status{display:inline-block;background:#ffffff12;border:1px solid #ffffff30;padding:8px 14px;border-radius:30px;font-size:13px}.status:before{content:'●';color:#a5ebca;margin-right:8px}.refresh{display:inline-block;border:1px solid #ffffff45;border-radius:8px;padding:7px 18px;text-decoration:none;margin-top:12px}main{max-width:1180px;margin:0 auto;padding:0 28px 40px}.stats{display:grid;grid-template-columns:repeat(3,1fr);background:white;border:1px solid var(--line);border-radius:14px;margin-top:-23px;position:relative;box-shadow:0 5px 20px #102b4008}.stat{padding:22px 26px}.stat+.stat{border-left:1px solid var(--line)}.stat strong{display:block;font-size:23px;margin-top:5px}.muted{color:var(--muted);font-size:13px}.sectionhead{display:flex;justify-content:space-between;align-items:end;margin:36px 0 18px;gap:18px}.sectionhead p{margin:4px 0 0;color:var(--muted)}.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px}.card{background:white;border:1px solid var(--line);border-radius:14px;padding:24px}.card.selected{border:2px solid var(--green);padding:23px;background:#fcfffd}.cardtop{display:flex;justify-content:space-between;align-items:center}.badge{background:#dff5eb;color:#096750;padding:4px 10px;border-radius:6px;font-size:12px;font-weight:700}.card p{margin:2px 0 20px}.balls{display:flex;gap:10px;margin-bottom:18px;flex-wrap:wrap}.ball{width:48px;height:48px;display:grid;place-items:center;background:#edf2f6;border:1px solid #dee7ed;border-radius:50%;font-size:20px;font-weight:750;font-variant-numeric:tabular-nums}.selected .ball{background:#0e715f;border-color:#0e715f;color:white}.meta{border-top:1px solid var(--line);padding-top:13px;font-size:12px;color:var(--muted)}details{border-top:1px solid var(--line)}summary{cursor:pointer;padding-top:15px;font-size:13px;font-weight:650}summary:focus-visible,a:focus-visible{outline:3px solid #25a985;outline-offset:4px}.notice{background:#fff7df;border:1px solid #eddba7;padding:14px 18px;border-radius:10px;margin-top:20px}.error{background:#fff0ed;border-color:#f0c3bb}.tablewrap{overflow:auto;background:white;border:1px solid var(--line);border-radius:14px}table{width:100%;border-collapse:collapse;text-align:left;white-space:nowrap}th{padding:14px 22px;background:#eaf0f4;font-size:12px;color:var(--muted)}td{padding:14px 22px;border-top:1px solid #e9eef2;font-size:14px}td:nth-child(3){min-width:160px}.meter{width:100px;display:inline-block;background:#edf1f4;height:6px;border-radius:6px;margin-right:12px;vertical-align:middle;overflow:hidden}.meter i{display:block;background:#198972;height:100%}.footnote{font-size:13px;color:var(--muted);margin:14px 0 26px}.schedule{background:#e5eeed;border-radius:12px;padding:20px 24px;margin-top:28px}.schedule strong{display:block;margin-bottom:5px}.fullreport{margin-top:28px}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:white;padding:20px;border-radius:8px;font:13px/1.8 monospace}footer{color:var(--muted);font-size:12px;padding-top:28px} @media(max-width:700px){nav{padding:16px 18px}.hero{padding:28px 18px 48px;display:block}h1{font-size:29px}.heroaside{text-align:left;margin-top:22px}.refresh{margin-left:10px}.heroaside .muted{margin-top:8px}.stats{grid-template-columns:1fr}.stat{padding:14px 20px;display:flex;align-items:center;justify-content:space-between}.stat+.stat{border-left:0;border-top:1px solid var(--line)}.stat strong{font-size:19px;margin:0}main{padding:0 16px 30px}.grid{grid-template-columns:1fr}.card{padding:20px}.card.selected{padding:19px}.ball{width:40px;height:40px;font-size:17px}.balls{gap:7px}.sectionhead{display:block}.sectionhead .muted{margin-top:8px}td,th{padding:12px 16px}.brand{font-size:16px}}@media(max-width:360px){.ball{width:36px;height:36px}.balls{gap:5px}}
    </style></head><body>''' + f'''
    <header><nav><div class="brand"><b>49</b>大樂透研究室</div><a class="navlink" href="{report_href}">純文字報告 ↗</a></nav><div class="hero"><div><div class="eyebrow">TAIWAN LOTTO · 六號單注版</div><h1>每一期，讓紀錄說話。</h1><p>自動更新開獎資料，持續比較六種六號單注策略。</p></div><div class="heroaside"><div class="status">{state_label}</div><br><a class="refresh" href="{refresh_href}">重新整理 ↻</a><div class="muted" style="color:#b5c9d7;margin-top:10px">最近執行 {stamp}</div></div></div></header>
    <main><div class="stats"><div class="stat"><span class="eyebrow">資料截至</span><strong>{escape(last_date)}</strong></div><div class="stat"><span class="eyebrow">最新開獎期別</span><strong>{escape(str(latest.get('based_on','—')))}</strong></div><div class="stat"><span class="eyebrow">每組六號單注</span><strong>1 注 · NT${TICKET_PRICE}</strong></div></div>{notice}
    <section><div class="sectionhead"><div><h2>下一期六號候選</h2><p>每組為一注六個號碼；所有候選均會留存，供開獎後核對。</p></div><span class="muted">程式選定 ≠ 勝率保證</span></div><div class="grid">{cards}</div></section>
    <section><div class="sectionhead"><div><h2>歷史策略比較</h2><p>逐期回測 · 每種策略每期一注六號，投注成本相同</p></div><span class="muted">共 {len(audit)} 期評估</span></div><div class="tablewrap"><table><thead><tr><th>策略</th><th>中獎期數</th><th>歷史中獎率</th><th>平均命中球數</th><th>對照隨機 p 值</th><th>固定獎金回收</th></tr></thead><tbody>{table}</tbody></table></div><p class="footnote">以上為歷史模擬，並非你的實際投注成績，也不是下一期的中獎機率。單注隨機中獎基準為 {SINGLE6_WIN_PROBABILITY:.1%}（理論平均命中 {EXPECTED_HITS_PER_DRAW:.2f} 球）；p 值越大越像純運氣（未校正多重比較）。固定獎金回收只含伍獎至普獎。目前未證明能提高中獎率。</p></section>
    <div class="schedule"><strong>自動更新時刻 · 台灣時間</strong>週二、五 21:00 更新，21:30、22:00 補查；週三、六 09:00 再次補查。<div class="muted">同一期保留相同候選；NAS 開機且容器運作時自動執行並同步至網頁。重新整理只讀取結果，不會重新選號。</div></div>
    <details class="fullreport"><summary>完整研究報告與事前選號核對</summary><pre>{escape(text)}</pre></details><footer>大樂透研究室 / {host_label} · 資料來源：台灣彩券 · 歷史統計不代表未來表現</footer></main></body></html>'''
