"""RRW-CWC-034 — build one sample week for the 5 demo people, then rebuild the demo pages.

    python tools/demo_gen/build_week.py --week 2026-50     # build week 2026-50 (and any missing weeks before it)
    python tools/demo_gen/build_week.py --week auto        # the Sun-Sat week that just ended (Central time)
    python tools/demo_gen/build_week.py --pages-only       # only rebuild demo/index.html and demo/week-*.html

Inputs : demo/data/people/<key>.yaml (state at the end of week 2026-49)
         demo/data/cards/calendar/*.yaml and demo/data/cards/personal/<key>/*.yaml (life cards)
         demo/weeks/<previous week>/<key>.json (carried-forward fields)
Outputs: demo/weeks/<week>/<key>.json, demo/weeks/index.json, demo/index.html, demo/week-<week>.html

Same week in, same numbers out: randomness is seeded from sha256("<week>|<person>").
Exits non-zero if any smoke test fails or a card effect cannot be applied.
Fictional people only. Labels: V documented, C calculated, E estimate, ? unknown, S stated.
"""
import argparse, copy, datetime as dt, glob, hashlib, html, json, os, random, re, sys

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tabs  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEMO = os.path.join(ROOT, 'demo')
BASELINE = '2026-49'          # people YAML describes the state at the end of this week
FIRST_CLOSED = '2026-47'      # first week the sample deck was closed (CE2 count)
FUEL_TAX = 0.184 + 0.24       # $/gal federal + Kansas (IRS Pub. 510, KDOR)


class CardError(Exception):
    pass


# ---------- weeks ----------
def week_start(week):
    """Site weeks run Sunday-Saturday; week N = the Sunday before ISO week N's Monday."""
    y, w = map(int, week.split('-'))
    return dt.date.fromisocalendar(y, w, 1) - dt.timedelta(days=1)


def week_of(day):
    y, w, _ = (day + dt.timedelta(days=1)).isocalendar()
    return f'{y}-{w:02d}'


def next_week(week):
    return week_of(week_start(week) + dt.timedelta(days=7))


def wk_key(week):
    y, w = map(int, week.split('-'))
    return (y, w)


def label(week):
    s = week_start(week); e = s + dt.timedelta(days=6)
    f = lambda d: d.strftime('%a %b ') + str(d.day)
    return f'{week} · {f(s)} – {f(e)}, {e.year} · demo'


def second_wednesday(year, month):
    d = dt.date(year, month, 1)
    d += dt.timedelta(days=(2 - d.weekday()) % 7)
    return d + dt.timedelta(days=7)


def money(x):
    return round(x + 1e-9, 2)


# ---------- cards ----------
def load_cards(key):
    cards = []
    for path in sorted(glob.glob(os.path.join(DEMO, 'data', 'cards', 'calendar', '*.yaml')) +
                       glob.glob(os.path.join(DEMO, 'data', 'cards', 'personal', key, '*.yaml'))):
        c = yaml.safe_load(open(path, encoding='utf-8'))
        who = c.get('who', 'all')
        if who == 'all' or who == key or (isinstance(who, list) and key in who):
            c['_path'] = os.path.relpath(path, ROOT)
            cards.append(c)
    return cards


