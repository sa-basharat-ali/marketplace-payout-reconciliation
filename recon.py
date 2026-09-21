"""Three records, injected breaks, and four ways of looking for them.

Breaks (ground truth):
  dup_payout          a seller transfer sent twice in the bank file
  missing_payout      a seller transfer never sent
  refund_not_clawed   buyer refunded at the processor; the ledger never took it back from the seller
  uncaptured_charge   the ledger booked an order the processor never settled
  fee_on_tax          commission computed on item + tax for one category over a week.
                      Ledger, payout file and processor all agree with each other,
                      because the payout is derived from the ledger and the processor
                      never sees commission. Every reconciliation passes.

Confounders (not breaks, but they look like breaks):
  day_boundary        orders in the last ten minutes of a day settle the next day

Methods:
  A  daily totals              one number per day per stream
  B  seller-day payouts        expected vs sent, per seller per payout day
  C  line-level, keyed         every order and every transfer joined on its own id
  D  policy recompute          recompute commission and fees from the rules, line by line
"""
import random, math
from collections import defaultdict
import market as M

TOL_DAILY = 25.00

def records(orders, seed=M.SEED + 7, payout_lag=M.PAYOUT_LAG, inject=True):
    rng = random.Random(seed)
    truth = []                                   # (mode, key, dollars)

    # ---- inject the systemic bug into the ledger itself ---------------------
    ledger = []
    for o in orders:
        L = dict(o)
        if inject and o["category"] == "electronics" and 20 <= o["day"] <= 26:
            wrong = M.r2((o["item"] + o["tax"]) * M.COMMISSION)
            delta = M.r2(wrong - o["commission"])
            L["commission"] = wrong
            L["payable"] = M.r2(o["payable"] - delta)
            truth.append(("fee_on_tax", o["order_id"], delta))
        ledger.append(L)

    # ---- processor settlement ------------------------------------------------
    proc_charges, proc_refunds, proc_cbs = {}, {}, {}
    uncaptured = set(rng.sample([o["order_id"] for o in orders], 60)) if inject else set()
    for o in orders:
        if o["order_id"] in uncaptured:
            truth.append(("uncaptured_charge", o["order_id"], o["charge"]))
            continue
        settle_day = o["day"] + (1 if o["minute"] >= 1430 else 0)          # confounder
        proc_charges[o["order_id"]] = (settle_day, o["charge"])
        if o["refund_day"] is not None:
            proc_refunds[o["order_id"]] = (o["refund_day"], o["charge"])
        if o["chargeback_day"] is not None:
            proc_cbs[o["order_id"]] = (o["chargeback_day"], o["charge"] + 15.00)

    # ---- ledger refunds: some never make it -----------------------------------
    refunded = [o for o in ledger if o["refund_day"] is not None]
    not_clawed = set(o["order_id"] for o in rng.sample(refunded, 150)) if inject else set()
    ledger_refunds = {}
    for o in refunded:
        if o["order_id"] in not_clawed:
            truth.append(("refund_not_clawed", o["order_id"], o["payable"]))
            continue
        ledger_refunds[o["order_id"]] = (o["refund_day"], o["charge"], o["payable"])
    ledger_cbs = {o["order_id"]: (o["chargeback_day"], o["charge"] + 15.00, o["payable"])
                  for o in ledger if o["chargeback_day"] is not None}

    # ---- expected payouts from the ledger -------------------------------------
    lag_of = (lambda s: payout_lag.get(s, M.PAYOUT_LAG)) if isinstance(payout_lag, dict) else (lambda s: payout_lag)
    by_seller_day = defaultdict(float)
    for o in ledger:
        by_seller_day[(o["seller"], o["day"] + lag_of(o["seller"]))] += o["payable"]
    seller_of = {o["order_id"]: o["seller"] for o in ledger}
    for oid, (d, _, payable) in list(ledger_refunds.items()) + list(ledger_cbs.items()):
        by_seller_day[(seller_of[oid], d + 1)] -= payable

    expected = {}
    balance = defaultdict(float)
    for (s, d) in sorted(by_seller_day, key=lambda k: (k[1], k[0])):
        balance[s] += by_seller_day[(s, d)]
        if balance[s] > 0.005:
            expected[(s, d)] = M.r2(balance[s]); balance[s] = 0.0

    # ---- the bank file ---------------------------------------------------------
    keys = sorted(expected)
    dup = set(rng.sample(keys, 25)) if inject else set()
    miss = set(rng.sample([k for k in keys if k not in dup], 25)) if inject else set()
    payout_file = []
    for k in keys:
        amt = expected[k]
        if k in miss:
            truth.append(("missing_payout", k, amt)); continue
        payout_file.append((k, amt))
        if k in dup:
            payout_file.append((k, amt)); truth.append(("dup_payout", k, amt))

    return {"ledger": ledger, "ledger_refunds": ledger_refunds, "ledger_cbs": ledger_cbs,
            "proc_charges": proc_charges, "proc_refunds": proc_refunds, "proc_cbs": proc_cbs,
            "expected": expected, "payout_file": payout_file, "truth": truth,
            "negative_balance": dict(balance)}

