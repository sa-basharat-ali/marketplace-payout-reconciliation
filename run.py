#!/usr/bin/env python3
"""Marketplace payout reconciliation: what each check can and cannot see.

    python3 run.py        stdlib only, no install, a few seconds

Everything below is generated. No customer data, no scraped data, deterministic
seed. The point is the method and the failure modes it exposes, not the numbers.
"""
import json, os, sys
from collections import defaultdict
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.chdir(os.path.dirname(os.path.abspath(__file__)))
import market as M, recon as R

money = lambda x: f"${x:,.0f}"
line  = lambda c="=", n=86: print(c * n)

sellers, orders = M.build()
X = R.records(orders)
clean = R.records(orders, inject=False)
gmv = sum(o["charge"] for o in orders)

truth = defaultdict(lambda: {"n": 0, "usd": 0.0, "keys": set()})
for mode, key, usd in X["truth"]:
    if mode == "fee_on_tax" and abs(usd) < 0.005:
        continue                                   # rounding made the bug a no-op on this order
    truth[mode]["n"] += 1; truth[mode]["usd"] += abs(usd); truth[mode]["keys"].add(key)

A = R.daily_totals(X); B = R.seller_day(X); C = R.line_level(X); D = R.policy_recompute(X)

print()
line()
print("  MARKETPLACE PAYOUT RECONCILIATION: WHAT EACH CHECK CAN AND CANNOT SEE")
line()
print(f"  {len(orders):,} orders / {M.SALES_DAYS} days / {len(sellers):,} sellers   GMV {money(gmv)}")
print(f"  spike weekend at {M.SPIKE_MULT:.0f}x volume on days {M.SPIKE_DAYS[0]}-{M.SPIKE_DAYS[1]}   payouts at T+{M.PAYOUT_LAG}")
print(f"  three records: order ledger, processor settlement, bank payout file")

# ---- 1 ----------------------------------------------------------------------
print("\n\n1. WHAT EACH CHECK CATCHES\n")
caughtB = {k for k, _ in B}
caughtC = defaultdict(set)
for mode, key, _ in C: caughtC[mode].add(key)
caughtD = {k for _, k, _ in D}
def cell(ok, total):
    return "all" if ok == total else ("none" if ok == 0 else f"{ok}/{total}")
print(f"   {'break':<20}{'count':>7}{'dollars':>11}   {'daily':>7}{'seller-day':>12}{'line-level':>12}{'policy':>9}")
print("   " + "-" * 80)
order = ["dup_payout", "missing_payout", "refund_not_clawed", "uncaptured_charge", "fee_on_tax"]
daily_streams = {"dup_payout": "payouts", "missing_payout": "payouts", "refund_not_clawed": "refunds",
                 "uncaptured_charge": "charges", "fee_on_tax": None}
for mode in order:
    t = truth[mode]; n = t["n"]
    b = len(t["keys"] & caughtB) if mode in ("dup_payout", "missing_payout") else 0
    c = len(t["keys"] & caughtC.get(mode, set()))
    d = len(t["keys"] & caughtD) if mode == "fee_on_tax" else 0   # other overlaps are coincidental
    stream = daily_streams[mode]
    daily = "noise" if stream == "charges" else ("net" if stream else "none")
    print(f"   {mode:<20}{n:>7}{money(t['usd']):>11}   {daily:>7}{cell(b,n):>12}{cell(c,n):>12}{cell(d,n):>9}")
print("\n   'net' means the daily total moves only by what the day's breaks fail to cancel.")
print("   'noise' means the stream fires every day anyway, so a real break is not distinguishable.")

# ---- 2 ----------------------------------------------------------------------
clean_A = R.daily_totals(clean)
print("\n\n2. DAILY TOTALS FIRE EVERY DAY ON A PERFECT BOOK\n")
print(f"   Same orders, zero injected breaks. Daily totals still flag {len(clean_A)} of "
      f"{len({o['day'] for o in orders}) + 1} settlement days.")
print(f"   Line-level reconciliation on that same clean book: {len(R.line_level(clean))} flags.")
print("   Every daily alarm comes from orders placed in the last ten minutes of a day, which")
print("   the processor settles the next day. The alarm is honest and useless: it says the")
print("   day is off by a few hundred dollars and nothing about which order, seller or transfer.")
pay_gross = truth["dup_payout"]["usd"] + truth["missing_payout"]["usd"]
pay_net = sum(abs(x[2]) for x in A if x[0] == "payouts")
print(f"\n   Payout stream with breaks injected: gross error {money(pay_gross)}, visible in daily totals {money(pay_net)}.")
print(f"   {money(pay_gross-pay_net)} of it cancelled out: a duplicate and a missing transfer on the same day net to less than either.")