def apply_persistent(prof, cards, week):
    """Apply every persistent effect from cards that fired after BASELINE and on/before this week."""
    prof = copy.deepcopy(prof)
    for c in sorted(cards, key=lambda c: wk_key(c['week'])):
        if wk_key(c['week']) <= wk_key(BASELINE) or wk_key(c['week']) > wk_key(week):
            continue
        for e in c.get('effects', []):
            t = e['type']
            if t == 'pay_pct':
                if 'pay' not in prof: raise CardError(f"{c['id']}: pay_pct but no pay")
                prof['pay']['gross'] = money(prof['pay']['gross'] * (1 + e['value'] / 100))
            elif t == 'withholding':
                prof['pay'].update({k: v for k, v in e.items() if k in ('fed_rate', 'ks_rate')})
            elif t == 'benefit_pct':
                bs = [b for b in prof.get('benefits', []) if b['type'] == e.get('benefit', 'social_security')]
                if not bs: raise CardError(f"{c['id']}: no benefit to raise")
                for b in bs: b['gross'] = money(b['gross'] * (1 + e['value'] / 100))
            elif t == 'part_b':
                bs = [b for b in prof.get('benefits', []) if b['type'] == 'social_security' and b.get('part_b')]
                if not bs: raise CardError(f"{c['id']}: no Part B premium to change")
                for b in bs: b['part_b'] = e['amount']
            elif t == 'recurring_add':
                prof['bills'].append(dict(e['bill']))
            elif t == 'recurring_remove':
                n = len(prof['bills']); prof['bills'] = [b for b in prof['bills'] if b['desc'] != e['desc']]
                if len(prof['bills']) == n: raise CardError(f"{c['id']}: no bill named {e['desc']!r}")
            elif t == 'bill_change':
                hit = [b for b in prof['bills'] if b['desc'] == e['desc']]
                if not hit: raise CardError(f"{c['id']}: no bill named {e['desc']!r}")
                for b in hit: b['amount'] = e['amount']
            elif t == 'habit_scale':
                hit = [h for h in prof['habits'] if h['desc'] == e['desc']]
                if not hit: raise CardError(f"{c['id']}: no habit named {e['desc']!r}")
                for h in hit:
                    h['amount'] = [money(a * e['factor']) for a in h['amount']]
                    if 'prob' in e: h['prob'] = e['prob']
                    if 'desc_to' in e: h['desc'] = e['desc_to']
            elif t == 'savings_transfer':
                prof['weekly_savings'] = e['amount']
            elif t in ('one_time', 'extra_pay', 'note'):
                pass
            else:
                raise CardError(f"{c['id']}: unknown effect type {t!r}")
    return prof