# ---------------------------------------------------------------- method A
def daily_totals(R):
    flags = []
    led = defaultdict(float); prc = defaultdict(float)
    for o in R["ledger"]: led[o["day"]] += o["charge"]
    for oid, (d, a) in R["proc_charges"].items(): prc[d] += a
    for d in sorted(set(led) | set(prc)):
        diff = led[d] - prc[d]
        if abs(diff) > TOL_DAILY: flags.append(("charges", d, diff))
    lr = defaultdict(float); pr = defaultdict(float)
    for oid, (d, a, _) in R["ledger_refunds"].items(): lr[d] += a
    for oid, (d, a) in R["proc_refunds"].items(): pr[d] += a
    for d in sorted(set(lr) | set(pr)):
        diff = lr[d] - pr[d]
        if abs(diff) > TOL_DAILY: flags.append(("refunds", d, diff))
    ep = defaultdict(float); sp = defaultdict(float)
    for (s, d), a in R["expected"].items(): ep[d] += a
    for (k, a) in R["payout_file"]: sp[k[1]] += a
    for d in sorted(set(ep) | set(sp)):
        diff = ep[d] - sp[d]
        if abs(diff) > TOL_DAILY: flags.append(("payouts", d, diff))
    return flags

# ---------------------------------------------------------------- method B
def seller_day(R):
    sent = defaultdict(float)
    for (k, a) in R["payout_file"]: sent[k] += a
    flags = []
    for k in set(R["expected"]) | set(sent):
        diff = R["expected"].get(k, 0.0) - sent.get(k, 0.0)
        if abs(diff) > 0.01: flags.append((k, diff))
    return flags

# ---------------------------------------------------------------- method C
def line_level(R):
    flags = []
    led_ids = {o["order_id"]: o for o in R["ledger"]}
    for oid, o in led_ids.items():
        p = R["proc_charges"].get(oid)
        if p is None: flags.append(("uncaptured_charge", oid, o["charge"]))
        elif abs(p[1] - o["charge"]) > 0.01: flags.append(("charge_mismatch", oid, o["charge"] - p[1]))
    for oid, (d, a) in R["proc_refunds"].items():
        if oid not in R["ledger_refunds"]:
            flags.append(("refund_not_clawed", oid, led_ids[oid]["payable"]))
    counts = defaultdict(int)
    for (k, a) in R["payout_file"]: counts[k] += 1
    for k, amt in R["expected"].items():
        c = counts.get(k, 0)
        if c == 0: flags.append(("missing_payout", k, amt))
        elif c > 1: flags.append(("dup_payout", k, amt * (c - 1)))
    return flags

# ---------------------------------------------------------------- method D
def policy_recompute(R):
    flags = []
    for o in R["ledger"]:
        want_comm = M.r2(o["item"] * M.COMMISSION)
        if abs(o["commission"] - want_comm) > 0.004:
            flags.append(("fee_on_tax", o["order_id"], M.r2(o["commission"] - want_comm)))
    return flags
