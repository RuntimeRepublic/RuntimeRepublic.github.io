"""One-time backfill (RRW-CWC-034): write demo/weeks/2026-48 and 2026-49 JSON from the hand-made pages,
and draft demo/data/people/<key>.yaml from week 2026-49. Run from the repo root:
    python tools/demo_gen/backfill.py
Week 2026-48 comes from git commit 3383e80 (before the dates were moved), with today's Social Security tab
(Red/Blue debate, research list, link anchors) so every week's debate link works."""
import json, re, subprocess, datetime as dt, os, yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def profiles_from(html):
    i = html.find('const PROFILES=') + len('const PROFILES=')
    P, _ = json.JSONDecoder().raw_decode(html[i:])
    return P

def save_week(week, P):
    d = os.path.join(ROOT, 'demo', 'weeks', week)
    os.makedirs(d, exist_ok=True)
    for k, p in P.items():
        with open(os.path.join(d, k + '.json'), 'w', encoding='utf-8') as f:
            json.dump(p, f, ensure_ascii=False, indent=1)
            f.write('\n')

WEEKLY_PROB = {'Online store': 0.6, 'Family restaurant': 0.8, 'Pizza place': 0.8, 'Burger place': 0.8,
               'Chicken place, burger place (3 visits)': 0.9, 'Coffee shop, 2 drinks': 0.8, 'Pharmacy': 0.5,
               'Grandchildren (cash)': 0.7}
MONTHLY = ['Phone plan', 'Electric company', 'Streaming service', 'Car insurance', 'Band instrument rental',
           'AI subscription']
ONCE = ['University', 'USD 266 school fees']

def draft_profile(k, p):
    habits, bills = [], []
    tax_store, tax_amt = None, 0.0
    for l in p['lines']:
        if l['g'] == 'Taxes & Government Fees' and l['c'] == 'Sales tax':
            tax_store, tax_amt = l['desc'], l['a']; continue
    store_total = sum(l['a'] for l in p['lines'] if l['desc'] == tax_store and l['g'] != 'Taxes & Government Fees')
    for l in p['lines']:
        if l['g'] == 'Taxes & Government Fees' and l['c'] == 'Sales tax':
            continue
        if any(l['desc'].startswith(o) for o in ONCE):
            continue  # one-time; belongs to a life card
        d = dt.date.fromisoformat(l['d'])
        item = {'g': l['g'], 'c': l['c'], 'desc': l['desc'], 'acct': l['acct'], 'lab': l['lab'], 'note': l['note']}
        if any(l['desc'].startswith(m) for m in MONTHLY):
            item.update({'day_of_month': d.day, 'amount': l['a']})
            bills.append(item)
        else:
            lo, hi = round(l['a'] * 0.8, 2), round(l['a'] * 1.2, 2)
            if l['lab'] == 'S' and l['g'] in ('Family & Personal', 'Giving'):
                lo = hi = l['a']  # stated, steady amounts
            item.update({'weekday': (d.weekday() + 1) % 7, 'amount': [lo, hi], 'prob': WEEKLY_PROB.get(l['desc'], 1.0)})
            if 'Gas station' in l['desc']:
                item['fuel'] = True
            habits.append(item)
    taxes = {t['tax_type']: t for t in p['taxes']}
    prof = {'key': k, 'label': p['profile']['label'], 'title_name': p['title'].split(' — ')[0]}
    ss = taxes.get('Social Security withheld')
    if ss and ss['amount']:
        stub = dt.date.fromisoformat(re.search(r'\d{4}-\d\d-\d\d', ss['source']).group(0))
        gross = round(float(ss['amount']) / 0.062, 2)
        withheld = sum(float(taxes[t]['amount']) for t in ('Federal income tax withheld', 'Social Security withheld',
                                                        'Medicare withheld', 'Kansas income tax withheld'))
        prof['pay'] = {'schedule': 'biweekly', 'anchor': stub.isoformat(), 'gross': gross,
                       'fed_rate': round(float(taxes['Federal income tax withheld']['amount']) / gross, 5),
                       'ks_rate': round(float(taxes['Kansas income tax withheld']['amount']) / gross, 5),
                       'other_deductions': round(gross - withheld - p['glance']['pay'], 2),
                       'deposit_acct': '0101'}
    if tax_store:
        prof['sales_tax'] = {'store': tax_store, 'rate': round(tax_amt / store_total, 4) if store_total else 0}
    fuel_src = taxes.get('Fuel tax built into the price', {}).get('source', '')
    m = re.search(r'([\d.]+) gal', fuel_src)
    fuel_line = next((l for l in p['lines'] if 'Gas station' in l['desc']), None)
    if m and fuel_line:
        prof['fuel_price'] = round(fuel_line['a'] / float(m.group(1)), 3)
    prof['habits'] = habits
    prof['bills'] = bills
    bal = {b['account_last4']: float(b['current_balance']) for b in p['balances']}
    prof['card_payment_day'] = 25
    prof['weekly_savings'] = 0
    return prof

if __name__ == '__main__':
    cur = open(os.path.join(ROOT, 'demo', 'index.html'), encoding='utf-8').read()
    P49 = profiles_from(cur)
    old = subprocess.run(['git', 'show', '3383e80:demo/index.html'], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    P48 = profiles_from(old)
    for k in P48:
        P48[k]['tabs_html']['ssprop'] = P49[k]['tabs_html']['ssprop']  # keep today's debate and anchors
    save_week('2026-48', P48)
    save_week('2026-49', P49)
    os.makedirs(os.path.join(ROOT, 'demo', 'data', 'people'), exist_ok=True)
    for k, p in P49.items():
        with open(os.path.join(ROOT, 'demo', 'data', 'people', k + '.yaml'), 'w', encoding='utf-8') as f:
            f.write('# Sample person (fictional). Drafted from week 2026-49 by tools/demo_gen/backfill.py; edit freely.\n')
            yaml.safe_dump(draft_profile(k, p), f, sort_keys=False, allow_unicode=True, width=110)
    with open(os.path.join(ROOT, 'demo', 'weeks', 'index.json'), 'w') as f:
        json.dump({'weeks': ['2026-49', '2026-48'], 'people': list(P49.keys())}, f, indent=1)
        f.write('\n')
    print('backfill done')
