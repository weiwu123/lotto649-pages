"""台灣大樂透歷史分析（六號單注版）；Python 3，僅使用標準函式庫。"""
import argparse
import csv
import io
import json
import os
import random
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from math import comb, exp, lgamma, log
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = 'https://api.taiwanlottery.com/TLCAPIWeB/Lottery/Lotto649Result'
PICK_COUNT = 6
TICKET_PRICE = 50
TOTAL_DRAWS = comb(49, 6)
EXPECTED_HITS_PER_DRAW = 6 * 6 / 49  # 0.7347
EWMA_HALFLIFE = 15.0
EVAL_LOOKBACK = 50

STRATEGIES = ('random', 'hot', 'cold', 'recent', 'unpopular', 'random2')
ADAPTIVE_POOL = ('random', 'hot', 'cold', 'recent', 'unpopular')
LABELS = {
    'random': '隨機一',
    'hot': '歷史熱門',
    'cold': '歷史冷門',
    'recent': '近期加權',
    'unpopular': '避熱防均分',
    'random2': '隨機二',
}


def data_folder():
    return Path(os.environ.get('LOTTO_DATA_DIR', str(Path(__file__).resolve().parent / 'lotto_data')))


def validate_draw7(numbers):
    if len(numbers) != 7 or len(set(numbers)) != 7 or any(not isinstance(n, int) or n not in range(1, 50) for n in numbers):
        raise ValueError('開獎資料須包含 1–49 之間的七個不重複整數（六個一般號加特別號）')
    return list(numbers)


def validate_pick6(numbers):
    if len(numbers) != 6 or len(set(numbers)) != 6 or any(not isinstance(n, int) or n not in range(1, 50) for n in numbers):
        raise ValueError('選號須為 1–49 之間的六個不重複整數')
    return sorted(numbers)


def fetch_history(months, folder):
    today = datetime.now(timezone(timedelta(hours=8))).date()
    records = {}
    for offset in range(months):
        index = today.year * 12 + today.month - 1 - offset
        year, month = divmod(index, 12)
        label = f'{year:04d}-{month+1:02d}'
        print(f'下載官方開獎資料 {label} ({offset+1}/{months})', flush=True)
        page, fetched, expected = 1, 0, None
        while expected is None or fetched < expected:
            url = API + '?' + urlencode({'month': label, 'pageNum': page, 'pageSize': 50})
            for attempt in range(3):
                try:
                    request = Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json'})
                    with urlopen(request, timeout=25) as response:
                        payload = json.load(response)
                    break
                except (OSError, ValueError):
                    if attempt == 2:
                        raise
                    time.sleep(1 + attempt)
            if payload.get('rtCode') != 0:
                raise ValueError(f'官方 API 回報錯誤：{payload.get("rtMsg")}')
            content = payload['content']
            rows = content['lotto649Res']
            expected = int(content['totalSize'])
            if not rows and fetched < expected:
                raise ValueError(f'{label} 分頁資料不完整')
            for row in rows:
                numbers = [int(x) for x in row['drawNumberSize']]
                validate_draw7(numbers)  # 官方回傳六個一般號＋一個特別號，七球皆須有效且不重複
                day = date.fromisoformat(row['lotteryDate'][:10])
                if day.strftime('%Y-%m') != label or day > today:
                    raise ValueError('API 日期與查詢月份不符')
                issue = str(row['period'])
                if issue in records:
                    raise ValueError('API 回傳重複期別')
                records[issue] = [issue, day.isoformat(), *numbers]
            fetched += len(rows)
            page += 1
            time.sleep(0.15)
    if not records:
        raise ValueError('官方來源沒有可用開獎資料')
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / 'history.csv'
    # 保留下載視窗以前的已驗證歷史，避免月份變動讓回測起點向前滑動。
    if target.exists():
        load(target)
        with target.open(encoding='utf-8-sig', newline='') as handle:
            for row in csv.DictReader(handle):
                issue = row['期別']
                if issue not in records:
                    records[issue] = [issue, row['開獎日期'],
                                      *[int(row[f'獎號{i}']) for i in range(1, 7)], int(row['特別號'])]
    temporary = folder / 'history.tmp'
    with temporary.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow(['期別', '開獎日期', *[f'獎號{i}' for i in range(1, 7)], '特別號'])
        writer.writerows(sorted(records.values(), key=lambda r: (r[1], r[0])))
    load(temporary)
    temporary.replace(target)
    return target


