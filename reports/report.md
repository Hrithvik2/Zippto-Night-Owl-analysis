# Zippto Night Owl: analysis report

Do midnight-to-4 AM deliveries burn cash or build a habit? This report covers the data cleaning (M1), unit economics (M2), the experiment (M4), the bonus analyses and how AI was used (M7). The CFO memo (M6) is the first page; the answer table for the 12 questions (M3) is the last section. All numbers are reproducible with `make all`, and every one of the 12 answers is cross-checked by an independent pandas re-implementation in `tests/`.

**Headline.** As run, a night order loses ₹21.52 (day: +₹97.17). The loss comes from too few orders per night store, concentrated in Gurugram and Hyderabad. Free delivery lifted night orders by 14.9% over 8 weeks, but the lift decayed from +37% to 0% and it reduced margin per user. Night users do not order more in the day.

---

## 1. Data quality (M1)

Raw file: 340,249 order rows. Clean table: **316,981 delivered orders**. Steps in the order applied (order matters: duplicates are only fully visible after timestamps and cities are normalised).

| # | Issue | Rows affected | Before → after | Fix |
|---|---|---:|---|---|
| 1 | UTC and IST timestamps mixed | 102,224 rows in UTC | 340,249 → 340,249 rows | `legacy_pos` rows are ISO-8601 with a `Z` suffix (UTC); `app` rows are plain IST. Added 5 h 30 min to the `Z` rows. |
| 2 | City spelling variants | 102,359 rows | 13 → 4 distinct values | Trim, lower-case, map aliases (Bangalore, BLR, Bombay, Gurgaon, Hyd, case and trailing-space variants). |
| 3 | Duplicate order rows | 3,702 rows | 340,249 → 336,547 rows | One row per `order_id` (app row preferred). |
| 4 | Test orders | 917 raw rows (900 after step 3) | 336,547 → 335,647 | Dropped `is_test = True` (customer `C_TEST_QA`, ids `T…`, GMV 1.00). |
| 5 | Refunds as negative rows | 10,128 raw rows (10,005 after step 3) | 335,647 → 325,642 | Moved to their own table and joined to the parent order (`O123-R` → `O123`) as a positive `refund_amount`. |
| 6 | Cancelled orders | 8,661 | 325,642 → **316,981** | Excluded; the brief asks for delivered orders. |

**Why each one matters**

- **Time zones.** This is the issue that changes the answer. Night is defined as 00:00 to 04:00 IST, and a UTC row read as IST is 5.5 hours early. Without the fix, **15,484 delivered orders land on the wrong side of the window**: 6,715 morning orders (really 05:30 to 09:30 IST) become fake night orders, and 8,769 real night orders are read as the previous evening. Two things confirm the fix is right: after it, there are zero night orders before the 28 September launch and zero orders between 04:00 and 06:00, and the same order appearing in both systems resolves to the identical instant.
- **Duplicates.** `SELECT DISTINCT *` finds only 1,133. The other 2,569 are the same order exported by both systems, so the raw rows differ in timestamp format and sometimes in city spelling. All 3,702 duplicate groups are identical on every business field once normalised, so keeping one row loses nothing. Removed rows by status: 3,477 delivered, 102 cancelled, 123 refund rows. Refund rows are duplicated too, so skipping this step would double-count 123 refunds.
- **Refunds.** Left in the order table they would add 3% to the order count, pull AOV down and understate GMV. Each refund matches exactly one delivered order, none exceeds its order's GMV, and none belongs to a test or cancelled order.
- **Cleaning decision worth defending:** refunds are attributed to the order they refund (its city, its hour, its launch period), not to the time the refund row was written. Every refund is stamped exactly 6 hours after its order, so a night order's refund would otherwise be counted as a day refund. On a refund-date basis total refunds since launch would be ₹18.96 lakh rather than ₹18.83 lakh; the city ranking in Q2 does not change.

**Checked and found clean:** no missing keys; every store, rider and (non-test) customer exists in its dimension table; order city equals store city, customer city and rider city on every row; no zero or negative GMV on real orders; discount never exceeds GMV; every delivered order has a delivery time; night orders occur only at night-enabled stores.

