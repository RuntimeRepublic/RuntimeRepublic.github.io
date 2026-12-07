"""RRW-CWC-035 — keep the written tabs in step with each generated week.

Each tab keeps its hand-written wording; only the numbers move. For every tab we compute the numbers the
previous week shows and the numbers this week should show, with the same formulas, and swap one for the other.
If one old number would need two different new values (an ambiguous swap), the build stops instead of guessing.

Formulas (checked against the hand-made week 2026-49):
  Paycheck   last pay stub: gross, deductions, federal income, Social Security, Medicare, Kansas, take-home;
             AGCL take-home = gross - deductions - Kansas; federal taken = income + SS + Medicare;
             H.R. 25 tax = this week's new goods and services x 23/77; month = tax x 52/12 - prebate;
             compare = federal taken x 26/12.  Retiree: Social Security, Part B, pension, withholding.
  Built-in   rates per $1 take-home from the last stub; food = Food group; sales tax inside food is tax-inclusive:
             groceries 1% county, other food 7.5%; federal and Kansas "to earn it" = food x rate.
  Coffee     coffees and dollars this week (kiosk "6 buys", "2 drinks" counted); x52; homemade 34 cents a cup.
  Soc. Sec.  paid in = (SS + Medicare) x 2 halves x 26 paychecks; benefits this year = gross benefit x payments so
             far this calendar year; gold = (paid in - received) / $2,500 sample average.
  Ledger     rows = lines + pending; pending held out; pending twins (0 after week 49).
  Missed     the flag row moves to this week's Friday.
"""
import datetime as dt, html, re

MINUS = '−'
NOT_TAXED_C = ('Family support', 'Gifts', 'Kids', 'Child care', 'Tuition', 'School activities', 'Education',
               'Celebrations', 'Church or tithe')
NOT_TAXED_G = ('Taxes & Government Fees', 'LLC paid personally', 'Giving')


class TabError(Exception):
    pass


def m(x):
    return f'${x:,.2f}'


def sm(x):
    return ('+' if x >= 0 else MINUS) + m(abs(x))


def second_wednesday(y, mo):
    d = dt.date(y, mo, 1)
    d += dt.timedelta(days=(2 - d.weekday()) % 7)
    return d + dt.timedelta(days=7)


def stub_of(rec, prof):
    """The last pay stub this record shows. Generated weeks store it in x.stub; week 2026-49 is read from its taxes."""
    if rec['x'].get('stub'):
        return rec['x']['stub']
    pay = prof.get('pay')
    if not pay:
        return None
    t = {r['tax_type']: r for r in rec['taxes']}
    ss = float(t['Social Security withheld']['amount'])
    date = re.search(r'\d{4}-\d\d-\d\d', t['Social Security withheld']['source']).group(0)
    gross = round(ss / 0.062, 2)
    return {'date': date, 'gross': gross, 'ded': pay['other_deductions'],
            'fed': float(t['Federal income tax withheld']['amount']), 'ss': ss,
            'med': float(t['Medicare withheld']['amount']), 'ks': float(t['Kansas income tax withheld']['amount'])}


def retiree_of(rec, prof):
    if rec['x'].get('retiree'):
        return rec['x']['retiree']
    return {'ss': 2050.0, 'part_b': 185.0, 'pension': 1100.0, 'fed': 90.0}   # what week 2026-49's tab shows


def week_end(rec):
    return dt.date.fromisoformat(rec['packet']['week']['end'])


