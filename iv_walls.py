#!/usr/bin/env python3
"""iv_walls.py - ATrain-style IV walls from the CBOE QQQ chain (same feed as gex_nq.py). Levels only.

Rule (rebuilt and checked in nq-replay research/iv_walls/REPORT.md, 2026-12-23):
  next session's expiry; each option sits at its breakeven (strike +/- price).
  wall = first out-of-the-money strike whose price <= cut x QQQ close; inner / overflow = one strike nearer / further.
  chart reading cut 0.115% (fitted to one of his charts), wide reading 0.026% (the vendor's SPY example).
  NQ = QQQ level x (NQ / QQQ), both at the QQQ close.
These are range markers: no reversal edge was found at them on NQ.

Needs CLOSING quotes: run after 16:15 ET and before 09:30 ET. During the session it stops (exit 0) and writes nothing.
Writes gex/iv_walls.txt (readable) and gex/iv_walls_paste.csv (lines for the "IV Walls Rebuild" TradingView input).
"""
import argparse
import os
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from gex_nq import CBOE_HDR, CBOE_URL, OPT_RE, _get_json

ET = ZoneInfo("America/New_York")
YH = "https://query1.finance.yahoo.com/v8/finance/chart/{}?interval=5m&range=5d"
CUTS = {"chart": 0.00115, "wide": 0.00026}


def bars(sym):
    r = _get_json(YH.format(sym))["chart"]["result"][0]
    return r["meta"], {t: c for t, c in zip(r["timestamp"], r["indicators"]["quote"][0]["close"]) if c is not None}


def last_close(meta, qqq, nq, now):
    """(session date, QQQ close, NQ at the same minute) of the last finished session; None while the market is open."""
    reg = meta["currentTradingPeriod"]["regular"]
    if reg["start"] <= now < reg["end"] + 900:
        return None
    def regular(t):
        x = datetime.fromtimestamp(t, ET); return 570 <= x.hour * 60 + x.minute < 960
    ts = [t for t in qqq if t + 300 <= now and regular(t)]
    t = max(ts)
    if t not in nq:
        raise RuntimeError("no NQ bar at the QQQ close")
    return datetime.fromtimestamp(t, ET).date(), qqq[t], nq[t]


def mid(o):
    b, a = float(o.get("bid") or 0), float(o.get("ask") or 0)
    return (a + b) / 2 if b > 0 and a >= b else 0.0


def next_chain(options, day):
    """{'C': {strike: mid}, 'P': {...}} for the first expiry after `day`."""
    rows = []
    for o in options:
        m = OPT_RE.match(o.get("option", ""))
        if m and m.group(1) == "QQQ":
            rows.append((datetime.strptime(m.group(2), "%y%m%d").date(), m.group(3), int(m.group(4)) / 1000, mid(o)))
    exp = min(e for e, *_ in rows if e > day)
    out = {"C": {}, "P": {}}
    for e, t, k, p in rows:
        if e == exp and p > 0 and k == int(k):          # $1 strikes only
            out[t][k] = p
    return exp, out


def side(px, spot, sg, cut):
    ks = sorted((k for k in px if sg * (k - spot) >= 0), key=lambda k: sg * k)
    for k in ks:
        if px[k] <= cut * spot:
            near, far = px.get(k - sg), px.get(k + sg)
            return None if near is None or far is None else (k - sg + sg * near, k + sg * px[k], k + sg + sg * far)
    return None


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--outdir", default="gex"); a = ap.parse_args()
    now = datetime.now(timezone.utc).timestamp()
    meta, q = bars("QQQ"); _, n = bars("NQ%3DF")
    s = last_close(meta, q, n, now)
    if s is None:
        print("Market open or quotes not final yet: nothing written."); return 0
    day, spot, nq = s; ratio = nq / spot
    exp, ch = next_chain(_get_json(CBOE_URL, headers=CBOE_HDR)["data"]["options"], day)
    print(f"close {day}: QQQ {spot:.2f}, NQ {nq:.2f}, ratio {ratio:.4f}; expiry {exp}; {len(ch['C'])} calls, {len(ch['P'])} puts with quotes")
    lines, paste = [f"IV WALLS from the {day} close, for expiry {exp}", f"QQQ {spot:.2f}  NQ {nq:.2f}  ratio {ratio:.4f}",
                    "Range markers, not entry signals.", ""], None
    for name, cut in CUTS.items():
        up, dn = side(ch["C"], spot, 1, cut), side(ch["P"], spot, -1, cut)
        if not up or not dn:
            print(f"{name}: a needed strike has no quote"); continue
        lines += [f"{name} reading ({cut:.3%} of price), NQ points: inner / WALL / overflow",
                  "  upper " + " / ".join(f"{x * ratio:.2f}" for x in up), "  lower " + " / ".join(f"{x * ratio:.2f}" for x in dn)]
        if name == "chart":
            paste = f"{day}," + ",".join(f"{x:.2f}" for x in up + dn)
    if paste is None:
        print("::error::no chart-reading walls; files left unchanged"); return 1
    lines += ["", "Paste into the TradingView input 'Chain levels':", paste]
    os.makedirs(a.outdir, exist_ok=True)
    open(os.path.join(a.outdir, "iv_walls.txt"), "w").write("\n".join(lines) + "\n")
    f = os.path.join(a.outdir, "iv_walls_paste.csv"); old = open(f).read().split() if os.path.exists(f) else []
    keep = [x for x in old if not x.startswith(str(day))] + [paste]
    open(f, "w").write("\n".join(sorted(keep)[-60:]) + "\n")
    print("\n".join(lines)); return 0


if __name__ == "__main__":
    sys.exit(main())