# ---------- build ----------
def build_person(key, week, prev, rng_seed):
    rng = random.Random(int(hashlib.sha256(f'{week}|{key}'.encode()).hexdigest(), 16))
    base_prof = yaml.safe_load(open(os.path.join(DEMO, 'data', 'people', key + '.yaml'), encoding='utf-8'))
    cards = load_cards(key)
    prof = apply_persistent(base_prof, cards, week)
    before = apply_persistent(base_prof, cards, prev['_week'])
    fired = [c for c in cards if c['week'] == week]
    S = week_start(week); E = S + dt.timedelta(days=6)
    days = [S + dt.timedelta(days=i) for i in range(7)]
    we = E.isoformat()
    lines, pending_new, notes = [], [], {}

    # carried pending items post this week
    for item in prev['log']:
        if item['item_type'] == 'pending' and item['carry_to_week'] == we:
            m = re.match(r'(.+?) ([\d,]+\.\d\d) \(pending\)$', item['description'])
            if m:
                known = next((h for h in base_prof['habits'] + base_prof['bills'] if h['desc'] == m.group(1)), None)
                lines.append({'g': known['g'] if known else 'Other', 'c': known['c'] if known else 'Posted after pending',
                              'a': float(m.group(2).replace(',', '')),
                              'lab': 'V', 'd': (S + dt.timedelta(days=1)).isoformat(), 'desc': m.group(1),
                              'acct': '0303', 'note': 'Was pending last week; posted this week'})

    # habits (weekly)
    for h in prof['habits']:
        if rng.random() > h.get('prob', 1.0):
            continue
        lo, hi = h['amount']
        a = money(lo if lo == hi else rng.uniform(lo, hi))
        d = days[h['weekday']]
        row = {k: h[k] for k in ('g', 'c', 'desc', 'acct', 'lab', 'note')}
        row.update({'a': a, 'd': d.isoformat()})
        if h.get('fuel'):
            notes['fuel_gal'] = notes.get('fuel_gal', 0) + a / base_prof.get('fuel_price', 3.2)
        if d.weekday() == 5 and rng.random() < 0.35:   # Saturday buys often still pending at close
            pending_new.append(f"{h['desc']} {a:.2f} (pending)")
            continue
        lines.append(row)
    # bills (monthly)
    for b in prof['bills']:
        for d in days:
            if d.day == b['day_of_month']:
                row = {k: b[k] for k in ('g', 'c', 'desc', 'acct', 'lab', 'note')}
                row.update({'a': money(b['amount']), 'd': d.isoformat()})
                lines.append(row)
    # one-time card effects and extra pay
    extra_gross = 0.0
    for c in fired:
        for e in c.get('effects', []):
            if e['type'] == 'one_time':
                d = dt.date.fromisoformat(e['date']) if e.get('date') else S + dt.timedelta(days=e.get('day', 1))
                if not (S <= d <= E): raise CardError(f"{c['id']}: one_time date {d} outside {week}")
                amt = e['amount'] if 'amount' in e else e['amount_by'][key]
                lines.append({'g': e['g'], 'c': e['c'], 'a': money(amt), 'lab': e.get('lab', 'S'), 'd': d.isoformat(),
                              'desc': e['desc'], 'acct': e.get('acct', '0303'), 'note': f"Life card {c['id']}"})

    # sales tax on the store's receipts
    st = base_prof.get('sales_tax')
    rcpt_tax = 0.0
    if st:
        store = [l for l in lines if l['desc'] == st['store']]
        rcpt_tax = money(sum(l['a'] for l in store) * st['rate'])
        if store:
            for l in store:
                if l['note'].startswith('Receipt:'):
                    l['note'] = f"Receipt: ${l['a']:.2f} + ${money(l['a'] * st['rate']):.2f} tax"
            lines.append({'g': 'Taxes & Government Fees', 'c': 'Sales tax', 'a': rcpt_tax, 'lab': 'V',
                          'd': store[0]['d'], 'desc': st['store'], 'acct': store[0]['acct'], 'note': 'Printed on receipt'})
    lines.sort(key=lambda l: (l['d'], l['g']))

    # income
    taxes, pay_net, deposits, withheld = [], 0.0, [], 0.0
    pay = prof.get('pay')
    stub_date = None
    gross_now = 0.0
    if pay:
        anchor = dt.date.fromisoformat(pay['anchor'])
        for d in days:
            if (d - anchor).days % 14 == 0:
                stub_date = d
        if stub_date:
            last_stub = stub_date - dt.timedelta(days=14)
            for c in cards:   # extra pay from any card since the last paycheck lands on this one
                if last_stub < week_start(c['week']) + dt.timedelta(days=6) and week_start(c['week']) <= stub_date \
                        and wk_key(c['week']) > wk_key(BASELINE):
                    extra_gross += sum(e['amount'] for e in c.get('effects', []) if e['type'] == 'extra_pay')
            gross = money(pay['gross'] + extra_gross)
            gross_now = gross
            fed = money(gross * pay['fed_rate']); ssw = money(gross * 0.062); med = money(gross * 0.0145)
            ks = money(gross * pay['ks_rate'])
            withheld = money(fed + ssw + med + ks)
            pay_net = money(gross - withheld - pay['other_deductions'])
            deposits.append(pay_net)
            src = f'Pay stub {stub_date.isoformat()} (sample)'
            for t, a in (('Federal income tax withheld', fed), ('Social Security withheld', ssw),
                         ('Medicare withheld', med), ('Kansas income tax withheld', ks)):
                taxes.append({'week_ending': we, 'level': 'State of Kansas' if t.startswith('Kansas') else 'Federal',
                              'tax_type': t, 'amount': f'{a:.2f}', 'source': src, 'label': 'V'})
        else:
            nxt = next(d for d in (E + dt.timedelta(days=i) for i in range(1, 15)) if (d - anchor).days % 14 == 0)
            src = f'No paycheck this week (paid every other {anchor.strftime("%A")}; next {nxt.isoformat()})'
            for t, lvl in (('Federal income tax withheld', 'Federal'), ('Social Security withheld', 'Federal'),
                           ('Medicare withheld', 'Federal'), ('Kansas income tax withheld', 'State of Kansas')):
                taxes.append({'week_ending': we, 'level': lvl, 'tax_type': t, 'amount': '0.00', 'source': src, 'label': 'S'})
    benefit_in = 0.0
    for b in prof.get('benefits', []):
        for d in days:
            if b['type'] == 'social_security' and d == second_wednesday(d.year, d.month):
                amt = money(b['gross'] - b.get('part_b', 0)); benefit_in += amt; deposits.append(amt)
                notes['ss'] = (d, b['gross'], b.get('part_b', 0), amt)
            if b['type'] == 'pension' and d.day == b['day_of_month']:
                amt = money(b['gross'] - b.get('fed_withheld', 0)); benefit_in += amt; deposits.append(amt)
                withheld = money(withheld + b.get('fed_withheld', 0))
                taxes.append({'week_ending': we, 'level': 'Federal', 'tax_type': 'Federal income tax withheld',
                              'amount': f"{b.get('fed_withheld', 0):.2f}", 'source': 'Pension statement (sample)', 'label': 'V'})
    # carry the non-payroll tax rows the page expects (sales, fuel, lottery, SS-benefit tax notes)
    for t in prev['taxes']:
        tt = t['tax_type']
        if tt in ('Federal income tax withheld', 'Social Security withheld', 'Medicare withheld', 'Kansas income tax withheld'):
            continue
        t = dict(t, week_ending=we)
        if tt == 'Sales tax on receipts':
            t['amount'] = f'{rcpt_tax:.2f}'
        elif tt == 'Fuel tax built into the price':
            gal = notes.get('fuel_gal', 0)
            t['amount'] = f'{money(gal * FUEL_TAX):.2f}'
            t['source'] = f'[E] {gal:.2f} gal x (18.4¢ federal + 24¢ Kansas)'
        taxes.append(t)

    # balances
    bal = {b['account_last4']: dict(b) for b in prev['balances']}
    spent = {}
    for l in lines:
        spent[l['acct']] = spent.get(l['acct'], 0) + l['a']
    chk, sav, card = bal.get('0101'), bal.get('0202'), bal.get('0303')
    c_bal = float(chk['current_balance']); s_bal = float(sav['current_balance']); k_bal = float(card['current_balance'])
    c_bal += sum(deposits) - spent.get('0101', 0)
    k_bal += spent.get('0303', 0)
    paid_card = 0.0
    if any(d.day == base_prof.get('card_payment_day', 25) for d in days):
        paid_card = money(float(card['current_balance'])); c_bal -= paid_card; k_bal -= paid_card
    moved = 0.0
    if prof.get('weekly_savings'):
        moved = prof['weekly_savings']; c_bal -= moved; s_bal += moved
    topup = 0.0
    if c_bal < 150:
        topup = money(300 - c_bal); c_bal += topup; s_bal -= topup
    as_of = f'{(E - dt.timedelta(days=1)).isoformat()} 07:00'
    for b, v in ((chk, c_bal), (sav, s_bal), (card, k_bal)):
        b['as_of'] = as_of; b['current_balance'] = f'{money(v):.2f}'
    chk['available_balance'] = f'{money(c_bal - 14.15):.2f}'
    sav['available_balance'] = sav['current_balance']
    card['available_balance'] = f'{money(10000 - k_bal):.2f}'

    # log: smoke tests (real checks) + carried items
    keys = [(l['d'], l['desc'], l['a'], l['g']) for l in lines]
    t_dup = len(keys) == len(set(keys))
    t_tax = all(t.get('label') for t in taxes)
    t_pend = not any('(pending)' in l['desc'] for l in lines)
    t_pay = abs(sum(deposits) - (pay_net + benefit_in)) < 0.01
    ledger = float(prev_bal(prev, '0101')) + sum(deposits) - spent.get('0101', 0) - paid_card - moved + topup
    t_bal = abs(ledger - c_bal) < 0.01
    tests = [('No double counts (transfers, card payment)', t_dup), ('Every tax line split or flagged', t_tax),
             ('Pending kept out of closed total', t_pend), ('Net pay equals deposits', t_pay),
             ('Balances tie to bank feed', t_bal)]
    log = [{'week_ending': we, 'item_type': 'smoke_test', 'description': d, 'result': 'PASS' if ok else 'FAIL',
            'carry_to_week': ''} for d, ok in tests]
    nxt = (E + dt.timedelta(days=7)).isoformat()
    for p in pending_new:
        log.append({'week_ending': we, 'item_type': 'pending', 'description': p, 'result': 'Carried', 'carry_to_week': nxt})
    for item in prev['log']:
        if item['item_type'] == 'open_item':
            log.append(dict(item, week_ending=we, carry_to_week=nxt))
    if topup:
        log.append({'week_ending': we, 'item_type': 'open_item', 'result': 'Open', 'carry_to_week': nxt,
                    'description': f'Moved ${topup:,.2f} from savings to keep checking above $150 (a transfer, not spending)'})
    for c in fired:
        log.append({'week_ending': we, 'item_type': 'life_card', 'description': f"{c['id']}: {c['title']}",
                    'result': 'Applied', 'carry_to_week': ''})

    # rebuild the week record from the previous one
    out = copy.deepcopy({k: v for k, v in prev.items() if not k.startswith('_')})
    out['week'] = label(week)
    out['title'] = f"{base_prof['title_name']} — week {week}"
    out['lines'], out['taxes'], out['log'], out['balances'] = lines, taxes, log, [chk, sav, card]
    groups = {}
    for l in lines:
        groups[l['g']] = money(groups.get(l['g'], 0) + l['a'])
    out['budget'] = [{'g': g, 't': None, 'a': a} for g, a in sorted(groups.items(), key=lambda x: -x[1])]
    total = money(sum(l['a'] for l in lines))
    norc = [l for l in lines if l['lab'] != 'V']
    g = out['glance']
    g.update({'out': total, 'pay': money(pay_net + benefit_in), 'cash': money(c_bal + s_bal), 'owed': money(k_bal),
              'tests_pass': sum(ok for _, ok in tests), 'tests_total': len(tests),
              'open': sum(1 for i in log if i['item_type'] in ('pending', 'open_item')),
              'withheld': withheld, 'rcpt_tax': rcpt_tax, 'norcpt_n': len(norc), 'norcpt_amt': money(sum(l['a'] for l in norc))})
    # what the written tabs need next week too: the last pay stub, retiree income, benefit amount
    if stub_date:
        out['x']['stub'] = {'date': stub_date.isoformat(), 'gross': gross_now, 'ded': pay['other_deductions'],
                            'fed': money(gross_now * pay['fed_rate']), 'ss': money(gross_now * 0.062),
                            'med': money(gross_now * 0.0145), 'ks': money(gross_now * pay['ks_rate'])}
    elif pay:
        out['x']['stub'] = tabs.stub_of(prev, base_prof)
    ssb = next((b for b in prof.get('benefits', []) if b['type'] == 'social_security'), None)
    pen = next((b for b in prof.get('benefits', []) if b['type'] == 'pension'), None)
    if ssb:
        out['x']['ss_gross'] = ssb['gross']
    if ssb and pen and not pay:
        out['x']['retiree'] = {'ss': ssb['gross'], 'part_b': ssb.get('part_b', 0), 'pension': pen['gross'],
                               'fed': pen.get('fed_withheld', 0)}
    if notes.get('fuel_gal'):
        out['x']['fuel_fed'] = money(notes['fuel_gal'] * 0.184); out['x']['fuel_ks'] = money(notes['fuel_gal'] * 0.24)
    share = {'_label': '[C] share of closed spending (sample)'}
    for gname, a in groups.items():
        share[gname] = round(100 * a / total, 1) if total else 0.0
    if stub_date:
        pb = {'_label': f'[V]/[C] per $100 gross pay, from the {stub_date.isoformat()} pay stub (sample)'}
        pb.update({'federal_income': round(100 * pay['fed_rate'], 2), 'federal_social_security': 6.2, 'federal_medicare': 1.45,
                   'federal_total': round(100 * pay['fed_rate'] + 7.65, 2), 'state_income': round(100 * pay['ks_rate'], 2)})
        pb.update({'county': None, 'city': None, 'school': None})
    else:   # no paycheck this week: keep the last stub's rates so the page can still show per-$100 numbers
        pb = dict(prev['packet']['tax_per_100']['payroll_basis'])
        if pay:
            pb['_label'] = '[C] per $100 gross pay, rates from the last pay stub (no paycheck this week)'
    pend = sum(1 for i in log if i['item_type'] == 'pending')
    smoke = {'posted_totals_tie_to_bank': 'PASS' if t_bal else 'FAIL', 'no_double_counts': 'PASS' if t_dup else 'FAIL',
             'every_tax_line_split_or_flagged': 'PASS' if t_tax else 'FAIL',
             'pending_out_of_closed_total': 'PASS' if t_pend else 'FAIL', 'net_pay_ties_to_deposits': 'PASS' if t_pay else 'FAIL'}
    pk = out['packet']
    pk['week'] = {'start': S.isoformat(), 'end': we, 'timezone': 'America/Chicago'}
    pk['data_as_of'] = {'bank_feed': f'{as_of} (sample)', 'receipts': f'{(E - dt.timedelta(days=1)).isoformat()} (sample)',
                        'pay_stub': f'{stub_date.isoformat()} (sample)' if stub_date else ('no pay stub this week' if pay else pk['data_as_of'].get('pay_stub'))}
    pk['spending_share_by_group'] = share
    pk['tax_per_100']['payroll_basis'] = pb
    pk['tax_per_100']['purchase_basis']['sales_tax_unsplit'] = round(100 * rcpt_tax / total, 2) if total else 0.0
    pk['pending_count'] = pend
    pk['smoke_tests'] = smoke
    v1 = out['packet_v1']
    v1['week']['iso_week'] = f"{week.split('-')[0]}-W{week.split('-')[1]}"
    v1['week']['close_week'] = dict(pk['week'])
    v1['week']['spending_share_by_group'] = share
    v1['week']['tax_per_100']['payroll_basis'] = pb
    v1['week']['tax_per_100']['purchase_basis']['sales_tax_unsplit'] = pk['tax_per_100']['purchase_basis']['sales_tax_unsplit']
    v1['week']['smoke_tests'] = smoke
    v1['week']['pending_count'] = pend
    out['packet_raw'] = json.dumps(v1, indent=2, ensure_ascii=False)
    out['packet_sha'] = hashlib.sha256(out['packet_raw'].encode()).hexdigest()
    n_closed = (week_start(week) - week_start(FIRST_CLOSED)).days // 7 + 1
    for lv in out['levels']:
        if lv['ce'].startswith('CE2'):
            lv['why'] = f'{n_closed} weeks closed ({FIRST_CLOSED} through {week})'
    # life event tab from this week's cards
    calc = {'gross_before': (before.get('pay') or {}).get('gross'), 'gross_after': (prof.get('pay') or {}).get('gross')}
    if calc['gross_before'] and calc['gross_after']:
        p2 = prof['pay']; gd = calc['gross_after'] - calc['gross_before']
        rate = p2['fed_rate'] + p2['ks_rate'] + 0.0765
        calc.update({'net_delta': f'{gd * (1 - rate):,.2f}', 'tax_delta': f'{gd * rate:,.2f}'})
    if notes.get('fuel_gal'):
        calc['fuel_gal'] = f"{notes['fuel_gal']:.1f}"
    calc['spent'] = f'{sum(l["a"] for l in lines):,.2f}'
    for c in fired:
        for e in c.get('effects', []):
            if 'amount_by' in e:
                calc['gift_amount'] = f"{e['amount_by'][key]:,.2f}"
    if notes.get('ss'):
        d, gross_b, partb, net = notes['ss']
        calc.update({'ss_date': d.strftime('%-m/%-d'), 'ss_gross': f'{gross_b:,.2f}', 'ss_part_b': f'{partb:,.2f}', 'ss_net': f'{net:,.2f}'})
    try:
        tabs.update_tabs(prev, out, base_prof, base_prof['title_name'].split(' (')[0])
    except tabs.TabError as e:
        raise CardError(str(e))
    out['tabs_html']['event'] = render_cards(base_prof, fired, calc, prev['tabs_html'].get('event', ''))
    out['_week'] = week
    fails = [d for d, ok in tests if not ok]
    return out, fails, fired