def tokens(rec, prof):
    """Every number the written tabs show for this record, keyed by tab."""
    T = {}
    lines = rec['lines']
    st = stub_of(rec, prof)
    if st:
        take = round(st['gross'] - st['ded'] - st['fed'] - st['ss'] - st['med'] - st['ks'], 2)
        fedall = round(st['fed'] + st['ss'] + st['med'], 2)
        purch = round(sum(l['a'] for l in lines if l['g'] not in NOT_TAXED_G and l['c'] not in NOT_TAXED_C), 2)
        hr25 = round(purch * 23 / 77, 2)
        P = {'gross': m(st['gross']), 'ded': m(st['ded']), 'fed': m(st['fed']), 'ss': m(st['ss']), 'med': m(st['med']),
             'ks': m(st['ks']), 'take': m(take), 'agcl': m(round(st['gross'] - st['ded'] - st['ks'], 2)),
             'delta': m(fedall), 'purch': m(purch), 'hr25': m(hr25), 'compare': m(round(fedall * 26 / 12, 2)),
             'date': st['date']}
        pre = re.search(r'prebate</td><td>' + MINUS + r'\$([\d,]+\.\d\d)', rec['tabs_html'].get('paycheck', ''))
        if pre:
            P['month'] = sm(round(hr25 * 52 / 12 - float(pre.group(1).replace(',', '')), 2))
        T['paycheck'] = P
        rate_f, rate_k = fedall / take, st['ks'] / take
    else:
        r = retiree_of(rec, prof)
        take = round(r['ss'] - r['part_b'] + r['pension'] - r['fed'], 2)
        T['paycheck'] = {'ss_b': m(r['ss']), 'partb': m(r['part_b']), 'pension': m(r['pension']), 'fed': m(r['fed']),
                         'take': m(take), 'agcl': m(round(r['ss'] - r['part_b'] + r['pension'], 2))}
        rate_f, rate_k = r['fed'] / take, 0.0
    food = [l for l in lines if l['g'] == 'Food']
    ftot = round(sum(l['a'] for l in food), 2)
    sales = round(sum(l['a'] * (0.01 if 'Grocer' in l['c'] else 0.075 / 1.075) for l in food), 2)
    pf, pk = round(ftot * rate_f, 2), round(ftot * rate_k, 2)
    tot = round(sales + pf + pk, 2)
    c = lambda x: f'{100 * x:.1f}¢' if round(x, 4) else '0¢'
    T['builtin'] = {'rate': c(rate_f + rate_k), 'rf': c(rate_f) + ' federal', 'rk': c(rate_k) + ' Kansas',
                    'food': m(ftot), 'sales': m(sales), 'pf': m(pf), 'pk': m(pk), 'tot': m(tot),
                    'per': f'about {round(100 * tot / ftot) if ftot else 0}¢ per $1'}
    T['_x'] = {'fed_rate': rate_f, 'ks_rate': rate_k, 'food': ftot, 'sales': sales, 'pf': pf, 'pk': pk, 'tot': tot,
               'take': take}
    # Social Security sample year
    end = week_end(rec)
    yr = end.year
    if st:
        paid = round((st['ss'] + st['med']) * 2 * 26, 2)
    else:
        paid = 0.0
    sp = prof.get('benefits', [])
    ssb = next((b for b in sp if b['type'] == 'social_security'), None)
    n = 0
    gross_b = 0.0
    if ssb:
        start = dt.date.fromisoformat(ssb.get('since', f'{yr}-01-01'))
        gross_b = (rec['x'].get('retiree') or {}).get('ss') or rec['x'].get('ss_gross') or ssb['gross']
        for mo in range(1, 13):
            d = second_wednesday(yr, mo)
            if start <= d <= end:
                n += 1
    recv = round(gross_b * n, 2)
    T['ssprop'] = {'paid': m(paid), 'recv': m(recv), 'months': (f'{n} month' + ('s' if n != 1 else '')) if n else 'none yet',
                   'gold': f'{max(paid - recv, 0) / 2500:.2f} oz', 'year': f'for {yr} [E]'}
    pend = sum(1 for i in rec['log'] if i['item_type'] == 'pending' and '(pending)' in i['description'])
    T['ledger'] = {'rows': len(lines) + pend, 'pend': pend}
    fri = end - dt.timedelta(days=1)
    T['missed'] = {'fri': f'Fri {fri.month}/{fri.day}'}
    return T


def swap(htm, pairs, where):
    """Replace old->new number strings in one pass. Stops if one old string would need two different new values."""
    want = {}
    for old, new in pairs:
        if old == new:
            continue
        if old in want and want[old] != new:
            raise TabError(f'{where}: {old} would become both {want[old]} and {new}')
        want[old] = new
    if not want:
        return htm
    pat = '|'.join(re.escape(o) for o in sorted(want, key=len, reverse=True))
    return re.sub(r'(?<![\d,.$])(?:' + pat + r')(?![\d])', lambda mm: want[mm.group(0)], htm)


