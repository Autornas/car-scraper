#!/usr/bin/env python3
"""
autoplius_stats.py — price every car in the database (the "report build").

Reads `data/autoplius.db`, fits the price model and saves, per car, its
expected price, p10-p90 range, likely sale price and verdict to the
priced_cars table (collectors/priced.py), which the website shows:
  * group baselines (median / p25 / p75), by GENERATION *and year band*
  * a pooled LightGBM price model with a p10-p90 range per car
  * cars whose asking price has been cut  (uses price_history)
  * how fast cars disappear = sold          (uses first_seen / last_seen)
It also writes data/candidates.txt, the unread candidates whose ads the
next update reads, and saves the price model the watcher prices new ads with.

    python scripts/autoplius_stats.py
    python scripts/autoplius_stats.py --min-n 10 --bucket 3

Generations
-----------
The editable generation table is stored in `data/generations.json`. It is a
best-effort list, boundary years are approximate (autoplius reports first
registration, which can lag production by a year), and your corrections make
every baseline tighter. Models with no entry fall back to year bands alone.

Grouping
--------
A generation is not a baseline on its own. Passat B8 runs 2014-2022 and its
median price goes from EUR 5,350 to EUR 16,500 across that span, so comparing
every B8 against one number just ranks them by age. Cars are therefore grouped
by generation AND a year band (--bucket), with thin bands merged into their
neighbour until each group clears --min-n.

These are ASKING prices, not sale prices, and nothing here can see damage,
trim, or service history.
"""

import argparse
import json
import math
import re
import sqlite3
import statistics
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from collectors import priced
from collectors.dupes import find_duplicates, save_duplicates
from collectors.verdicts import (FAKE_PRICE_FLAGS, IMPLAUSIBLE_SHARE, MIN_MODEL_CARS,
                                 TOO_CHEAP_FLAG, VERDICTS, classify, country_flags,
                                 label_agrees, load_labels, text_flags, too_cheap)
from collectors.store import Store
from settings import SETTINGS, project_path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = project_path(SETTINGS["paths"]["data_dir"])
CFG = SETTINGS["report"]

DEF_MIN_PRICE, DEF_MAX_PRICE = 100, 500_000
MIN_YEAR, MAX_YEAR = 1950, datetime.now().year + 2

# Smallest group that gets its own price model. Below this the median is both
# safer and, on held-out cars, usually better.
MIN_FIT_N = 25

# Mileage that no odometer can honestly hold. Both are needed: MAX_KM catches
# 999999-style placeholders, MAX_KM_PER_YEAR catches a 2026 car with 308,000 km.
# Failing either drops the mileage only — the price is still a usable data point.
MAX_KM = 900_000
MAX_KM_PER_YEAR = 100_000
# ... and too little: a 2004 Volvo with "326 km" (326,000 typed in thousands)
# was priced like a car nobody had driven. Cars older than MIN_KM_AGE years
# with under MIN_KM_PER_YEAR per year of age have their mileage treated as
# unknown. Real garage queens (a 1991 cabrio at 30,000 km) stay above it.
MIN_KM_AGE = 3
MIN_KM_PER_YEAR = 1_000


def implausibly_low_km(km, age):
    """A mileage no car of this age (years) honestly shows."""
    return bool(km) and age > MIN_KM_AGE and km < MIN_KM_PER_YEAR * age

# Starter generation table. Each entry: [year_the_generation_STARTED, name].
# A car is assigned the latest generation whose start year <= its year.
STARTER_GENERATIONS = {
    "bmw": {
        "316|318|320|323|325|328|330|335|340": [
            [1990, "E36"], [1998, "E46"], [2005, "E90"], [2012, "F30"], [2019, "G20"]],
        "518|520|523|525|528|530|535|540|545|550": [
            [1995, "E39"], [2003, "E60"], [2010, "F10"], [2017, "G30"]],
        "630|635|640|645|650": [[2003, "E63"], [2011, "F12"], [2018, "G32"]],
        "730|735|740|745|750": [[1994, "E38"], [2001, "E65"], [2008, "F01"], [2015, "G11"]],
        "x3": [[2003, "E83"], [2010, "F25"], [2017, "G01"]],
        "x5": [[1999, "E53"], [2006, "E70"], [2013, "F15"], [2018, "G05"]],
        "x6": [[2008, "E71"], [2014, "F16"], [2019, "G06"]],
    },
    "audi": {
        "a3": [[1996, "8L"], [2003, "8P"], [2012, "8V"], [2020, "8Y"]],
        "a4|s4": [[1994, "B5"], [2000, "B6"], [2004, "B7"], [2007, "B8"], [2015, "B9"]],
        "a5|s5|a5-sportback": [[2007, "8T"], [2016, "F5"]],
        "a6|s6": [[1997, "C5"], [2004, "C6"], [2011, "C7"], [2018, "C8"]],
        "a8": [[1994, "D2"], [2002, "D3"], [2010, "D4"], [2017, "D5"]],
        "q5": [[2008, "8R"], [2017, "FY"]],
        "q7": [[2005, "4L"], [2015, "4M"]],
    },
    "volkswagen|vw": {
        "golf": [[1997, "Mk4"], [2003, "Mk5"], [2008, "Mk6"], [2012, "Mk7"], [2019, "Mk8"]],
        "passat": [[1996, "B5"], [2005, "B6"], [2010, "B7"], [2014, "B8"], [2023, "B9"]],
        "polo": [[1994, "6N"], [2001, "9N"], [2009, "6R"], [2017, "AW"]],
        "touareg": [[2002, "7L"], [2010, "7P"], [2018, "CR"]],
        "tiguan": [[2007, "5N"], [2016, "AD"], [2024, "Mk3"]],
    },
    "mercedes-benz|mercedes": {
        "c160|c180|c200|c220|c230|c250|c270|c280|c300|c320|c350": [
            [2000, "W203"], [2007, "W204"], [2014, "W205"], [2021, "W206"]],
        "e200|e220|e250|e270|e280|e300|e320|e350|e400": [
            [1995, "W210"], [2002, "W211"], [2009, "W212"], [2016, "W213"]],
        "s320|s350|s400|s500": [[1998, "W220"], [2005, "W221"], [2013, "W222"]],
        "ml250|ml270|ml280|ml320|ml350": [[1997, "W163"], [2005, "W164"], [2011, "W166"]],
    },
    "skoda": {
        "octavia": [[1996, "Mk1"], [2004, "Mk2"], [2012, "Mk3"], [2019, "Mk4"]],
        "superb": [[2001, "Mk1"], [2008, "Mk2"], [2015, "Mk3"], [2023, "Mk4"]],
        "fabia": [[1999, "Mk1"], [2007, "Mk2"], [2014, "Mk3"], [2021, "Mk4"]],
    },
    "opel": {
        "astra": [[1998, "G"], [2004, "H"], [2009, "J"], [2015, "K"], [2021, "L"]],
        "insignia": [[2008, "A"], [2017, "B"]],
        "vectra": [[1995, "B"], [2002, "C"]],
        "zafira": [[1999, "A"], [2005, "B"], [2011, "C"]],
    },
    "toyota": {
        "avensis": [[1997, "T220"], [2003, "T250"], [2009, "T270"]],
        "corolla": [[2001, "E120"], [2006, "E140"], [2013, "E170"], [2018, "E210"]],
        "rav4": [[2000, "XA20"], [2005, "XA30"], [2012, "XA40"], [2018, "XA50"]],
        "yaris": [[1999, "XP10"], [2005, "XP90"], [2011, "XP130"], [2020, "XP210"]],
    },
    "ford": {
        "focus": [[1998, "Mk1"], [2004, "Mk2"], [2011, "Mk3"], [2018, "Mk4"]],
        "mondeo": [[2000, "Mk3"], [2007, "Mk4"], [2014, "Mk5"]],
        "fiesta": [[2002, "Mk5"], [2008, "Mk6"], [2017, "Mk7"]],
    },
    "volvo": {
        "v70|s70": [[2000, "P2"], [2007, "P3"]],
        "v60|s60": [[2000, "P2"], [2010, "P3"], [2018, "SPA"]],
        "xc90": [[2002, "Mk1"], [2015, "Mk2"]],
        "xc60": [[2008, "Mk1"], [2017, "Mk2"]],
    },
    "nissan": {
        "qashqai": [[2006, "J10"], [2013, "J11"], [2021, "J12"]],
        "x-trail|xtrail": [[2001, "T30"], [2007, "T31"], [2013, "T32"]],
    },
    "renault": {
        "megane": [[2002, "Mk2"], [2008, "Mk3"], [2015, "Mk4"]],
        "laguna": [[2001, "Mk2"], [2007, "Mk3"]],
    },
    "peugeot": {
        "308": [[2007, "T7"], [2013, "T9"], [2021, "P5"]],
        "508": [[2010, "Mk1"], [2018, "Mk2"]],
    },
}