---

## 2. Unit economics (M2)

**Margin build-up** (from `cost_sheet.json`), per order, since launch:

| | Night | Day |
|---|---:|---:|
| Orders | 29,343 | 144,383 |
| GMV | 475.08 | 575.30 |
| − Discount | −10.84 | −11.73 |
| Goods margin: 22% × (GMV − discount) | 102.13 | 123.99 |
| + Delivery fee | 11.58 | 15.00 |
| **= Net revenue** | **113.71** | **138.99** |
| − Rider cost (by IST hour) | −58.00 | −34.81 |
| − Packaging | −7.00 | −7.00 |
| **= Margin before store cost** | **48.71** | **97.17** |
| − Night store cost | −70.23 | 0 |
| **= Contribution margin per order** | **−21.52** | **97.17** |
| Total over 8 weeks | −₹6.32 lakh | +₹1.40 crore |

![Margin build-up](figures/margin_waterfall.png)

**How the night store cost is computed.** ₹2,300 × 16 night-enabled stores × 56 nights = ₹20,60,800. It is built from a calendar grid of store-nights, not from the orders table, so a store-night with no orders would still be charged. (In this data every one of the 896 store-nights had at least 10 orders.) For order-level cuts the cost is spread over that store-night's orders, as the cost sheet specifies.

**Are night orders margin-positive? No, not as run.** They are positive before the store cost (+₹48.71) and negative after it (−₹21.52).

**By hour band and city** (contribution margin per order, ₹):

| Hour band (IST) | Bengaluru | Mumbai | Gurugram | Hyderabad | All |
|---|---:|---:|---:|---:|---:|
| Night 00–04 | −1.77 | −9.41 | −50.65 | −52.14 | −21.52 |
| Morning 06–12 | 97.70 | 97.62 | 98.12 | 96.94 | 97.61 |
| Afternoon 12–17 | 99.50 | 98.39 | 99.33 | 98.11 | 98.88 |
| Evening 17–22 | 96.97 | 97.74 | 98.04 | 97.99 | 97.58 |
| Late evening 22–24 | 88.85 | 90.41 | 90.26 | 91.37 | 90.02 |

Day bands are almost identical across cities. The only variation that matters is at night, and it is entirely the store cost: margin before store cost is ₹48 to ₹50 per night order in every city.

**It is a density problem.** A paid night order (control arm) earns ₹61.99 before store cost, so a store needs 2,300 ÷ 62 ≈ **37 night orders a night** to break even.

![Orders per store-night](figures/store_density.png)

| City | Night orders per store-night | Margin/order, as run | Margin/order if all paid ₹25 |
|---|---:|---:|---:|
| Bengaluru | 45.0 | −1.77 | +7.90 |
| Mumbai | 40.1 | −9.41 | −0.74 |
| Gurugram | 23.4 | −50.65 | −47.92 |
| Hyderabad | 22.6 | −52.14 | −43.85 |