def vv(htm, label, new):
    """Replace the big number under a tile label, like 'Rows in this week'."""
    return re.sub(r'(<div class="k">' + re.escape(label) + r'</div><div class="vv">)[^<]*', lambda mm: mm.group(1) + str(new), htm)


def coffee_html(prev_html, name, lines):
    style = re.match(r'<style>.*?</style>', prev_html, re.S)
    style = style.group(0) if style else ''
    n, spent = 0, 0.0
    for l in lines:
        if l['c'] == 'Coffee and snacks' or 'offee' in l['desc']:
            mm = re.search(r'(\d+) (?:buys|drinks)', l['desc'])
            n += int(mm.group(1)) if mm else 1
            spent += l['a']
    if not n:
        return style + (f'<h2>Making coffee at home</h2><p class="note">{html.escape(name)}: no coffee purchases this week. '
                        'Already brewing at home, so nothing to save here.</p>')
    buy, cups = round(spent * 52, 2), n * 52
    home = round(cups * 0.34, 2)
    tile = lambda k, v, s: f'<div class="nt"><div class="k">{k}</div><div class="vv">{v}</div><div class="s">{s}</div></div>'
    return (style + f'<h2>Making coffee at home</h2><p class="note">{html.escape(name)} bought {n} coffee{"s" if n != 1 else ""} '
            f'this week ({m(spent)}). Homemade price: a big Folgers canister, caramel creamer and a filter, about 34¢ a cup '
            '(store prices checked 11/27/2026).</p><div class="tl">'
            + tile('Buying, per year [C]', m(buy), f'{n} a week × 52') + tile('Homemade, per year [E]', m(home), f'{cups} cups')
            + tile('Savings per year [E]', m(round(buy - home, 2)), 'before a coffee maker, if needed')
            + '</div><p class="note">Bonus: the sales tax drops from 7.5% (prepared food) to 1% county on grocery coffee. [E]</p>')


def update_tabs(prev, rec, prof, name):
    """Move every written tab in rec (copied from prev) to rec's numbers."""
    A, B = tokens(prev, prof), tokens(rec, prof)
    tabs = rec['tabs_html']
    where = f"{name} {rec['packet']['week']['end']}"
    pa, pb = A['paycheck'], B['paycheck']
    tabs['paycheck'] = swap(tabs.get('paycheck', ''), [(pa[k], pb[k]) for k in pa if k in pb], where + ' paycheck')
    ba, bb = A['builtin'], B['builtin']
    tabs['builtin'] = swap(tabs.get('builtin', ''), [(ba[k], bb[k]) for k in ba], where + ' built-in')
    sa, sb = A['ssprop'], B['ssprop']
    h = tabs.get('ssprop', '')
    h = h.replace(f"Gold credited {sa['year']}", f"Gold credited {sb['year']}")
    h = re.sub(r'(<div class="k">Paid in this year[^<]*</div><div class="vv">)[^<]*', lambda mm: mm.group(1) + sb['paid'], h)
    h = re.sub(r'(<div class="k">Benefits received this year</div><div class="vv">)[^<]*(</div><div class="s">)'
               + re.escape(sa['months']), lambda mm: mm.group(1) + sb['recv'] + mm.group(2) + sb['months'], h)
    h = re.sub(r'(<div class="k">Gold credited[^<]*</div><div class="vv">)[^<]*', lambda mm: mm.group(1) + sb['gold'], h)
    tabs['ssprop'] = h
    h = tabs.get('ledger', '')
    h = vv(h, 'Rows in this week', B['ledger']['rows'])
    h = vv(h, 'Pending held out', B['ledger']['pend'])
    h = re.sub(r'<div class="nt"><div class="k">Pending twins held out</div>.*?</div></div>', '', h, flags=re.S)
    tabs['ledger'] = h
    tabs['missed'] = tabs.get('missed', '').replace(f"<td>{A['missed']['fri']}</td>", f"<td>{B['missed']['fri']}</td>")
    tabs['coffee'] = coffee_html(tabs.get('coffee', ''), name, rec['lines'])
    # the page's own scripts read these
    x = B['_x']
    rec['x'].update({'fed_rate': x['fed_rate'], 'ks_rate': x['ks_rate'], 'food': x['food'], 'sales': x['sales'],
                     'pf': x['pf'], 'pk': x['pk'], 'tot': x['tot'], 'take': x['take']})