def pct(values, p):
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return float(s[0])
    k = (len(s) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return float(s[lo] + (s[hi] - s[lo]) * (k - lo))


def ols(X, y):
    """Least squares by normal equations + Gauss-Jordan. None if singular."""
    n, p = len(X), len(X[0])
    A = [[sum(X[i][a] * X[i][b] for i in range(n)) for b in range(p)]
         + [sum(X[i][a] * y[i] for i in range(n))] for a in range(p)]
    for col in range(p):
        piv = max(range(col, p), key=lambda r: abs(A[r][col]))
        if abs(A[piv][col]) < 1e-9:
            return None
        A[col], A[piv] = A[piv], A[col]
        for r in range(p):
            if r != col:
                f = A[r][col] / A[col][col]
                for cc in range(col, p + 1):
                    A[r][cc] -= f * A[col][cc]
    return [A[i][p] / A[i][i] for i in range(p)]


def _design(mem, y0, use_year):
    """Intercept + mileage, plus year only where the group actually spans years.
    At --bucket 1 a group is a single year, so that column would be constant and
    the normal equations singular; mileage alone still earns its keep there."""
    return [[1.0, c["mileage_km"] / 100_000] + ([float(c["year"] - y0)] if use_year else [])
            for c in mem]


def _abs_pct(pred_log, mem):
    return [abs(math.exp(p) - c["price_eur"]) / c["price_eur"] for p, c in zip(pred_log, mem)]


def fit_group(members, folds=5):
    """
    Fit log(price) ~ mileage + year inside one group, and keep the fit only where
    cross-validation shows it beating that same group's median.

    Stopping at two predictors is deliberate. Adding fuel and engine size lowers
    IN-SAMPLE error, which is why it looks tempting, but on held-out cars it
    loses: km+year scored 16.4% median error and beat the plain median in 35 of
    46 groups, against 16.8% (23/38) with fuel and 16.3% (15/31) with engine too.
    Groups here are too small to identify that many coefficients, so fuel and
    engine are reported as breakdowns instead of folded into the prediction.

    Folds are taken by position rather than at random so a rerun on unchanged
    data produces an identical report.
    """
    mem = [c for c in members if c["mileage_km"] and c["price_eur"] > 0]
    if len(mem) < MIN_FIT_N or len({c["mileage_km"] for c in mem}) < 5:
        return None
    y0 = min(c["year"] for c in mem)
    use_year = len({c["year"] for c in mem}) > 1
    logp = [math.log(c["price_eur"]) for c in mem]
    X = _design(mem, y0, use_year)

    fit_err, med_err = [], []
    for f in range(folds):
        tr = [i for i in range(len(mem)) if i % folds != f]
        te = [i for i in range(len(mem)) if i % folds == f]
        if len(tr) < 8 * len(X[0]) or not te:
            return None
        b = ols([X[i] for i in tr], [logp[i] for i in tr])
        if not b:
            return None
        te_mem = [mem[i] for i in te]
        fit_err += _abs_pct([sum(bi * xi for bi, xi in zip(b, X[i])) for i in te], te_mem)
        med_err += _abs_pct([statistics.median([logp[i] for i in tr])] * len(te), te_mem)

    cv_fit, cv_med = statistics.median(fit_err) * 100, statistics.median(med_err) * 100
    if cv_fit >= cv_med:                      # the median wins here; say so and move on
        return None
    b = ols(X, logp)
    if not b:
        return None
    pred = [sum(bi * xi for bi, xi in zip(b, row)) for row in X]
    mean_lp = statistics.mean(logp)
    ss_res = sum((a - p) ** 2 for a, p in zip(logp, pred))
    ss_tot = sum((a - mean_lp) ** 2 for a in logp)
    kms = [c["mileage_km"] for c in mem]
    return {
        "b0": b[0], "km": b[1], "yr": b[2] if use_year else 0.0, "y0": y0, "n": len(mem),
        "km_lo": min(kms), "km_hi": max(kms),
        "err": round(cv_fit, 1), "err_median": round(cv_med, 1),
        "r2": round(1 - ss_res / ss_tot, 2) if ss_tot else 0.0,
        # Readable slopes: what 100,000 km and one model year are worth here.
        "km_pct": round((math.exp(b[1]) - 1) * 100, 1),
        "yr_pct": round((math.exp(b[2]) - 1) * 100, 1) if use_year else None,
    }


def expected_price(fit, km, year):
    """Model price for one car. Mileage is clamped to the range the fit saw, so a
    freak odometer can never produce a freak expectation."""
    if not fit or not km:
        return None
    km = min(max(km, fit["km_lo"]), fit["km_hi"])
    return math.exp(fit["b0"] + fit["km"] * km / 100_000 + fit["yr"] * (year - fit["y0"]))


# --------------------------------------------------------------------------- #
# Pooled price model
# --------------------------------------------------------------------------- #
# One model over every car instead of one per group. The per-group fit above
# has to stop at km + year because a 40-car group can't identify more; a single
# gradient-boosted model sees all ~37k cars and can learn what power, gearbox,
# fuel, body and declared damage are worth, sharing what it learns across models.
#
# Three quantiles are fitted (10th / 50th / 90th percentile of log price), so
# every car gets a range, not just a point: a car under the 10th percentile is
# cheaper than 9 in 10 cars the model considers identical.
#
# Every car is priced OUT OF FOLD — by a model that never saw it. Trees fitted
# on a car will happily memorise its price, and then nothing looks cheap.
POOLED_QUANTILES = (0.1, 0.5, 0.9)
POOLED_CATEGORICAL = ("make_model", "gen_key", "fuel", "gearbox", "body", "source")
# What models saved before `source` existed were trained on.
LEGACY_FEATURES = ("make_model", "gen_key", "fuel", "gearbox", "body",
                   "year", "km", "engine", "kw", "dealer", "damaged")
POOLED_NUMERIC = ("year", "km", "engine", "kw", "dealer", "damaged")


def _float(value):
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return float("nan")


def gen_key(c):
    """Generation if known, otherwise the year band the report grouped it in."""
    return f"{c['make']}|{c['model']}|{c.get('gen') or c.get('band')}"


def pooled_features(cars, codes=None, features=None):
    """
    Feature matrix for the pooled model. `codes` maps each categorical feature's
    values to integers. Training builds it from the cars; scoring new ads must
    pass the training's codes back in, or "BMW" would mean a different number.
    `features` picks and orders the columns: a saved model must be fed exactly
    the columns it was trained on. Returns (X, names, codes).
    """
    import numpy as np
    raw = {
        "make_model": [f"{c['make']}|{c['model']}" for c in cars],
        "gen_key": [c.get("gen_key") or gen_key(c) for c in cars],
        "fuel": [c["fuel"] or None for c in cars],
        "gearbox": [c.get("gearbox") or None for c in cars],
        "body": [c.get("body") or None for c in cars],
        "source": [c.get("source") or None for c in cars],
    }
    if codes is None:
        codes = {name: {v: i for i, v in enumerate(sorted({v for v in raw[name] if v}))}
                 for name in POOLED_CATEGORICAL}
    columns = {}
    for name in POOLED_CATEGORICAL:
        known = codes.get(name, {})
        columns[name] = [known.get(v, float("nan")) if v else float("nan") for v in raw[name]]
    numeric = {
        "year": [c["year"] for c in cars],
        "km": [c["mileage_km"] if c["mileage_km"] else float("nan") for c in cars],
        "engine": [_float(c["engine_l"]) for c in cars],
        "kw": [c.get("power_kw") or float("nan") for c in cars],
        "dealer": [c.get("dealer") if c.get("dealer") is not None else float("nan")
                   for c in cars],
        "damaged": [1 if c.get("suspect_declared") else
                    (0 if c.get("damaged") == 0 else float("nan")) for c in cars],
    }
    columns.update(numeric)
    names = list(features or (*POOLED_CATEGORICAL, *POOLED_NUMERIC))
    return np.array([columns[n] for n in names], dtype=float).T, names, codes


POOLED_PARAMS = dict(objective="quantile", learning_rate=0.05, num_leaves=63,
                     min_data_in_leaf=15, bagging_fraction=0.8, bagging_freq=1,
                     feature_fraction=0.9, cat_smooth=10, min_data_per_group=20,
                     deterministic=True, verbose=-1)
POOLED_ROUNDS = 500


def fit_pooled(cars, folds=5, seed=7, save_dir=None):
    """Out-of-fold p10 / p50 / p90 for every car. Returns a summary dict, or None
    when lightgbm is not installed (the per-group baselines are used instead).

    With `save_dir`, also fits the same three quantiles on ALL cars and saves
    them there (see PriceModel), so the watcher can price a new ad the moment
    it appears without refitting anything."""
    try:
        import lightgbm as lgb
        import numpy as np
    except ImportError:
        return None
    X, names, codes = pooled_features(cars)
    y = np.log(np.array([c["price_eur"] for c in cars], dtype=float))
    # Group price outliers (parts cars, typos, lease figures) don't teach the
    # model anything about what a car is worth; they are still priced below.
    train_ok = np.array([not c.get("price_outlier") for c in cars])
    # (Duplicates of a car on another site never get here: merge_duplicates
    # removed them, so each car is learned from once.)
    # Fold by a stable hash of the id, so a rerun on unchanged data is identical.
    fold = np.array([int(c["id"]) % folds if str(c["id"]).isdigit()
                     else hash(c["id"]) % folds for c in cars])
    params = {**POOLED_PARAMS, "seed": seed}
    cat_idx = [names.index(n) for n in POOLED_CATEGORICAL]
    pred = np.full((len(cars), len(POOLED_QUANTILES)), np.nan)
    for f in range(folds):
        tr, te = (fold != f) & train_ok, fold == f
        data = lgb.Dataset(X[tr], y[tr], categorical_feature=cat_idx, free_raw_data=False)
        for qi, q in enumerate(POOLED_QUANTILES):
            model = lgb.train({**params, "alpha": q}, data, num_boost_round=POOLED_ROUNDS)
            pred[te, qi] = model.predict(X[te])
    pred.sort(axis=1)                     # quantile crossing: keep lo <= mid <= hi
    clean = train_ok & np.array([not c["suspect"] for c in cars])
    # Quantile trees under-cover on unseen cars (~72% inside p10-p90, not 80%).
    # Shift each bound by the out-of-fold miss at its own quantile, so that on
    # clean cars exactly 10% really sit under "lo" and 10% over "hi".
    shift_lo = float(np.quantile((y - pred[:, 0])[clean], POOLED_QUANTILES[0]))
    shift_hi = float(np.quantile((y - pred[:, 2])[clean], POOLED_QUANTILES[2]))
    pred[:, 0] += shift_lo
    pred[:, 2] += shift_hi
    lo, mid, hi = np.exp(pred[:, 0]), np.exp(pred[:, 1]), np.exp(pred[:, 2])
    lo, hi = np.minimum(lo, mid), np.maximum(hi, mid)
    for c, a, b, d in zip(cars, lo, mid, hi):
        c["p_lo"], c["p_mid"], c["p_hi"] = float(a), float(b), float(d)
        # Under 30% of expected is a lease payment, a deposit, a typo or a parts
        # car — not a discount. Groups too small for an IQR fence never caught
        # these, so the model does it for every car.
        if c["price_eur"] < IMPLAUSIBLE_SHARE * b:
            c["price_outlier"] = True

    price = np.exp(y)
    err = np.abs(mid - price) / price
    inside = (price >= lo) & (price <= hi)
    summary = {
        "n": len(cars), "folds": folds,
        "err": round(float(np.median(err[clean])) * 100, 1),
        "coverage": round(float(inside[clean].mean()) * 100, 1),
        "features": list(names),
        "filled": {n: int(np.isfinite(X[:, i]).sum()) for i, n in enumerate(names)},
    }

    if save_dir is not None:
        full = lgb.Dataset(X[train_ok], y[train_ok], categorical_feature=cat_idx,
                           free_raw_data=False)
        boosters = [lgb.train({**params, "alpha": q}, full, num_boost_round=POOLED_ROUNDS)
                    for q in POOLED_QUANTILES]
        # A new ad has no report band yet; it gets the key its make/model/year
        # was trained under.
        year_keys = {f"{c['make']}|{c['model']}|{c['year']}": gen_key(c) for c in cars}
        # how many cars each make/model was learned from (PriceModel.knows)
        model_counts = defaultdict(int)
        for c, ok in zip(cars, train_ok):
            if ok:
                model_counts[f"{c['make']}|{c['model']}"] += 1
        PriceModel(boosters, codes, shift_lo, shift_hi, year_keys,
                   {"trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "n": int(train_ok.sum()), "err": summary["err"],
                    "model_counts": dict(model_counts)}, names).save(save_dir)
        summary["saved"] = str(save_dir)
    return summary


class PriceModel:
    """
    The pooled model fitted on every car, saved to disk by autoplius_stats.py:

        data/price_model/q10.txt, q50.txt, q90.txt   LightGBM boosters
        data/price_model/meta.json                   category codes, range
                                                     calibration, year -> key

        model = PriceModel.load(DATA_DIR / "price_model")    # None if absent
        lo, mid, hi = model.price(car)                        # car = listing dict
    """
    FILES = ("q10.txt", "q50.txt", "q90.txt")

    def __init__(self, boosters, codes, shift_lo, shift_hi, year_keys, info, features=None):
        self.boosters, self.codes = boosters, codes
        self.features = list(features or LEGACY_FEATURES)
        self.shift_lo, self.shift_hi = shift_lo, shift_hi
        self.year_keys, self.info = year_keys, info

    def save(self, directory):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        for booster, name in zip(self.boosters, self.FILES):
            booster.save_model(str(directory / name))
        (directory / "meta.json").write_text(json.dumps({
            "codes": self.codes, "shift_lo": self.shift_lo, "shift_hi": self.shift_hi,
            "year_keys": self.year_keys, "info": self.info, "features": self.features,
            "quantiles": list(POOLED_QUANTILES)}), encoding="utf-8")

    @classmethod
    def load(cls, directory):
        directory = Path(directory)
        try:
            import lightgbm as lgb
            meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
            boosters = [lgb.Booster(model_file=str(directory / n)) for n in cls.FILES]
        except (ImportError, OSError, ValueError):
            return None
        return cls(boosters, meta["codes"], meta["shift_lo"], meta["shift_hi"],
                   meta["year_keys"], meta.get("info", {}), meta.get("features"))

    def knows(self, car, min_cars=MIN_MODEL_CARS):
        """Whether this make/model was learned from at least `min_cars` cars.
        For one it saw fewer times, or never, the price is a guess from
        unrelated cars and must not drive a verdict. (A model saved before the
        counts were kept only knows whether the make/model was there at all.)"""
        key = f"{car['make']}|{car['model']}"
        counts = self.info.get("model_counts")
        if counts is None:
            return key in self.codes["make_model"]
        return counts.get(key, 0) >= min_cars

    def price(self, car):
        """(lo, mid, hi) in EUR for one listing dict, or None without a year."""
        import numpy as np
        if not car.get("year"):
            return None
        car = dict(car)
        car.setdefault("gen_key", self.year_keys.get(
            f"{car['make']}|{car['model']}|{car['year']}"))
        X, _, _ = pooled_features([car], self.codes, self.features)
        lo, mid, hi = sorted(float(b.predict(X)[0]) for b in self.boosters)
        lo, mid, hi = (float(np.exp(lo + self.shift_lo)), float(np.exp(mid)),
                       float(np.exp(hi + self.shift_hi)))
        return min(lo, mid), mid, max(hi, mid)


def spark(prices, bins=12):
    """Coarse price histogram (0-100 per bin) for the inline distribution bar.
    Two humps here mean the group is really two different cars."""
    lo, hi = pct(prices, 0.02), pct(prices, 0.98)
    if hi is None or hi <= lo:
        return []
    counts = [0] * bins
    for p in prices:
        counts[min(bins - 1, max(0, int((p - lo) / (hi - lo) * bins)))] += 1
    top = max(counts)
    return [round(c / top * 100) for c in counts] if top else []


def breakdown(members, key, min_n=3, limit=6):
    """Median price per fuel / engine size. Descriptive only — see fit_group for
    why these are not predictors."""
    per = defaultdict(list)
    for c in members:
        if c[key]:
            per[c[key]].append(c["price_eur"])
    rows = [{"k": str(k), "n": len(v), "median": round(statistics.median(v))}
            for k, v in per.items() if len(v) >= min_n]
    return sorted(rows, key=lambda r: -r["n"])[:limit]


def ensure_generations(path):
    p = Path(path)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            sys.exit(f"{path} is not valid JSON ({exc}). Fix or delete it.")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(STARTER_GENERATIONS, indent=2), encoding="utf-8")
    print(f"Wrote a starter generation table to {p.resolve()}")
    print("  Edit it to correct boundaries - models not listed use year bands.\n")
    return STARTER_GENERATIONS