# ---- 3 ----------------------------------------------------------------------
fot = truth["fee_on_tax"]
hit_sellers = {o["seller"] for o in X["ledger"] if o["order_id"] in fot["keys"]}
print("\n\n3. THE BREAK EVERY RECONCILIATION PASSES\n")
print(f"   For one category over one week, commission was computed on item plus tax instead")
print(f"   of item alone. {fot['n']:,} orders, {len(hit_sellers):,} sellers, {money(fot['usd'])} overcharged.")
print(f"   Daily totals: nothing. Seller-day: nothing. Line-level: nothing.")
print(f"   The ledger computed the payout, the bank file paid exactly what the ledger said,")
print(f"   and the processor never sees commission. All three records agree, because they")
print(f"   are all downstream of the same wrong number.")
print(f"\n   Only recomputing each line from the fee policy finds it: {len(caughtD & fot['keys']):,} of {fot['n']:,}.")
print(f"   Reconciliation proves your systems agree. It cannot prove they are right.")

# ---- 4 ----------------------------------------------------------------------
import random
print("\n\n4. THE PAYOUT CLOCK AGAINST THE CHARGEBACK CLOCK\n")
bad = {s["id"] for s in sellers if s["bad"]}
def good_cash(lag_for):
    return sum(o["payable"] * lag_for(o["seller"]) for o in orders if not o["bad_seller"]) / 1e6
def loss_of(Y):
    return -sum(v for s, v in Y["negative_balance"].items() if s in bad and v < 0)
print(f"   {'policy':<40}{'unrecoverable':>15}{'good-seller cash held':>24}")
print("   " + "-" * 79)
rows = []
for lag in (2, 7, 14):
    Y = R.records(orders, payout_lag=lag, inject=False)
    rows.append((f"everyone at T+{lag}", loss_of(Y), good_cash(lambda s, l=lag: l)))
rng = random.Random(99)
score = {s["id"]: (1.8 if s["bad"] else 0.0) + rng.gauss(0, 1) for s in sellers}
pos = [score[i] for i in bad]; neg = [score[s["id"]] for s in sellers if s["id"] not in bad]
auc = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (len(pos) * len(neg))
ranked = sorted(score, key=score.get, reverse=True)
for pct in (0.05, 0.10):
    held = set(ranked[:int(len(ranked) * pct)])
    Y = R.records(orders, payout_lag={s: 30 for s in held}, inject=False)
    rows.append((f"riskiest {pct:.0%} at T+30, rest T+2", loss_of(Y),
                 good_cash(lambda s, h=held: 30 if s in h else 2)))
for label, loss, cash in rows:
    print(f"   {label:<40}{money(loss):>15}{cash:>19,.1f}M $-days")
blanket = rows[2]; targeted = rows[4]
print(f"\n   {len(bad)} bad sellers, {len(bad)/len(sellers):.1%} of the book. Their chargebacks land 10-45 days after")
print(f"   the sale, so any fast payout pays them before the evidence arrives. The risk score used")
print(f"   for the targeted rows is deliberately imperfect: AUC {auc:.3f}, and it misses some bad sellers.")
print(f"\n   A blanket two-week hold loses {money(blanket[1])} and holds {blanket[2]:.1f}M dollar-days of good sellers' money.")
print(f"   Holding the riskiest 10% for thirty days loses {money(targeted[1])} and holds {targeted[2]:.1f}M.")
print(f"   Less than half the loss for about a third of the cost to everyone who did nothing wrong.")

json.dump({"gmv": gmv, "orders": len(orders),
           "truth": {k: {"n": v["n"], "usd": v["usd"]} for k, v in truth.items()},
           "daily_flags": len(A), "daily_flags_clean": len(clean_A),
           "fee_on_tax_sellers": len(hit_sellers),
           "payout_policies": [{"policy": a, "loss": b, "good_cash_held_musd_days": c} for a, b, c in rows]},
          open("results.json", "w"), indent=2)
print("\n\n   results.json written\n")
line()