def load(path):
    raw = open(path, 'rb').read()
    for encoding in ('utf-8-sig', 'cp950'):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ValueError('資料必須是 UTF-8 或 Big5 CSV')
    reader = csv.DictReader(io.StringIO(text))
    required = ['期別', '開獎日期'] + [f'獎號{i}' for i in range(1, 7)]
    if not set(required).issubset(reader.fieldnames or []):
        raise ValueError('CSV 必須包含：' + ','.join(required))
    draws, seen = [], set()
    for line, row in enumerate(reader, 2):
        if row.get('遊戲名稱', '大樂透').strip() != '大樂透':
            continue
        try:
            issue = row['期別'].strip()
            if not issue or issue in seen:
                raise ValueError('期別空白或重複')
            parts = row['開獎日期'].strip().replace('/', '-').split('-')
            y, m, d = map(int, parts)
            day = date(y + 1911 if y < 1911 else y, m, d)
            numbers = tuple(int(row[f'獎號{i}']) for i in range(1, 7))
            if len(set(numbers)) != 6 or any(n < 1 or n > 49 for n in numbers):
                raise ValueError('一般獎號須為 1–49 的六個不重複整數')
            special_text = row.get('特別號', '').strip()
            special = int(special_text) if special_text else None
            if special is not None and (special not in range(1, 50) or special in numbers):
                raise ValueError('特別號無效或與一般獎號重複')
            draws.append((day, issue, numbers, special))
            seen.add(issue)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError(f'第 {line} 行：{exc}') from exc
    if not draws:
        raise ValueError('找不到大樂透資料')
    return sorted(draws, key=lambda r: (r[0], r[1]))


def stats(draws):
    counts = Counter(n for _, _, ns, *_ in draws for n in ns)
    gaps = {}
    for n in range(1, 50):
        gaps[n] = next((i for i, (_, _, ns, *_) in enumerate(reversed(draws)) if n in ns), len(draws))
    return counts, gaps


def ewma_scores(draws, halflife=EWMA_HALFLIFE):
    """指數衰減加權熱度：最新一期權重為 1，每往前 halflife 期權重減半。"""
    decay = 0.5 ** (1.0 / halflife)
    scores = {n: 0.0 for n in range(1, 50)}
    for age, (_, _, ns, *_) in enumerate(reversed(draws)):
        weight = decay ** age
        for n in ns:
            scores[n] += weight
    return scores