**Scenarios** (8 observed weeks; "all paid" uses the control arm's volume and margin scaled to all users):

| Scenario | Night orders | Margin (8 wk) | Per order | Per week |
|---|---:|---:|---:|---:|
| A. As run | 29,343 | −₹6,31,513 | −21.52 | −₹78,939 |
| B. End the fee waiver, keep 16 stores | 27,309 | −₹3,68,029 | −13.48 | −₹46,004 |
| C. B + nights only in Bengaluru and Mumbai | 17,773 | +₹69,344 | +3.90 | +₹8,668 |
| D. B + Gurugram/Hyderabad at 2 stores each, all demand kept | 27,309 | +₹1,47,171 | +5.39 | +₹18,396 |
| D′. Same, 80% of demand kept | 25,402 | +₹28,566 | +1.12 | +₹3,571 |

Scenario D is an assumption, not a measurement: it needs a test.

**Two checks on the conclusion**

- *Is night demand incremental, or stolen from the day?* Incremental. Day orders ran at 17,907 a week before launch and 18,048 after; late-evening (22:00 to 24:00) orders 1,815 and 1,832. So the fair comparison is night margin versus zero, not versus a day order.
- *Refunds.* The brief's margin definition excludes refunds, so the answer table does too. Refunds are higher at night (2.72% of GMV vs 1.81%). If a refund costs only the lost goods margin, night margin becomes −₹24.36; if the whole refund is written off, −₹34.44.

---

## 3. Experiment readout (M4)

**Design.** 42,000 customers were randomised on 28 September: 21,098 to free night delivery (₹0) and 20,902 to control (₹25 night fee). Analysis is intention-to-treat on a per-customer table with zeros included, because the customer is the unit of randomisation. Order-level metrics (AOV, margin per order) are ratios of per-customer sums; their CIs come from a bootstrap over customers (2,000 resamples) and p-values from the delta method, so repeat orders by the same customer are not treated as independent.

### 3.1 Randomisation check

| Check | Free delivery | Control | p |
|---|---:|---:|---:|
| Users (expected 50/50) | 21,098 | 20,902 | 0.34 |
| City mix | | | 0.49 |
| Pre-launch orders per user (8 wk) | 3.408 | 3.414 | 0.83 |
| Pre-launch GMV per user | ₹1,962 | ₹1,973 | 0.53 |
| Pre-launch margin per user | ₹331 | ₹334 | 0.48 |
| Tenure at launch (days) | 253.6 | 256.6 | 0.009 |
| Share active before launch | 86.8% | 85.8% | 0.002 |

No sample-ratio mismatch, and the groups match on city and on pre-launch spend. Two covariates differ by more than chance would suggest: tenure (3 days, standardised difference 0.03) and share active pre-launch (1 point). Both are tiny in size. To be safe, the main effects were re-estimated with tenure, pre-launch activity, pre-launch orders and city as controls; nothing moved (frequency effect 0.0969 vs 0.0966 unadjusted; total-margin effect −₹7.12 vs −₹7.47).

### 3.2 Effects over 8 weeks

| Metric | Free | Control | Difference [95% CI] | Lift [95% CI] | p |
|---|---:|---:|---|---|---:|
| **Conversion:** users with ≥1 night order | 21.53% | 21.18% | +0.35 pt [−0.45, +1.14] | +1.7% [−2.1, +5.5] | 0.38 |
| **Frequency:** night orders per assigned user | 0.7467 | 0.6501 | +0.097 [0.067, 0.126] | **+14.9% [10.1, 19.8]** | <0.0001 |
| Night orders per night buyer | 3.47 | 3.07 | +0.40 [0.33, 0.47] | +13.0% [10.6, 15.4] | <0.0001 |
| Night repeat rate (2+ of buyers) | 88.1% | 83.3% | +4.9 pt [3.4, 6.3] | +5.8% | <0.0001 |
| **AOV:** GMV per night order | ₹475.54 | ₹474.54 | +₹0.99 [−4.21, +6.45] | +0.2% [−0.9, +1.4] | 0.71 |
| **Margin** per night order (before store cost) | ₹37.26 | ₹61.99 | −₹24.73 [−25.87, −23.53] | −39.9% | <0.0001 |
| Night margin per assigned user | ₹27.82 | ₹40.30 | −₹12.48 [−14.12, −10.80] | −31.0% [−34.2, −27.5] | <0.0001 |
| Day orders per user (cannibalisation) | 3.454 | 3.421 | +0.033 [−0.025, +0.092] | +1.0% | 0.28 |
| 22:00–24:00 orders per user (timing shift) | 0.351 | 0.347 | +0.004 [−0.008, +0.016] | +1.1% | 0.55 |
| **Total margin per user, night + day** | ₹364.37 | ₹371.84 | **−₹7.47 [−13.98, −0.92]** | −2.0% [−3.7, −0.3] | 0.02 |

Conversion, frequency, AOV and night margin per user were the four primary metrics; frequency and margin survive a Holm correction (both p < 0.0001), conversion and AOV do not (0.75).

**Reading.** Free delivery did not bring new people to night ordering and did not change basket size. It made existing night buyers order more often. Each of those orders earned ₹25 less. Store cost is excluded from the margin comparison because it is the same fixed cost whichever arm an order comes from. For the waiver to pay for itself it would need a lift of 61.99 ÷ 37.26 − 1 = **66%**; it delivered 15%.

### 3.3 Novelty effect

![Novelty](figures/novelty.png)

| Week since launch | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Lift in night orders per user | +36.6% | +27.2% | +12.0% | +14.4% | +10.2% | +12.5% | +7.5% | 0.0% |
| 95% CI low | +27.0 | +18.2 | +4.1 | +6.2 | +2.2 | +4.5 | −0.4 | −7.2 |
| 95% CI high | +46.9 | +36.8 | +20.6 | +23.2 | +18.8 | +21.1 | +15.9 | +7.7 |

The lift decays steadily. In a customer-week regression with standard errors clustered on customer, the treatment effect falls by 0.0034 orders per user per week (95% CI −0.0043 to −0.0025, p < 0.0001) from a week-1 effect of 0.024. First four weeks: +22.4% [16.6, 28.4]. Last four: +7.5% [2.4, 12.8]. Last two: +3.7% [−2.2, +9.9], not distinguishable from zero. The 8-week average of +14.9% therefore overstates what free delivery is worth from here on.

By city the 8-week lift ranges from +10% (Hyderabad, Bengaluru) to +22% (Gurugram); the intervals overlap and the experiment was not powered to separate them.

### 3.4 Could this result be wrong?

- **The week-8 zero is one week.** The honest statement is the last-two-weeks interval: the lasting lift is somewhere between −2% and +10%. The decision does not depend on where in that range it falls, because break-even needs 66%.
- **Part of the convergence is control drifting up** (0.079 to 0.084 orders per user per week; trend p = 0.12). If control users were learning the night habit on their own, that is still not an argument for the waiver.
- **Small covariate imbalance** (section 3.1). Adjusting for it changes nothing.
- **Interference.** Both arms share the same stores and riders. If free-arm demand lengthened delivery times for control at peak, control would be depressed and the lift overstated. Night on-time is 80%, so capacity does not look binding, but this was not tested directly.
- **The control is ₹25, not ₹15.** The experiment measures ₹0 against ₹25. It says nothing about a ₹15 night fee.
- **Margin excludes refunds and any lifetime value beyond 8 weeks.** Refund rates are the same in both arms (2.70% vs 2.73%). No daytime spillover was found (section 4.1), which limits the lifetime-value argument.
- **CUPED was tried and did not help** (variance reduction 0.01%): pre-launch day ordering does not predict night ordering, and there was no pre-launch night behaviour to use.

---

## 4. Bonus

### 4.1 Do night users order more during the day too?

No. Of 42,000 customers, 8,968 placed a night order.

| Segment | Users | Day orders/week before launch | Day orders/week after launch | Change |
|---|---:|---:|---:|---:|
| Night users | 8,968 | 0.432 | 0.430 | −0.002 |
| Day-only users | 33,032 | 0.425 | 0.430 | +0.005 |

- Naive comparison after launch: gap of 0.0002 day orders a week (p = 0.96).
- Difference-in-differences against each group's own pre-launch level: −0.007 a week (95% CI −0.014 to +0.001, p = 0.09). If anything slightly negative, not positive.
- No dose-response: customers with 7+ night orders show the same day-order change as those with one.
- Causal check using the experiment: the free arm was pushed into 0.097 extra night orders per user at random. Their day orders differ by +0.033 (CI −0.026 to +0.091). Not significant, and the implied effect (0.34 day orders per extra night order, CI −0.27 to +0.94) is too imprecise to support a habit claim.

Night users were not heavier day users before launch and did not become so afterwards. Night ordering is an add-on occasion, which is why day volume did not fall, but it does not create daytime value.

### 4.2 Four-week night demand forecast

56 days of history per city. Four models were compared in a rolling-origin backtest (train on the first 28, 35 and 42 days; forecast the next 14):

| Model | WAPE | Error on the 14-day total | Bias |
|---|---:|---:|---:|
| **Mean of last 14 days** | **6.95%** | **2.35%** | +0.65% |
| Holt damped trend | 7.50% | 3.10% | −1.02% |
| Novelty-decay model (control flat, free-arm lift decaying) | 7.70% | 3.68% | −2.56% |
| Seasonal naive (same weekday last week) | 9.20% | 2.61% | −0.05% |

The simplest model won, which makes sense: there is no weekday pattern in night orders (4,076 to 4,308 per weekday over 8 weeks) and the novelty decay has largely played out. Forecast for 23 November to 20 December:

| | All cities | Bengaluru | Mumbai | Gurugram | Hyderabad |
|---|---:|---:|---:|---:|---:|
| Night orders per week | 3,553 | 1,199 | 1,110 | 641 | 604 |
| Per store-night | 31.7 | 42.8 | 39.6 | 22.9 | 21.6 |

Total about 14,210 orders in 28 days (last 28 days actual: 14,280). The daily 80% interval is roughly ±31 orders on a base of 508. Caveats: the forecast assumes the current fee mix; it carries no festival or year-end seasonality because the history has none; if the waiver ends, expect about 3,414 a week (control-arm run rate), a 4% drop.

### 4.3 Ask the data

The dashboard has an "Ask the data" tab: a plain-English question is translated to SQL by transparent rules, run on the cleaned table, and the SQL is shown and editable. It is deliberately not an LLM, so it cannot invent a number.

---

## 5. AI judgment (M7)

I built this with Claude Code as a pair: I set the brief, the definitions and the decisions; it wrote most of the SQL, Python and first drafts.

**Where it helped**

- Profiling speed: one pass produced the format census that exposed the `Z`-suffix timestamps, the 13 city spellings, the `-R` refund ids and the test customer.
- Boilerplate with real statistical content: the customer-level bootstrap, delta-method standard errors for ratio metrics, the clustered customer-week regression for the novelty trend.
- The dashboard and the rule-based question-to-SQL translator.

**How I checked it**

- *A second implementation.* `tests/test_pipeline.py` recomputes the 12 answers in pandas straight from the raw CSV, sharing no code with the SQL pipeline. All agree to the paisa.
- *Invariants that only hold if the cleaning is right:* zero night orders before launch, zero orders between 04:00 and 06:00, order city = store city = customer city, store-cost allocation reconciling exactly to 16 × 56 × ₹2,300, every refund matching one order.
- *Reading the SQL* for each of the 12 answers against the wording in `questions.md`, particularly the denominators (Q12 uses all assigned users, not buyers).

**Where it was wrong**

1. **Duplicates (the one that would have cost marks).** Its first duplicate check was `SELECT DISTINCT *`, which reports 1,133 duplicate rows. The right answer is 3,702. The other 2,569 are the same order exported by both systems with a different timestamp format and sometimes a different city spelling, so they are not byte-identical. It only became visible by counting rows per `order_id`, and the fix was to de-duplicate after normalising, not before.
2. **Silent timestamp parsing.** The first load let DuckDB infer column types. It parsed the mixed column as a time-zone-aware timestamp, which would have converted values using the machine's local zone with no error. It was caught only because a later `LIKE '%Z'` failed on a non-text column. The pipeline now loads every column as text and converts explicitly.
3. **Which way the time-zone error cuts.** Its first write-up of the UTC issue said "evening orders become fake night orders". It is the other way round: a UTC stamp read as IST is 5.5 hours early, so it is 05:30 to 09:30 IST morning orders that masquerade as night orders, and real night orders that look like the previous evening. The count (15,484) was right; the explanation was wrong, and I would have repeated it in the walkthrough.
4. **A model it expected to win, lost.** It proposed a "novelty-decay" forecast built on the experiment finding. The backtest says a plain 14-day mean is better. The report keeps the result rather than the story.
5. **CUPED.** Suggested as standard practice for variance reduction; here it reduced variance by 0.01%. Reported as tried and useless rather than left in to look sophisticated.