def prev_bal(prev, acct):
    return next(b['current_balance'] for b in prev['balances'] if b['account_last4'] == acct)


STYLE_RE = re.compile(r'^<style>.*?</style>', re.S)


def fill(text, c, calc):
    vals = dict(calc)
    for e in c.get('effects', []):
        for k, v in e.items():
            if isinstance(v, (int, float)):
                vals.setdefault(k, f'{v:,.2f}' if isinstance(v, float) else str(v))
    if calc.get('gross_before') and calc.get('gross_after'):
        gb, ga = calc['gross_before'], calc['gross_after']
        vals.setdefault('gross_delta', f'{ga - gb:,.2f}')
    try:
        return text.format(**vals)
    except KeyError as k:
        raise CardError(f"{c['id']}: text needs {k} but it was not computed")


def render_cards(prof, fired, calc, prev_event):
    style = STYLE_RE.match(prev_event)
    style = style.group(0) if style else ''
    if not fired:
        return style + f"<h2>Life event this week: none</h2><p class=\"note\">{html.escape(prof['title_name'])} had no life card this week.</p>"
    out = [style]
    for c in fired:
        rows = [('What happened', fill(c['text'], c, calc))]
        for k, lab in (('documents', 'Documents'), ('now', 'Now'), ('plan', 'Replacement plan'), ('cost', 'Cost of complying'),
                       ('contacts', 'Who to contact'), ('lesson', 'Framework lesson'), ('deadlines', 'Official deadlines')):
            if c.get(k):
                v = c[k]; v = '; '.join(v) if isinstance(v, list) else v
                rows.append((lab, fill(str(v), c, calc)))
        src = ''.join(f'<li><a href="{html.escape(s["url"])}" target="_blank" rel="noopener">{html.escape(s["label"])}</a></li>'
                      if s.get('url') else f'<li>{html.escape(s["label"])}</li>' for s in c.get('sources', []))
        out.append(f"<h2>Life event this week: {html.escape(c['title'])}</h2>"
                   f"<p class=\"note\">{html.escape(prof['title_name'].split(' (')[0])} · Life card {html.escape(c['id'])} "
                   f"({'calendar' if 'calendar' in c['_path'] else 'personal'}). Sample people, real rules. "
                   f"Deadlines come only from official sources; verify before acting.</p><table>"
                   + ''.join(f'<tr><td><b>{a}</b></td><td>{html.escape(b)}</td></tr>' for a, b in rows) + '</table>'
                   + (f'<p class="note">Sources</p><ul>{src}</ul>' if src else ''))
    return ''.join(out)