def compile_generations(table):
    out = []
    for make_pat, models in table.items():
        for model_pat, gens in models.items():
            out.append((re.compile(f"^({make_pat})$", re.I),
                        re.compile(f"^({model_pat})$", re.I),
                        sorted(gens, key=lambda g: g[0])))
    return out


def generation_for(make, model, year, compiled):
    for make_re, model_re, gens in compiled:
        if make_re.match(make or "") and model_re.match(model or ""):
            name = None
            for start, gen in gens:
                if year >= start:
                    name = gen
                else:
                    break
            return name
    return None


def parse_ts(value):
    """Always returns an aware datetime, so rows written by different tools mix."""
    if not value:
        return None
    try:
        ts = datetime.fromisoformat(value)
    except ValueError:
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def load(db_path, compiled, min_price, max_price):
    if not Path(db_path).exists():
        sys.exit(f"No database at {db_path}. Run scripts/scrape.py first.")
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    # Everything is fetched, including rows we will drop, so the skip counts below
    # describe the whole table rather than only what the WHERE clause let through.
    listing_columns = {
        row[1] for row in con.execute("PRAGMA table_info(listings)")
    }
    # Columns added by later versions of the scraper read as NULL on an
    # older database, so the report still builds before it is re-scraped.
    optional = ("description", "description_checked_at", "power_kw", "gearbox",
                "body", "location", "dealer", "damaged", "damage_type", "reg_country",
                "removed_at")
    extra_columns = ", ".join(
        name if name in listing_columns else f"NULL AS {name}" for name in optional)
    rows = con.execute(f"""SELECT source, id, make, model, title, year, price_eur, mileage_km,
                                  fuel, engine_l, link, first_seen, last_seen, seen_count,
                                  {extra_columns}
                           FROM listings""").fetchall()
    # Only the FIRST recorded price is ever used. SQLite takes the bare price_eur
    # from the same row that produced MIN(seen_at), so this needs no sort.
    first_price = {(r[0], r[1]): r[3] for r in
                   con.execute("SELECT source, id, MIN(seen_at), price_eur "
                               "FROM price_history GROUP BY source, id")}
    con.close()

    skipped = defaultdict(int)
    cars = []
    this_year = datetime.now().year
    for r in rows:
        if r["price_eur"] is None:
            skipped["no price"] += 1
            continue
        if r["year"] is None:
            skipped["no year"] += 1
            continue
        if not (min_price <= r["price_eur"] <= max_price):
            skipped["price out of range"] += 1
            continue
        if not (MIN_YEAR <= r["year"] <= MAX_YEAR):
            skipped["year out of range"] += 1
            continue
        c = dict(r)

        km = c["mileage_km"]
        if km is not None and km > 0:
            age = max(1, this_year - c["year"])
            if km > MAX_KM or km / age > MAX_KM_PER_YEAR or implausibly_low_km(km, age):
                c["mileage_km"] = None
                skipped["impossible mileage"] += 1
        elif km is not None and km <= 0:
            c["mileage_km"] = None

        c["gen"] = generation_for(c["make"], c["model"], c["year"], compiled)

        # Declared = the site's own defect filter or the ad's "Defektai" row.
        # Keyword flags come from the seller's text and are only as complete as
        # the descriptions fetched, so they mark cars but never feed the model.
        c["suspect_declared"] = bool(c["damaged"] == 1 or c["damage_type"])
        c["flags"] = list(dict.fromkeys(
            ([c["damage_type"] or "declared defect"] if c["suspect_declared"] else [])
            + text_flags(c["title"], c["description"])
            + country_flags(c.get("reg_country"))))
        c["suspect"] = bool(c["flags"])

        first = first_price.get((c["source"], c["id"]), c["price_eur"])
        c["first_price"] = first
        c["drop_pct"] = round((first - c["price_eur"]) / first * 100, 1) \
            if first and first > c["price_eur"] else 0.0
        cars.append(c)
    return cars, dict(skipped)