def sample_unpopular(rng):
    """均勻抽樣並避開常見人工選號（過度集中生日號 1–31、三連號、極端奇偶或等差規律）。
    單注中獎機率與其他任意六號完全相同，僅降低頭獎～肆獎與他人撞號均分的風險。"""
    for _ in range(500):
        nums = sorted(rng.sample(range(1, 50), PICK_COUNT))
        high_count = sum(n > 31 for n in nums)
        odd_count = sum(n % 2 == 1 for n in nums)
        has_triple = any(nums[i] + 1 == nums[i + 1] and nums[i + 1] + 1 == nums[i + 2] for i in range(4))
        decades = len({(n - 1) // 10 for n in nums})
        diffs = len({nums[i + 1] - nums[i] for i in range(5)})
        total = sum(nums)
        if high_count >= 3 and 2 <= odd_count <= 4 and not has_triple and decades >= 3 and diffs > 2 and 135 <= total <= 225:
            return nums
    return sorted(rng.sample(range(1, 50), PICK_COUNT))


def select6(draws):
    """近視窗一般獎號熱門六號：同次數優先近期開出者，再以固定種子隨機打破平手（消除小號偏差）。"""
    counts, gaps = stats(draws)
    tie_rng = random.Random(f'v2:select6:{draws[-1][1]}:{len(draws)}')
    tie_order = {n: tie_rng.random() for n in range(1, 50)}
    return sorted(sorted(range(1, 50), key=lambda n: (-counts[n], gaps[n], tie_order[n]))[:PICK_COUNT])


def candidates(past, window):
    """只接受已開獎資料；固定種子確保同一資料不會反覆抽到滿意才停，且消除同次數偏向小號的偏差。"""
    sliced = past[-window:]
    counts, gaps = stats(sliced)
    ewma = ewma_scores(sliced)
    issue = past[-1][1]
    tie_rng = random.Random(f'v2:tie:{issue}:{window}')
    tie_order = {n: tie_rng.random() for n in range(1, 50)}

    result = {}
    for name in STRATEGIES:
        if name.startswith('random'):
            rng = random.Random(f'v2:{name}:{issue}:{window}')
            result[name] = sorted(rng.sample(range(1, 50), PICK_COUNT))
        elif name == 'unpopular':
            rng = random.Random(f'v2:unpopular:{issue}:{window}')
            result[name] = sample_unpopular(rng)
        elif name == 'hot':
            # 同頻率優先最近剛開出（gap 較小），再以無偏固定隨機順序打破平手
            result[name] = sorted(sorted(range(1, 50), key=lambda n: (-counts[n], gaps[n], tie_order[n]))[:PICK_COUNT])
        elif name == 'cold':
            # 同頻率優先遺漏最久（gap 較大），再以無偏固定隨機順序打破平手
            result[name] = sorted(sorted(range(1, 50), key=lambda n: (counts[n], -gaps[n], tie_order[n]))[:PICK_COUNT])
        elif name == 'recent':
            # 指數衰減加權熱度（半衰期 15 期），消除硬切 20 期的斷層與大量平手
            result[name] = sorted(sorted(range(1, 50), key=lambda n: (-round(ewma[n], 12), gaps[n], tie_order[n]))[:PICK_COUNT])
    return result


def prize_tier(hits, special_hit):
    """台灣大樂透完整獎項判定。"""
    if hits == 6:
        return '頭獎'
    if hits == 5:
        return '貳獎' if special_hit else '參獎'
    if hits == 4:
        return '肆獎' if special_hit else '伍獎'
    if hits == 3:
        return '陸獎' if special_hit else '普獎'
    if hits == 2 and special_hit:
        return '柒獎'
    return None


def is_floating_prize(hits, special_hit):
    return hits >= 5 or (hits == 4 and special_hit)


def fixed_prize(hits, special_hit):
    """固定金額獎項：伍獎2000、陸獎1000、柒獎400、普獎400。
    頭獎～肆獎依銷售額浮動，此處不計；不含春節／端午等加碼。"""
    if hits == 4 and not special_hit:
        return 2000
    if hits == 3:
        return 1000 if special_hit else 400
    if hits == 2 and special_hit:
        return 400
    return 0


def evaluate_ticket(numbers, draw, special):
    """評估單注六號對當期開獎結果的命中數、獎項與固定獎金。"""
    pick = validate_pick6(numbers)
    hits = len(set(pick) & set(draw))
    special_hit = special is not None and special in pick
    tier = prize_tier(hits, special_hit)
    return {
        'hits': hits,
        'special_hit': special_hit,
        'tier': tier,
        'win': int(tier is not None),
        'floating': int(is_floating_prize(hits, special_hit)),
        'fixed_payout': fixed_prize(hits, special_hit),
    }


def winning_tickets(numbers, draw, special):
    """單注六號是否中獎（至少中三個一般號，或中兩個一般號加特別號），回傳 0 或 1。"""
    return evaluate_ticket(numbers, draw, special)['win']


def ticket_fixed_payout(numbers, draw, special):
    return evaluate_ticket(numbers, draw, special)['fixed_payout']


# ---- 精確機率與統計檢定（不依賴 scipy／numpy）-------------------------------
def _single6_win_probability():
    """任一固定六號（單注）單期中獎的精確機率。
    依「六號與一般獎號重疊 k 個、特別號是否落在六號內」分類，直接呼叫 winning_tickets 判定。"""
    pick = list(range(1, 7))
    total = 0.0
    for k in range(7):
        p_overlap = comb(6, k) * comb(43, 6 - k) / TOTAL_DRAWS
        draw = pick[:k] + [20 + i for i in range(6 - k)]
        for special_in_pick in (True, False):
            p_special = (6 - k) / 43 if special_in_pick else 1 - (6 - k) / 43
            if p_special == 0:
                continue
            special = pick[k] if special_in_pick else 40
            if winning_tickets(pick, draw, special):
                total += p_overlap * p_special
    return total


SINGLE6_WIN_PROBABILITY = _single6_win_probability()


def fixed_return_per_ticket():
    """單注（50元）對固定獎項的期望回收金額（精確），與選哪六號無關。"""
    total = 0.0
    for k in range(7):
        p_k = comb(6, k) * comb(43, 6 - k) / TOTAL_DRAWS
        p_special = (6 - k) / 43
        total += p_k * (p_special * fixed_prize(k, True) + (1 - p_special) * fixed_prize(k, False))
    return total


def binom_sf(k, n, p):
    """P(X >= k)，X ~ Binomial(n, p)。"""
    if k <= 0:
        return 1.0
    return min(1.0, sum(comb(n, i) * p**i * (1 - p)**(n - i) for i in range(k, n + 1)))


def _gamma_q(a, x):
    """正規化上不完全 gamma 函數 Q(a, x)。"""
    if x <= 0:
        return 1.0
    prefix = exp(-x + a * log(x) - lgamma(a))
    if x < a + 1:
        term = total = 1.0 / a
        n = a
        for _ in range(2000):
            n += 1
            term *= x / n
            total += term
            if abs(term) < abs(total) * 1e-15:
                break
        return max(0.0, 1.0 - total * prefix)
    tiny = 1e-300
    b = x + 1 - a
    c, d = 1 / tiny, 1 / b
    h = d
    for i in range(1, 2000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-15:
            break
    return min(1.0, prefix * h)


def chi2_sf(x, df):
    return _gamma_q(df / 2, x / 2)


def uniformity_test(draws):
    """49 個號碼出現次數是否偏離均勻。
    六球無放回抽出時，Pearson 統計量期望值是 43 而非 48，
    所以先乘 48/43 再對 df=48 查表，否則 p 值會偏大（過度保守）。"""
    counts, _ = stats(draws)
    expected = 6 * len(draws) / 49
    pearson = sum((counts[n] - expected) ** 2 / expected for n in range(1, 50))
    adjusted = pearson * 48 / 43
    return adjusted, chi2_sf(adjusted, 48)


def choose_strategy(history):
    """依最近 EVAL_LOOKBACK（50）期績效挑選策略：
    先比中獎期數，再比累計命中一般獎號總數（避免單注低中獎率下頻繁 0:0 平手）；
    不追蹤 random2 對照組，完全平手則依 ADAPTIVE_POOL 順序優先 random。"""
    window_hist = history[-EVAL_LOOKBACK:]
    return max(
        ADAPTIVE_POOL,
        key=lambda name: (
            sum(row['win'][name] for row in window_hist),
            sum(row['hits'][name] for row in window_hist),
        ),
    )


def backtest(draws, window):
    """每期只用先前 window 期選六號，避免未來資料洩漏。"""
    hits = Counter()
    for i in range(window, len(draws)):
        pick = select6(draws[i - window:i])
        hits[len(set(pick) & set(draws[i][2]))] += 1
    return hits


def auto_run(args, parser):
    folder = data_folder()
    try:
        if args.csv:
            source = Path(args.csv)
        elif args.offline:
            source = folder / 'history.csv'
            print('離線模式：使用上次成功下載資料，不代表最新結果。')
        else:
            source = fetch_history(args.months, folder)
        draws = load(source)
        if len(draws) < args.window:
            raise ValueError(f'只有 {len(draws)} 期，不足 {args.window} 期；請增加 --months 或降低 --window')
        recent = draws[-args.window:]
        numbers = select6(recent)
        counts, gaps = stats(recent)
        lines = [
            '台灣大樂透：六號單注分析',
            f'產生時間：{datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")}',
            f'資料來源：{source.resolve()}',
            f'來源方式：{"本機CSV／離線快取" if args.csv or args.offline else API}',
            f'共 {len(draws)} 期；{draws[0][0]} 至 {draws[-1][0]}；最新期別 {draws[-1][1]}',
            f'選號依據：最近 {args.window} 期一般獎號頻率最高六號；同次數優先近期開出者，再以固定種子隨機打破平手。',
            '這是固定統計規則，未證明可提高單注中獎率；特別號不列入頻率。',
            '六號單注：' + ' '.join(f'{n:02d}' for n in numbers),
            '號碼／出現次數／出現率／距上次出現期數：',
        ]
        for n in numbers:
            lines.append(f'{n:02d}：{counts[n]} 次，{counts[n]/len(recent):.1%}，{gaps[n]} 期')
        lines.extend([
            f'共 1 注；每注 {TICKET_PRICE} 元，合計 {TICKET_PRICE} 元。',
            f'單注中獎機率（普獎以上）：{SINGLE6_WIN_PROBABILITY:.3%}（約 1/{1/SINGLE6_WIN_PROBABILITY:.1f}）；頭獎機率：1 / {TOTAL_DRAWS:,}。',
        ])
        hits = backtest(draws, args.window)
        total = sum(hits.values())
        if total:
            average = sum(k * v for k, v in hits.items()) / total
            lines.extend([
                f'逐期回測 {total} 期：每期只用之前 {args.window} 期選六號。',
                f'六號命中當期一般獎號個數分布：{dict(sorted(hits.items()))}',
                f'平均命中 {average:.3f} 個；隨機六號理論平均 {EXPECTED_HITS_PER_DRAW:.3f} 個。',
                '此為一般獎號命中數；未計入特別號、浮動獎金或報酬率。',
            ])
        else:
            lines.append('資料僅足選號，沒有剩餘期數可供回測。')
        folder.mkdir(parents=True, exist_ok=True)
        report = folder / 'latest_result.txt'
        report.write_text('\n'.join(lines) + '\n', encoding='utf-8-sig')
        print('\n' + '\n'.join(lines))
        print(f'結果已儲存：{report}')
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(f'自動分析未完成：{exc}。未產生新選號；可重試，或用 --offline 明確使用既有快取。')


def research_run(args, parser):
    folder = data_folder()
    try:
        source = Path(args.csv) if args.csv else (folder / 'history.csv' if args.offline else fetch_history(args.months, folder))
        draws = load(source)
        if len(draws) < args.window + 31:
            raise ValueError(f'研究模式至少需要 {args.window+31} 期資料')
        if any(d[3] is None for d in draws):
            raise ValueError('研究模式需要每期皆包含特別號資料')

        history, audit = [], []
        selected = 'random'
        for i in range(args.window, len(draws)):
            # 先依前期績效決策，再讀取本期結果；每 10 期才允許重新選策略。
            evaluation = i >= args.window + 30
            if evaluation and (i - args.window - 30) % 10 == 0:
                selected = choose_strategy(history)
            picks = candidates(draws[:i], args.window)
            actual_nums, actual_special = draws[i][2], draws[i][3]
            evals = {name: evaluate_ticket(pick, actual_nums, actual_special) for name, pick in picks.items()}
            outcome = {name: ev['win'] for name, ev in evals.items()}
            hit_counts = {name: ev['hits'] for name, ev in evals.items()}
            tiers = {name: ev['tier'] for name, ev in evals.items()}
            floating = {name: ev['floating'] for name, ev in evals.items()}
            payout = {name: ev['fixed_payout'] for name, ev in evals.items()}
            if evaluation:
                audit.append({
                    'issue': draws[i][1],
                    'date': str(draws[i][0]),
                    'selected': selected,
                    'picks': picks,
                    'winning_tickets': outcome,
                    'hits': hit_counts,
                    'prize_tier': tiers,
                    'floating_wins': floating,
                    'actual': list(actual_nums),
                    'special': actual_special,
                    'fixed_payout': payout,
                })
            history.append({'win': outcome, 'hits': hit_counts})

        tested = len(audit)
        lines = [
            '六號單注逐期研究 v2',
            f'本次檢查時間：{datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")}',
            f'資料：{source.resolve()}；共{len(draws)}期，截至{draws[-1][0]}（{draws[-1][1]}）',
            '離線／本機資料模式。' if args.offline or args.csv else f'本次從官方下載：{API}',
            f'先用{args.window}期建立統計，再用30期暖身累積績效，最後{tested}期作逐期評估。',
            f'六組候選只作虛擬比較，正式每期挑一組六號＝1注＝{TICKET_PRICE}元。',
            f'hot：視窗熱門六號（同次數比近期、再以固定隨機破平手）；cold：視窗冷門六號（同次數比遺漏期數、再以固定隨機破平手）；',
            f'recent：視窗指數衰減加權熱度（半衰期{EWMA_HALFLIFE:g}期）；unpopular：避開生日號過度集中與常見規律（降低頭獎～肆獎均分風險）；',
            'random/random2：兩條可重現的均勻隨機對照組。',
            f'每10期依此前最多{EVAL_LOOKBACK}期的「中獎期數（平手比累計命中球數）」重選策略（不追蹤random2對照組，完全平手優先random）。',
            '本期決策完成後，才用本期結果更新下一期可用資料。',
            '以下每列均代表每期買一注（六號），成本相同：',
        ]
        totals = {}
        for name in (*STRATEGIES, 'adaptive'):
            wins_list = [r['winning_tickets'][r['selected'] if name == 'adaptive' else name] for r in audit]
            hits_list = [r['hits'][r['selected'] if name == 'adaptive' else name] for r in audit]
            float_list = [r['floating_wins'][r['selected'] if name == 'adaptive' else name] for r in audit]
            wins = sum(v > 0 for v in wins_list)
            avg_hits = sum(hits_list) / tested
            float_wins = sum(float_list)
            totals[name] = wins
            extra = f'；含浮動大獎{float_wins}期' if float_wins else ''
            lines.append(
                f'{name}：{wins}/{tested}期中獎（{wins/tested:.1%}）；平均命中{avg_hits:.3f}球{extra}；模擬成本{tested*TICKET_PRICE}元'
            )

        # 精確基準：任一固定六號單注在單期中獎的機率是常數，與選號方式無關。
        c = SINGLE6_WIN_PROBABILITY
        comparisons = len(STRATEGIES) + 1
        lines.extend([
            f'精確基準：任一六號單注單期中獎機率 {c:.3%}（約 1/{1/c:.1f}），頭獎機率 1/{TOTAL_DRAWS:,}，與選哪六個號無關；'
            f'{tested} 期期望 {tested*c:.2f} 期（標準差 {(tested*c*(1-c))**0.5:.2f}）；每期理論平均命中 {EXPECTED_HITS_PER_DRAW:.3f} 個一般獎號。',
            f'各策略對照（單尾二項檢定；校正＝×{comparisons} 的 Bonferroni，因為同時比較了 {comparisons} 條）：',
        ])
        for name in (*STRATEGIES, 'adaptive'):
            p_value = binom_sf(totals[name], tested, c)
            lines.append(f'  {name}：{totals[name]}期；p={p_value:.3f}；校正後 p={min(1.0, p_value*comparisons):.3f}')
        lines.append('p 值大＝與純運氣無法區分；random/random2 是對照組，若它們也出現小 p 值，代表這是挑樣本造成的假訊號。')

        per_ticket = fixed_return_per_ticket()
        lines.append(
            f'固定獎金回收（僅伍獎2000／陸獎1000／柒獎400／普獎400；頭獎～肆獎為浮動獎金，未計入）：'
            f'理論每期期望 {per_ticket:.2f} 元／成本 {TICKET_PRICE} 元＝{per_ticket/TICKET_PRICE:.1%}，與選號無關。'
        )
        for name in (*STRATEGIES, 'adaptive'):
            paid = sum(r['fixed_payout'][r['selected'] if name == 'adaptive' else name] for r in audit)
            lines.append(f'  {name}：實際回收 {paid} 元／{tested*TICKET_PRICE} 元（{paid/(tested*TICKET_PRICE):.1%}）')

        statistic, p_uniform = uniformity_test(draws)
        lines.extend([
            f'號碼均勻性檢定（全部 {len(draws)} 期一般獎號）：χ²={statistic:.1f}，df=48，p={p_uniform:.3f}'
            + ('（無證據顯示號碼偏離均勻）' if p_uniform >= 0.05 else '（偏離均勻，建議檢查資料）'),
            '同一資料試很多策略容易碰巧選中贏家。調整規則後須用新的未來資料驗證。',
            '浮動獎金與加碼獎項未計入；官方以銷售額約56%作為獎金，長期期望回收低於100%。',
        ])

        if tested % 10 == 0:
            selected = choose_strategy(history)
        next_picks = candidates(draws, args.window)
        # v2 六號單注事前快照獨立存檔，保留舊版 v1 七號快照不覆蓋。
        journal_path = folder / f'forward_v2_w{args.window}.json'
        journal = json.loads(journal_path.read_text(encoding='utf-8')) if journal_path.exists() else []
        saved = next((r for r in journal if r['based_on'] == draws[-1][1]), None)
        if saved:
            selected, next_picks = saved['strategy'], saved['candidates']

        lines.append(f'下期六組候選（每組六號單注{TICKET_PRICE}元；選購一組即可，策略可能產生相同組合）：')
        for name, nums in next_picks.items():
            lines.append(
                f'{LABELS[name]} ({name})：' + ' '.join(f'{n:02d}' for n in nums)
                + (' ← 程式選定' if name == selected else '')
            )
        lines.extend([
            f'下期暫定策略：{selected}（固定規則挑選，並非保證較佳）。',
            '下期候選六號：' + ' '.join(f'{n:02d}' for n in next_picks[selected]),
        ])

        folder.mkdir(parents=True, exist_ok=True)
        index = {r[1]: i for i, r in enumerate(draws)}
        for snapshot in journal:
            j = index.get(snapshot['based_on'])
            if j is not None and j + 1 < len(draws):
                actual = draws[j + 1]
                ev = evaluate_ticket(snapshot['numbers'], actual[2], actual[3])
                prior = date.fromisoformat(snapshot['created_at'][:10]) < actual[0]
                label = '已保存的事前選號' if prior else '回溯快照（非已驗證事前選號）'
                tier_note = f'（{ev["tier"]}）' if ev['tier'] else ''
                lines.append(
                    f'{label}：截至{snapshot["based_on"]} → {actual[1]}期命中{ev["hits"]}球，中獎{ev["win"]}注{tier_note}。'
                )
                for name, nums in snapshot['candidates'].items():
                    cev = evaluate_ticket(nums, actual[2], actual[3])
                    ctier = f'（{cev["tier"]}）' if cev['tier'] else ''
                    lines.append(f'  {LABELS.get(name, name)}：命中{cev["hits"]}球，中獎{cev["win"]}注{ctier}')

        if not any(r['based_on'] == draws[-1][1] for r in journal):
            journal.append({
                'created_at': datetime.now(timezone(timedelta(hours=8))).isoformat(),
                'based_on': draws[-1][1],
                'strategy': selected,
                'numbers': next_picks[selected],
                'candidates': next_picks,
            })
            temp = journal_path.with_suffix('.tmp')
            temp.write_text(json.dumps(journal, ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(journal_path)

        audit_tmp = folder / 'research_audit.tmp'
        audit_tmp.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
        audit_tmp.replace(folder / 'research_audit.json')

        report_tmp = folder / 'research_report.tmp'
        report_tmp.write_text('\n'.join(lines) + '\n', encoding='utf-8-sig')
        report_tmp.replace(folder / 'research_report.txt')

        print('\n'.join(lines))
        print(f'報告、逐期紀錄與事前選號快照已儲存：{folder}')
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(f'研究未完成：{exc}')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv', nargs='?', help='歷史開獎 CSV')
    parser.add_argument('--window', type=int, default=100, help='統計及回測視窗，預設100期')
    parser.add_argument('--tickets', type=int, default=1, help='舊版相容參數；六號單注固定1注，此參數不影響結果')
    parser.add_argument('--seed', type=int, help='舊版相容參數；目前固定規則不使用外部亂數種子')
    parser.add_argument('--months', type=int, default=24, help='自動下載最近幾個月，預設24，最多34')
    parser.add_argument('--offline', action='store_true', help='明確使用上次下載快取')
    parser.add_argument('--research', action='store_true', help='逐期比較候選策略，固定每期一組六號、50元')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--wheel7', action='store_true', help='舊版相容參數；已改為六號單注')
    group.add_argument('--numbers', type=int, nargs=6, help='指定六個號碼並顯示單注資訊')
    args = parser.parse_args()
    if args.numbers is not None:
        try:
            validate_pick6(args.numbers)
        except ValueError as exc:
            parser.error(str(exc))
    if args.window < 1 or not 1 <= args.tickets <= 100:
        parser.error('window 必須大於零；tickets 必須介於 1–100')
    if not 1 <= args.months <= 34:
        parser.error('months 必須介於 1–34')
    if args.research:
        if args.numbers is not None:
            parser.error('--research 不可與 --numbers 同時使用')
        research_run(args, parser)
        return
    if args.numbers is None:
        auto_run(args, parser)
        return
    nums = validate_pick6(args.numbers)
    odd = sum(n % 2 == 1 for n in nums)
    high = sum(n > 31 for n in nums)
    print('指定六號：' + ' '.join(f'{n:02d}' for n in nums))
    print(f'組合特徵：奇偶 {odd}:{6 - odd}、大號(>31) {high} 個、總和 {sum(nums)}')
    print(f'共 1 注，合計 {TICKET_PRICE} 元。指定號碼模式不下載或分析資料。')


if __name__ == '__main__':
    main()