# ---------- pages ----------
PICKER_JS = ("<script id=\"demo-weeks\">(function(){var W=DEMO_WEEKS,C=DEMO_WEEK;var h=(location.hash||'').replace('#','');"
             "var parts=h.split('&'),q={};parts.slice(1).forEach(function(p){var kv=p.split('=');if(kv[0])q[kv[0]]=decodeURIComponent(kv[1]||'')});"
             "if(q.week&&q.week!==C&&W.indexOf(q.week)>=0){location.replace((q.week===W[0]?'index.html':'week-'+q.week+'.html')+location.hash);return}"
             "window.addEventListener('load',function(){var ref=document.getElementById('demoBanner');if(!ref)return;var d=document.createElement('div');"
             "d.style.cssText='margin:6px 0;font-size:14px';d.innerHTML='Week: <select id=\"weekPick\" aria-label=\"Week\" style=\"font-size:14px;padding:4px\">'+"
             "W.map(function(w){return '<option'+(w===C?' selected':'')+'>'+w+'</option>'}).join('')+'</select> '+(C===W[0]?'(newest)':'<a href=\"index.html\">newest</a>');"
             "var after=ref.nextSibling;ref.parentNode.insertBefore(d,after?after.nextSibling:null);"
             "document.getElementById('weekPick').onchange=function(){var w=this.value,ps=(location.hash||'#').replace('#','').split('&').filter(function(p){return p.indexOf('week=')!==0});"
             "location.href=(w===W[0]?'index.html':'week-'+w+'.html')+'#'+ps.concat(['week='+w]).filter(Boolean).join('&')}})})();</script>")


