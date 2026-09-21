"""A live-shopping marketplace's money, in three records, with known breaks.

Every order produces money in three places:
  ledger     the marketplace's own order ledger: charge, commission, processing fee, seller payable
  processor  the payment processor's settlement report: charges, refunds, chargebacks
  payouts    the bank payout file: one transfer per seller per payout day

Reconciliation checks that those three agree. This file also injects breaks with
ground truth, including one class that all three records agree on, because the
bug lives upstream of all of them.

No customer data, no scraped data, deterministic seed.
"""
import math, random

SEED = 20260921

SALES_DAYS   = 30
SPIKE_DAYS   = (24, 25)          # a Black-Friday-shaped weekend
SPIKE_MULT   = 3.0
N_SELLERS    = 4000
BASE_ORDERS_PER_DAY = 3600

COMMISSION   = 0.08              # on item price only, never on tax or shipping
PROC_RATE    = 0.029
PROC_FIXED   = 0.30
TAX_RATE     = 0.08
SHIPPING     = 5.00
PAYOUT_LAG   = 2                 # seller is paid for day d's orders on day d + 2

REFUND_RATE  = 0.03
CHARGEBACK_RATE_GOOD = 0.003
CHARGEBACK_RATE_BAD  = 0.22
BAD_SELLER_SHARE     = 0.012

def r2(x):
    return round(x + 1e-9, 2)

def build(seed=SEED):
    rng = random.Random(seed)

    sellers = []
    for s in range(N_SELLERS):
        weight = math.exp(rng.gauss(0, 1.3))
        bad = rng.random() < BAD_SELLER_SHARE
        if bad:
            weight *= 2.5                                   # bad actors push volume
        sellers.append({"id": f"sel_{s:04d}", "weight": weight, "bad": bad,
                        "category": rng.choice(["cards", "fashion", "electronics", "collectibles", "plants"])})
    total_w = sum(s["weight"] for s in sellers)
    cum, acc = [], 0.0
    for s in sellers:
        acc += s["weight"] / total_w; cum.append(acc)

    def pick_seller():
        u = rng.random()
        lo, hi = 0, len(cum) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if cum[mid] < u: lo = mid + 1
            else: hi = mid
        return sellers[lo]

    orders = []
    oid = 0
    for day in range(SALES_DAYS):
        n = int(BASE_ORDERS_PER_DAY * (SPIKE_MULT if day in SPIKE_DAYS else 1.0) * rng.uniform(0.9, 1.1))
        for _ in range(n):
            s = pick_seller()
            item = r2(max(1.0, 28.0 * math.exp(rng.gauss(0, 0.9))))
            tax  = r2(item * TAX_RATE)
            charge = r2(item + SHIPPING + tax)
            commission = r2(item * COMMISSION)
            proc_fee = r2(charge * PROC_RATE + PROC_FIXED)
            payable = r2(item + SHIPPING - commission - proc_fee)
            refund_day = chargeback_day = None
            if rng.random() < REFUND_RATE:
                refund_day = day + rng.randint(1, 20)
            cb_rate = CHARGEBACK_RATE_BAD if s["bad"] else CHARGEBACK_RATE_GOOD
            if rng.random() < cb_rate:
                chargeback_day = day + rng.randint(10, 45)
            orders.append({
                "order_id": f"ord_{oid:07d}", "seller": s["id"], "category": s["category"],
                "bad_seller": s["bad"], "day": day,
                "minute": rng.randint(0, 1439),
                "item": item, "tax": tax, "charge": charge,
                "commission": commission, "proc_fee": proc_fee, "payable": payable,
                "refund_day": refund_day, "chargeback_day": chargeback_day,
            })
            oid += 1
    return sellers, orders
