# Marketplace payout reconciliation

```
python3 run.py      # stdlib only, no install, about two seconds
```

A live-shopping marketplace for 30 days: 122,810 orders, 4,000 sellers, $6.2M GMV,
and a spike weekend at 3x volume. Generated data, deterministic seed, no real
company's data.

---

## The setup

Every order leaves money in three places.

| | |
|---|---|
| **order ledger** | the marketplace's own record: buyer charge, commission, processing fee, what the seller is owed |
| **processor settlement** | what the payment processor actually captured, refunded, and charged back |
| **bank payout file** | one transfer per seller per payout day, T+2 |

Reconciliation checks that those three agree. Five kinds of break are injected with
ground truth, plus one confounder that looks like a break and is not: orders placed in
the last ten minutes of a day settle on the next one.

## Four findings

### 1. Each check sees a different slice, and only two of them together see everything

| break | count | dollars | daily totals | seller-day | line-level | policy recompute |
|---|---|---|---|---|---|---|
| duplicate payout | 25 | $2,212 | net only | all | all | none |
| missing payout | 25 | $2,164 | net only | all | all | none |
| refund not clawed back | 150 | $5,710 | net only | none | all | none |
| uncaptured charge | 60 | $2,614 | lost in noise | none | all | none |
| **fee computed on tax** | **7,642** | **$2,035** | **none** | **none** | **none** | **all** |

Line-level reconciliation, every order and every transfer joined on its own id, catches
four of the five. The fifth is invisible to it, and to every other reconciliation.

### 2. Daily totals fire every day on a perfect book

Remove every injected break and run daily totals again: **31 of 31 settlement days
still flag.** Line-level reconciliation on the same clean book raises **zero.**

Every one of those alarms is the day-boundary confounder. The alarm is honest and
useless: it says the day is a few hundred dollars off and nothing about which order,
seller or transfer. A reconciliation that cannot name the anomaly has not made it
actionable, and one that fires on a clean book trains everyone to ignore it.

With breaks injected, the payout stream's gross error is $4,377 and daily totals show
$3,387. The other $989 cancelled out: a duplicate and a missing transfer on the same
day net to less than either.

### 3. The break every reconciliation passes

For one category over one week, commission was computed on item plus tax instead of
item alone. **7,642 orders, 642 sellers overcharged.**

Daily totals: nothing. Seller-day: nothing. Line-level: nothing. The ledger computed
the payout, the bank file paid exactly what the ledger said, and the processor never
sees commission. **All three records agree, because they are all downstream of the
same wrong number.**

Only recomputing each line from the fee policy finds it, 7,642 of 7,642.
Reconciliation proves your systems agree with each other. It cannot prove they are
right. That takes a second, independent derivation of what the number should have
been: a policy recompute, a contract test on the fee service, anything that does not
share an upstream with the thing it checks.

The dollars are small here on purpose. A rate bug is small per order and applied to
every order, and in production it is usually found by a seller doing arithmetic on
their own statement, which is the worst possible place to find it.

### 4. The payout clock against the chargeback clock

| policy | unrecoverable loss | good sellers' cash held |
|---|---|---|
| everyone at T+2 | $25,441 | 10.1M $-days |
| everyone at T+7 | $21,827 | 35.2M $-days |
| everyone at T+14 | $15,833 | 70.4M $-days |
| riskiest 5% at T+30, rest T+2 | $13,436 | 15.8M $-days |
| **riskiest 10% at T+30, rest T+2** | **$7,604** | **22.4M $-days** |

50 bad sellers, 1.2% of the book. Their chargebacks land 10 to 45 days after the sale,
so any fast payout pays them before the evidence arrives.

A blanket two-week hold loses $15,833 and ties up 70.4M dollar-days of good sellers'
money. Holding the riskiest 10% for thirty days loses less than half that and holds
about a third as much. The score used to pick them is deliberately imperfect, AUC
0.923, and misses 12 of the 50 bad sellers. The lever is not how fast everyone gets
paid. It is which sellers get a slower clock.

## What is modelled, and what is not

Modelled: heavy-tailed seller sizes; commission on item price only; processing fee on
the full charge; T+2 payouts with refunds and chargebacks clawed back from the next
payout and carried as a negative balance; a small share of bad sellers with a 22%
chargeback rate against 0.3% for everyone else; a 3x spike weekend.

Not modelled: tax remittance, shipping-label costs, multi-currency, partial refunds,
disputes won back, reserve accounts, or sellers who return. Bad sellers are assumed
never to pay back a negative balance and good sellers always to earn theirs back.

## Files

```
market.py     sellers, orders, fees, refunds, chargebacks
recon.py      the three records, injected breaks, four checks
run.py        the report
results.json  written by run.py
```