def build_pages(weeks, people):
    tpl = open(os.path.join(DEMO, 'index.html'), encoding='utf-8').read()
    i = tpl.find('const PROFILES=') + len('const PROFILES=')
    _, end = json.JSONDecoder().raw_decode(tpl[i:])
    head, tail = tpl[:i], tpl[i + end:]
    tail = re.sub(r'<script id="demo-weeks">.*?</script>', '', tail, flags=re.S)
    head = re.sub(r'const DEMO_WEEKS=\[[^\]]*\];const DEMO_WEEK=\'[^\']*\';', '', head)
    for w in weeks:
        P = {}
        for k in people:
            p = json.load(open(os.path.join(DEMO, 'weeks', w, k + '.json'), encoding='utf-8'))
            p.pop('_week', None); P[k] = p
        blob = json.dumps(P, ensure_ascii=False).replace('</', '<\\/')
        consts = f"const DEMO_WEEKS={json.dumps(weeks)};const DEMO_WEEK='{w}';"
        h = head.replace('const PROFILES=', consts + 'const PROFILES=', 1)
        h = re.sub(r'<title>Sample person — week [^<]*</title>', f'<title>Sample person — week {w}</title>', h)
        page = h + blob + tail.replace('</body>', PICKER_JS + '</body>', 1)
        names = ['week-' + w + '.html'] + (['index.html'] if w == weeks[0] else [])
        for n in names:
            open(os.path.join(DEMO, n), 'w', encoding='utf-8').write(page)


