"""Two to four companies side by side, all measured over twelve months that end around the same quarter."""
from . import analysis, insiders, market, net, periods, predict, sec


def common(ends, q, back=9):
    """The newest quarter, no later than `q`, that every company has figures for. `ends(q)` lists each company's period end or None."""
    for _ in range(back):
        e = ends(q)
        if all(e):
            return q, e
        q = periods.before(q)
    return None, None


def report(names):
    names = list(dict.fromkeys(str(n).strip()[:80] for n in names if str(n).strip()))
    if not 2 <= len(names) <= 4:
        raise ValueError("Pick two to four companies.")
    cos = []
    for n in names:
        t = analysis.resolve(n, "company")
        cik = analysis.load_company(t.cik, t.name)
        if not cik:
            raise ValueError(f"The SEC has no usable figures for {t.name}.")
        if cik not in [c["cik"] for c in cos]:
            cos.append({"cik": cik, "name": t.name, "ticker": t.ticker, "sector": t.sector})
    if len(cos) < 2:
        raise ValueError("Those are the same company. Pick at least two different ones.")
    now = periods.shared()
    q, ends = common(lambda x: [analysis.end_in(c["cik"], x) for c in cos], now)
    if not q:
        raise ValueError("These companies have no reporting period in common over the last two years, so comparing them would mislead.")
    for c, end in zip(cos, ends):
        fl = (analysis.company_flows(c["cik"], q) or {"flows": {}})["flows"]
        get = lambda m, k="now": (fl.get(m) or {}).get(k)
        ratio = lambda a, b: 100 * a / b if a is not None and b and b > 0 else None
        fc = {m: f for m, x in analysis.forecasts(c["cik"], c["sector"], keep=False).items() if (f := analysis.from_quarter(x, q))}
        if q == now:
            market.freshen(c["cik"], c["ticker"])
        v = market.value(c["cik"], c["ticker"], fl, fc, analysis.last_form(c["cik"])) if market.ready() and q == now else None
        y = fc.get("revenue", {}).get("years", [None])[0]
        bank = c["sector"] in sec.FINANCE
        c.update(end=end, flows=fl, bank=bank, growth=analysis.pct(get("revenue"), get("revenue", "before")), margin=ratio(get("operating_income"), get("revenue")), net_margin=ratio(get("net_income"), get("revenue")),
                 free_cash=None if bank or get("operating_cash") is None or get("capex") is None else get("operating_cash") - get("capex"), estimate=y, value=v,
                 funds=(market.fund_flow(c["ticker"]) or {}).get("net"), insiders=insiders.trades(c["ticker"]) if q == now else None,
                 chances={a["key"]: a["chance"] for a in predict.company(c["cik"]) if a.get("good")} if analysis.last_end(c["cik"]) == end else {})
        c["yearly"] = analysis.last_form(c["cik"]) in ("20-F", "40-F")
    span = max(ends), min(ends)
    return {"quarter": q, "newest": now, "old": q < now, "companies": cos, "days_apart": (periods.D(span[0]) - periods.D(span[1])).days,
            "labels": {k: e[2] for k, e in predict.EVENTS.items()}}