def assign_groups(cars, bucket, min_n):
    """
    Give every car a group key of generation + year band.

    A generation alone is too wide to compare against: Passat B8 spans 2014-2022
    and its median goes from EUR 5,350 to EUR 16,500 over that, so a single median
    would rank cars by age rather than by value. Bands start at --bucket years and
    are merged with the next band up whenever they are thinner than --min-n, which
    keeps the sparse tail years of a generation from becoming useless groups.
    """
    by_gen = defaultdict(list)
    for c in cars:
        by_gen[(c["make"], c["model"], c["gen"])].append(c)

    for (_, _, gen), members in by_gen.items():
        bands = defaultdict(list)
        for c in members:
            start = (c["year"] // bucket) * bucket if bucket > 1 else c["year"]
            bands[start].append(c)

        runs, run = [], []
        for start in sorted(bands):
            run.extend(bands[start])
            if len(run) >= min_n:
                runs.append(run)
                run = []
        if run:                       # thin tail: fold it into the band below
            if runs:
                runs[-1].extend(run)
            else:
                runs.append(run)

        for run in runs:
            years = [c["year"] for c in run]
            lo, hi = min(years), max(years)
            band = str(lo) if lo == hi else f"{lo}-{hi}"
            for c in run:
                c["band"] = band
                c["grp"] = f"{gen} {band}" if gen else band
    return cars


def model_scrape_times(db_path):
    """(source, make, model) -> when its last FULL scrape finished
    (models.last_scraped), under the canonical make/model listings use."""
    con = sqlite3.connect(db_path)
    try:
        out = {}
        for src, mk, md, ts in con.execute("""SELECT m.source, COALESCE(a.make, m.make), COALESCE(a.model, m.model),
                      m.last_scraped
               FROM models m LEFT JOIN model_aliases a
                 ON a.source = m.source AND a.site_make = m.make AND a.site_model = m.model"""):
            t = parse_ts(ts)
            if t and (out.get((src, mk, md)) is None or t > out[(src, mk, md)]):
                out[(src, mk, md)] = t
        return out
    except sqlite3.Error:
        return {}
    finally:
        con.close()


def mark_disappeared(cars, scraped):
    """
    A listing is treated as gone (sold or withdrawn) if its model's last full
    scrape finished more than an hour after the listing was last seen, i.e.
    that scrape walked the whole model and didn't find it.

    The reference is the full scrape (`scraped`, from the models table), never
    the newest listing: the watcher inserts single new ads at any time, and one
    fresh BMW 320 must not make every other BMW 320 look sold. Models only the
    watcher has seen have no full scrape, so nothing in them is marked gone.
    """
    for c in cars:
        seen = parse_ts(c["last_seen"])
        first = parse_ts(c["first_seen"])
        # sites searched per make (autogidas) record one "*" model per make
        ref = scraped.get((c["source"], c["make"], c["model"])) \
            or scraped.get((c["source"], c["make"], "*"))
        # gone: its model's full scrape no longer finds it, or its ad page
        # answered "not found" when we went to read it
        c["gone"] = bool(c.get("removed_at")) \
            or bool(seen and ref and (ref - seen).total_seconds() > 3600)
        # A listing seen in only ONE scrape carries no duration information:
        # first_seen == last_seen, so the difference is 0 however long it was
        # really up. Reporting that as "0 days listed" would turn ignorance into
        # a measurement, so it stays None and is excluded from the medians.
        c["days"] = round((seen - first).total_seconds() / 86400, 1) \
            if (seen and first and (c["seen_count"] or 0) >= 2) else None
    return cars


def mark_stale(cars, days, now=None):
    """
    A listing not seen by any scrape or watcher scan for more than `days` is
    STALE: maybe sold, maybe just not re-checked yet; its status is unknown.
    The nightly refresh re-scrapes every model about once a week, so a car
    that is still listed is normally seen at least that often. Gone listings
    (sold for certain) aren't counted as stale. Sets c["stale"] and
    c["seen_date"] (YYYY-MM-DD of the last sighting).
    """
    now = now or datetime.now(timezone.utc)
    for c in cars:
        seen = parse_ts(c["last_seen"])
        c["seen_date"] = seen.date().isoformat() if seen else ""
        c["stale"] = bool(seen and not c["gone"]
                          and (now - seen).total_seconds() > days * 86400)
    return cars


# Similar cars: what the report compares each car with, besides the model.
SIMILAR_YEARS = 1          # year +-1
SIMILAR_KM = 0.3           # mileage +-30% (when the car's mileage is known)
SIMILAR_MIN = 5            # fewer than this: too few to say anything
# The typical range shown is the 25th-75th percentile: half of identical cars
# sit inside it. The model gives p10 / p50 / p90 (the deal threshold stays at
# p10); assuming log prices spread normally, p25 lies this share of the way
# from p50 to p10: z(0.75) / z(0.90) = 0.6745 / 1.2816.
Q25_SHARE = 0.6745 / 1.2816


def typical_range(lo, mid, hi):
    """(p25, p75) from the model's (p10, p50, p90)."""
    if not (lo and mid and hi):
        return None, None
    return mid * (lo / mid) ** Q25_SHARE, mid * (hi / mid) ** Q25_SHARE


def attach_similar(cars, years=SIMILAR_YEARS, km_share=SIMILAR_KM, min_n=SIMILAR_MIN):
    """
    For every car, the asking prices of the most similar cars in the database:
    same make/model, year within `years`, mileage within `km_share` when known,
    same fuel when that still leaves `min_n`. Cars with a flag (damage, problem
    words) or a fake price are not used as comparisons. Sets c["similar"] to
    (n, how many are cheaper, median, p25, p75), or n = 0 with no similar car.
    The same comparison the watcher makes (collectors.watch.similar_prices).

    Similar cars that have left the sites (sold or withdrawn) are kept in
    that comparison with the last price they asked, and are also summed up on
    their own in c["sold_similar"]: (n, median last price), or None with none.
    """
    by_model = defaultdict(list)
    for c in cars:
        if c["price_eur"] and not c.get("suspect") and not c.get("price_outlier"):
            by_model[(c["make"], c["model"])].append(c)
    for c in cars:
        km, fuel = c.get("mileage_km"), c.get("fuel")
        near = [o for o in by_model.get((c["make"], c["model"]), ())
                if o is not c and abs(o["year"] - c["year"]) <= years
                and (not km or (o.get("mileage_km")
                                and km * (1 - km_share) <= o["mileage_km"] <= km * (1 + km_share)))]
        same_fuel = [o for o in near if fuel and o.get("fuel") == fuel]
        pool = same_fuel if len(same_fuel) >= min_n else near
        sold = [o["price_eur"] for o in pool if o.get("gone")]
        c["sold_similar"] = (len(sold), round(statistics.median(sold))) if sold else None
        prices = sorted(o["price_eur"] for o in pool)
        if not prices:
            c["similar"] = (0, 0, None, None, None)
            continue
        c["similar"] = (len(prices), sum(1 for x in prices if x < c["price_eur"]),
                        round(statistics.median(prices)), round(pct(prices, 0.25)),
                        round(pct(prices, 0.75)))
    return cars


# Likely sale price. The model learns ASKING prices; the cars that leave the
# sites (most likely sold) went at a lower last asking price than expected
# (0.81x with the first 104). Their median ratio, per expected-price band when
# a band has enough of them, turns "typical asking" into "likely sale".
SALE_MIN = 30              # fewer gone cars than this: no estimate
SALE_BANDS = (0, 2_000, 5_000, 15_000, 10**9)


def sale_ratios(cars, min_n=SALE_MIN, bands=SALE_BANDS):
    """{"all": (ratio, n), (lo, hi): (ratio, n), ...} from the cars that left
    the sites, or {} when too few have. Cars with a flag or a fake price are
    left out: their price says nothing about what a sound car sells for."""
    gone = [c for c in cars if c.get("gone") and c.get("p_mid") and c["price_eur"]
            and not c.get("suspect") and not c.get("price_outlier")]
    if len(gone) < min_n:
        return {}
    ratio = lambda rows: statistics.median(c["price_eur"] / c["p_mid"] for c in rows)
    table = {"all": (ratio(gone), len(gone))}
    for lo, hi in zip(bands, bands[1:]):
        rows = [c for c in gone if lo <= c["p_mid"] < hi]
        if len(rows) >= min_n:
            table[(lo, hi)] = (ratio(rows), len(rows))
    return table


def likely_sale(mid, table, sold_similar=None, min_sold=SIMILAR_MIN):
    """(likely sale price, how many sold cars it rests on) for an expected
    asking price, or (None, 0). With at least `min_sold` similar cars that
    already sold (sold_similar = (n, median last price)), their median last
    price is the answer: what cars just like this one really went for.
    Otherwise the expected price times the sold cars' usual ratio."""
    if sold_similar and sold_similar[0] >= min_sold:
        return sold_similar[1], sold_similar[0]
    if not mid or not table:
        return None, 0
    for band, (r, n) in table.items():
        if band != "all" and band[0] <= mid < band[1]:
            return mid * r, n
    r, n = table["all"]
    return mid * r, n


def merge_duplicates(cars, db_path):
    """
    The same car listed on two sites becomes one row: the cheaper listing
    stays (with the other attached as c["also"]), the other leaves the
    analysis, so it is neither counted twice in medians and the price model
    nor shown as a second "deal". Only listings still up are matched. The
    pairs are saved to the `duplicates` table for the dashboard and watcher.
    Returns (cars, number of pairs).
    """
    pairs = find_duplicates([c for c in cars if not c["gone"]])
    con = sqlite3.connect(db_path)
    try:
        save_duplicates(con, pairs)
    finally:
        con.close()
    hidden = set()
    for shown, other, _ in pairs:
        shown.setdefault("also", []).append(other)
        hidden.add(id(other))
    return [c for c in cars if id(c) not in hidden], len(pairs)


def build_groups(cars, min_n):
    buckets = defaultdict(list)
    for c in cars:
        buckets[(c["make"], c["model"], c["grp"])].append(c)

    groups = {}
    for key, members in buckets.items():
        if len(members) < min_n:
            continue
        # The fence goes in LOG space. Used prices are log-normal, so a symmetric
        # 1.5*IQR fence on raw euros is wrong in both directions: it over-trims the
        # expensive tail and its lower bound often lands below zero (Audi A4 B8:
        # -438 EUR), where it can never trim a 250 EUR parts car no matter how
        # absurd. In log space the same rule reads as a ratio and behaves.
        logs = [math.log(m["price_eur"]) for m in members]
        q1, q3 = pct(logs, 0.25), pct(logs, 0.75)
        iqr = q3 - q1
        lo_f, hi_f = math.exp(q1 - 1.5 * iqr), math.exp(q3 + 1.5 * iqr)
        # Trim members, not just prices, so a car excluded from its own group's
        # percentiles can be marked as such instead of quietly topping the
        # candidate list as a 90%-under-median "bargain".
        keep = [m for m in members if lo_f <= m["price_eur"] <= hi_f] or members
        inside = {id(m) for m in keep}
        for mm in members:
            mm["price_outlier"] = id(mm) not in inside
        kept = [m["price_eur"] for m in keep]
        miles = [m["mileage_km"] for m in members if m["mileage_km"]]
        years = [m["year"] for m in members]
        k25, k50, k75 = pct(kept, 0.25), statistics.median(kept), pct(kept, 0.75)
        err_median = round(statistics.median([abs(k50 - p) / p for p in kept]) * 100, 1)
        fit = fit_group(members)
        groups[key] = {
            "make": key[0], "model": key[1], "grp": key[2],
            "gen": members[0]["gen"] or "",
            "is_gen": bool(members[0]["gen"]),
            "band": f"{min(years)}-{max(years)}" if min(years) != max(years) else str(min(years)),
            # n counts every car in the group; the percentiles below are computed
            # after trimming price outliers, so n_stat is the sample behind them.
            "n": len(members),
            "n_stat": len(kept),
            "p25": round(k25),
            "median": round(k50),
            "p75": round(k75),
            "lo": min(kept), "hi": max(kept),
            "median_km": round(statistics.median(miles)) if miles else None,
            "spread": round((k75 - k25) / k50 * 100) if k50 else 0,
            # Typical error you accept by quoting the median as "the" price,
            # and the error of whichever baseline this group actually uses.
            "err_median": err_median,
            "err": fit["err"] if fit else err_median,
            "basis": "fit" if fit else "median",
            "fit": fit,
            "spark": spark(kept),
            "by_fuel": breakdown(members, "fuel"),
            "by_engine": breakdown(members, "engine_l"),
        }
    return groups


def sold_summary(cars, groups):
    """Do cars priced under their group median disappear faster? Ground truth."""
    cheap, dear = [], []
    for c in cars:
        if not c["gone"] or c["days"] is None:
            continue
        g = groups.get((c["make"], c["model"], c["grp"]))
        if not g:
            continue
        (cheap if c["price_eur"] < g["median"] else dear).append(c["days"])
    return {
        "gone": sum(1 for c in cars if c["gone"]),
        # Gone, but only ever seen once — we know they vanished, not how long
        # they were up. Counting them would report 0 days for every one.
        "unmeasured": sum(1 for c in cars if c["gone"] and c["days"] is None),
        "cheap_n": len(cheap), "dear_n": len(dear),
        "cheap_days": round(statistics.median(cheap), 1) if cheap else None,
        "dear_days": round(statistics.median(dear), 1) if dear else None,
    }


def verdict_summary(cars):
    """Per verdict: how many cars, how many you labelled, how many of those you
    agreed with, and how fast they disappeared (median days listed, measured
    cars only). The last is the market's own answer: real deals should go
    fastest."""
    rows = []
    for verdict in (*VERDICTS, None):
        members = [c for c in cars if c.get("verdict") == verdict]
        labelled = [c for c in members if c.get("label")]
        days = [c["days"] for c in members if c["gone"] and c["days"] is not None]
        rows.append({
            "verdict": verdict or "not a candidate", "n": len(members),
            "labelled": len(labelled),
            "agreed": sum(1 for c in labelled if label_agrees(c["label"], verdict)),
            "gone_n": len(days),
            "gone_days": round(statistics.median(days), 1) if days else None,
        })
    return rows


def main():
    # The report is ASCII-safe, but this console output is not, and a Windows
    # console defaults to cp1252 where the separators come out as "?".
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass

    ap = argparse.ArgumentParser(description="Price baselines from the scraped database")
    ap.add_argument("--db", default=str(project_path(SETTINGS["paths"]["database"])))
    ap.add_argument("--generations", default=str(DATA_DIR / "generations.json"))
    ap.add_argument("--bucket", type=int, default=CFG["bucket"], help="year band width within a generation")
    ap.add_argument("--min-n", type=int, default=CFG["min_n"], help="minimum cars per group")
    ap.add_argument("--min-price", type=int, default=DEF_MIN_PRICE,
                    help="ignore listings below this (parts cars, typos)")
    ap.add_argument("--max-price", type=int, default=DEF_MAX_PRICE)
    ap.add_argument("--no-pooled", action="store_true", default=not CFG["pooled"],
                    help="skip the pooled LightGBM model; use per-group baselines only")
    ap.add_argument("--candidates", type=int, default=CFG["candidates"],
                    help="how many unverified below-range cars to list for "
                         "description fetching (default 300)")
    ap.add_argument("--candidates-file", default=str(DATA_DIR / "candidates.txt"))
    args = ap.parse_args()

    bucket = max(1, args.bucket)
    min_n = max(1, args.min_n)

    Store(args.db).close()            # creates or upgrades the database layout
    compiled = compile_generations(ensure_generations(args.generations))
    cars, skipped = load(args.db, compiled, args.min_price, args.max_price)
    if not cars:
        sys.exit("No usable listings — scrape some data first.")
    cars = assign_groups(cars, bucket, min_n)
    cars = mark_disappeared(cars, model_scrape_times(args.db))
    cars = mark_stale(cars, CFG["stale_days"])
    cars, duplicates = merge_duplicates(cars, args.db)
    groups = build_groups(cars, min_n)
    sold = sold_summary(cars, groups)
    attach_similar(cars)

    pooled = None
    if not args.no_pooled:
        print(f"Fitting the pooled price model on {len(cars):,} cars "
              f"({len(POOLED_QUANTILES)} quantiles x 5 folds)...")
        pooled = fit_pooled(cars, save_dir=DATA_DIR / "price_model")
        if pooled is None:
            print("  lightgbm is not installed - using per-group baselines. "
                  "pip install lightgbm numpy", file=sys.stderr)

    cols = ["make", "model", "grp", "year", "price", "km", "fuel", "engine",
            "link", "kmr", "drop", "first", "days", "gone", "exp", "odd",
            "description", "description_checked",
            "lo", "hi", "kw", "gear", "body", "flags", "loc", "dealer", "src", "also",
            "aid", "verdict", "label", "stale", "seen", "q25", "q75", "sim", "sale", "sold"]
    con = sqlite3.connect(args.db)
    try:
        labels = load_labels(con)
    finally:
        con.close()
    prefix = "https://autoplius.lt/skelbimai/"
    sales = sale_ratios(cars) if pooled else {}
    # cars per make/model: a model seen too rarely gives no deal verdict
    per_model = defaultdict(int)
    for c in cars:
        if not c.get("price_outlier"):
            per_model[(c["make"], c["model"])] += 1
    packed = []
    for c in cars:
        g = groups.get((c["make"], c["model"], c["grp"]))
        kmr = round(c["mileage_km"] / g["median_km"], 2) \
            if (g and g["median_km"] and c["mileage_km"]) else None
        if pooled:
            exp, lo, hi = c["p_mid"], c["p_lo"], c["p_hi"]
        else:
            exp = expected_price(g["fit"], c["mileage_km"], c["year"]) if g else None
            lo = hi = None
        c["exp"], c["lo"] = exp, lo
        sim_n, sim_cheaper, sim_median, _, _ = c["similar"]
        # Nothing in the ad explains it, yet it costs half of what enough
        # similar cars ask: not a real price (as in the watcher).
        if not c["flags"] and too_cheap(c["price_eur"], sim_n, sim_median, SIMILAR_MIN):
            c["flags"] = [TOO_CHEAP_FLAG]
        c["verdict"] = classify(c["price_eur"], lo, exp, c["suspect_declared"], c["flags"],
                                read=bool(c.get("description_checked_at")),
                                outlier=bool(c.get("price_outlier")))
        # The model calls it cheap, but enough similar cars cost less: not a
        # candidate. (Cheapest quarter and 10% under their median, as in the
        # watcher's market_check.)
        if c["verdict"] in ("deal", "unchecked") and sim_n >= SIMILAR_MIN \
                and not (sim_cheaper <= 0.25 * sim_n and c["price_eur"] <= 0.9 * sim_median):
            c["verdict"] = None
        # Too few cars of this make/model for the model to price it: no verdict
        # that rests on its price (deal, unchecked, or "not a real price" for
        # being far under it). Damage and the ad's own words still count.
        if per_model[(c["make"], c["model"])] < MIN_MODEL_CARS and (
                c["verdict"] in ("deal", "unchecked")
                or (c["verdict"] == "not a real price"
                    and not set(c["flags"]) & FAKE_PRICE_FLAGS)):
            c["verdict"] = None
        q25, q75 = typical_range(lo, exp, c.get("p_hi") if pooled else None)
        sale = likely_sale(exp, sales, c.get("sold_similar"))[0]
        c["label"] = labels.get((c["source"], c["id"]))
        packed.append([
            c["make"], c["model"], c["grp"], c["year"], c["price_eur"],
            c["mileage_km"], c["fuel"] or "", c["engine_l"] or "",
            (c["link"] or "").removeprefix(prefix), kmr, c["drop_pct"],
            c["first_price"], c["days"], 1 if c["gone"] else 0,
            round(exp) if exp else None,
            1 if c.get("price_outlier") else 0,
            c.get("description") or "",
            1 if c.get("description_checked_at") else 0,
            round(lo) if lo else None, round(hi) if hi else None,
            c.get("power_kw"), c.get("gearbox") or "", c.get("body") or "",
            "|".join(c["flags"]), c.get("location") or "", c.get("dealer"), c["source"],
            # the same car elsewhere: "site|price|link", several joined by "~"
            "~".join(f"{o['source']}|{o['price_eur']}|{o['link']}" for o in c.get("also", [])),
            c["id"], c["verdict"] or "", c["label"] or "",
            1 if c["stale"] else 0, c["seen_date"],
            round(q25) if q25 else None, round(q75) if q75 else None,
            list(c["similar"]) if c["similar"][0] else None,
            round(sale) if sale else None,
            list(c["sold_similar"]) if c.get("sold_similar") else None])

    # The "unchecked" cars, best first: what the targeted description fetch
    # (scrape.py --ids-file) should spend its requests on. Reading their ads
    # turns each into a deal, damaged or problem verdict.
    def under(c):
        base = c["lo"] or c["exp"]
        return (base - c["price_eur"]) / base if base else None
    # Stale and gone cars are left out: an ad read is wasted on a car that
    # may already be sold.
    unread = [c for c in cars if c["verdict"] == "unchecked"
              and not c["stale"] and not c["gone"]]
    unread.sort(key=under, reverse=True)
    cand_path = Path(args.candidates_file)
    cand_path.parent.mkdir(parents=True, exist_ok=True)
    with cand_path.open("w", encoding="utf-8") as fh:
        fh.write("# id  price  expected-low  (best first) - written by autoplius_stats.py\n")
        for c in unread[:args.candidates]:
            fh.write(f"{c['source']}:{c['id']}  {c['price_eur']}  {round(c['lo'] or c['exp'])}  "
                     f"{c['make']}/{c['model']} {c['year']}\n")

    bad_mileage = skipped.pop("impossible mileage", 0)
    skipped_total = sum(skipped.values())

    glist = sorted(groups.values(), key=lambda g: -g["n"])
    fitted = [g for g in glist if g["fit"]]
    errs = [g["err"] for g in glist]     # whichever baseline each group actually uses
    payload = {
        "cols": cols, "cars": packed, "groups": glist,
        "meta": {
            "cars": len(cars), "groups": len(glist),
            "gen_groups": sum(1 for g in glist if g["is_gen"]),
            "models": len({(c["make"], c["model"]) for c in cars}),
            "median": round(statistics.median([c["price_eur"] for c in cars])),
            "drops": sum(1 for c in cars if c["drop_pct"] > 0),
            "min_n": min_n, "sold": sold, "duplicates": duplicates,
            "fitted": len(fitted),
            "baseline_err": round(statistics.median(errs), 1) if errs else None,
            "median_err": round(statistics.median([g["err_median"] for g in glist]), 1) if glist else None,
            "priced": sum(1 for c in packed if c[cols.index("exp")] is not None),
            "skipped_total": skipped_total, "skipped": skipped,
            "bad_mileage": bad_mileage,
            "pooled": pooled,
            "suspect": sum(1 for c in cars if c["suspect"]),
            "stale": sum(1 for c in cars if c["stale"]), "stale_days": CFG["stale_days"],
            "verdicts": verdict_summary(cars),
            "declared": sum(1 for c in cars if c["suspect_declared"]),
            "damage_checked": sum(1 for c in cars if c.get("damaged") is not None),
            "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            # what the likely sale price rests on
            "sale": {"ratio": round(sales["all"][0], 3), "n": sales["all"][1]} if sales else None,
        },
    }
    # The results, one row per car, for the website's API (web/api.py).
    con = sqlite3.connect(args.db, timeout=30)
    try:
        priced.save(con, cars, cols, packed, payload["meta"], glist)
    finally:
        con.close()

    m = payload["meta"]
    detail = ", ".join(f"{v} {k}" for k, v in sorted(skipped.items(), key=lambda kv: -kv[1]))
    print(f"{m['cars']:,} priced listings"
          + (f" · {skipped_total} skipped ({detail})" if skipped_total else ""))
    if bad_mileage:
        print(f"{bad_mileage} mileage readings discarded as impossible "
              f"(> {MAX_KM:,} km, > {MAX_KM_PER_YEAR:,} km/year, or under "
              f"{MIN_KM_PER_YEAR:,} km/year on a car over {MIN_KM_AGE} years old)")
    print(f"{m['models']} models · {m['groups']} groups of {min_n}+ "
          f"({m['gen_groups']} by generation + year band, rest by year band)")
    print(f"Overall median EUR {m['median']:,} · {m['drops']} price cuts · "
          f"{sold['gone']} listings gone")
    km_only = sum(1 for g in fitted if g["fit"]["yr_pct"] is None)
    shape = f"{m['fitted']}/{m['groups']} groups earned a price model"
    if km_only:
        shape += f" ({km_only} on mileage alone, single-year bands)"
    print(f"{shape}; {m['priced']:,} cars get an expected price. Typical baseline error "
          f"±{m['baseline_err']}% vs ±{m['median_err']}% median-only")
    if pooled:
        print(f"Pooled model: ±{pooled['err']}% median error out of fold, "
              f"{pooled['coverage']}% of clean cars inside their p10-p90 range "
              f"(80% expected)")
        if pooled.get("saved"):
            print(f"  saved for scoring new ads: {pooled['saved']}")
        print("  feature coverage: " + ", ".join(
            f"{k} {v / pooled['n']:.0%}" for k, v in pooled["filled"].items()))
    if duplicates:
        print(f"{duplicates:,} cars are listed on two sites; each is counted once")
    print(f"{m['suspect']:,} cars flagged ({m['declared']:,} declared defects; "
          f"damage search has covered {m['damage_checked']:,} cars)")
    print(f"{min(len(unread), args.candidates)} unread candidates written to {cand_path}\n")
    print("Biggest groups:")
    for g in glist[:12]:
        name = f"{g['make']}/{g['model']}"
        tag = "gen" if g["is_gen"] else "yrs"
        fit = g["fit"]
        if not fit:
            basis = f"median ±{g['err_median']}%"
        else:
            slopes = f"100k km {fit['km_pct']:+.0f}%"
            if fit["yr_pct"] is not None:
                slopes += f", yr {fit['yr_pct']:+.0f}%"
            basis = f"fit ±{fit['err']}% ({slopes})"
        print(f"  {g['n']:5d}  {name:<22} {g['gen'] or '-':<6} {g['band']:<10} [{tag}]"
              f"  median EUR {g['median']:>7,}  spread {g['spread']:>3}%  {basis}")
    print()
    print(f"Prices saved to the database for the website ({len(packed):,} cars).")


if __name__ == "__main__":
    main()