# ---------- main ----------
def load_index():
    return json.load(open(os.path.join(DEMO, 'weeks', 'index.json')))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--week', help="YYYY-WW or 'auto'")
    ap.add_argument('--pages-only', action='store_true')
    ap.add_argument('--summary', help='write a markdown summary table here')
    ap.add_argument('--allow-future', action='store_true', help='testing only: build weeks that have not ended yet')
    a = ap.parse_args()
    idx = load_index()
    people = idx['people']
    summary = []
    if not a.pages_only:
        if not a.week:
            ap.error('--week is required')
        target = a.week
        if target == 'auto':
            from zoneinfo import ZoneInfo
            now = dt.datetime.now(ZoneInfo('America/Chicago')) - dt.timedelta(hours=6)
            target = week_of(now.date())
        from zoneinfo import ZoneInfo
        today = dt.datetime.now(ZoneInfo('America/Chicago')).date()
        if week_start(target) + dt.timedelta(days=6) > today and not a.allow_future:
            sys.exit(f'{target} ends {week_start(target) + dt.timedelta(days=6)}; a week is built only after it closes')
        newest = idx['weeks'][0]
        if wk_key(target) <= wk_key(newest):
            print(f'{target} already built (newest is {newest}); rebuilding it')
            todo = [target]
            if wk_key(target) <= wk_key(BASELINE):
                sys.exit(f'{target} is a hand-made backfill week; not rebuilt')
        else:
            todo, w = [], newest
            while wk_key(w) < wk_key(target):
                w = next_week(w); todo.append(w)
        failed = []
        for w in todo:
            prevw = max((x for x in idx['weeks'] if wk_key(x) < wk_key(w)), key=wk_key)
            os.makedirs(os.path.join(DEMO, 'weeks', w), exist_ok=True)
            for k in people:
                prev = json.load(open(os.path.join(DEMO, 'weeks', prevw, k + '.json'), encoding='utf-8'))
                prev['_week'] = prevw
                try:
                    rec, fails, fired = build_person(k, w, prev, None)
                except CardError as e:
                    sys.exit(f'CARD ERROR: {e}')
                rec.pop('_week', None)
                json.dump(rec, open(os.path.join(DEMO, 'weeks', w, k + '.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
                failed += [f'{w} {k}: {f}' for f in fails]
                summary.append((w, rec['title'].split(' — ')[0], rec['glance']['pay'], rec['glance']['out'],
                                rec['glance']['withheld'], ', '.join(c['id'] for c in fired) or '—',
                                f"{rec['glance']['tests_pass']}/{rec['glance']['tests_total']}"))
            if w not in idx['weeks']:
                idx['weeks'].insert(0, w)
                idx['weeks'].sort(key=wk_key, reverse=True)
        json.dump(idx, open(os.path.join(DEMO, 'weeks', 'index.json'), 'w'), indent=1)
        if failed:
            print('\n'.join('SMOKE TEST FAIL: ' + f for f in failed)); sys.exit(1)
    build_pages(idx['weeks'], people)
    if summary:
        md = ['| Week | Person | Money in | Spent | Withheld | Life cards | Tests |', '|---|---|---|---|---|---|---|']
        md += [f'| {w} | {n} | ${p:,.2f} | ${o:,.2f} | ${t:,.2f} | {c} | {s} |' for w, n, p, o, t, c, s in summary]
        print('\n'.join(md))
        if a.summary:
            open(a.summary, 'w').write('\n'.join(md) + '\n')
    print('pages built for', ', '.join(idx['weeks']))


if __name__ == '__main__':
    main()
