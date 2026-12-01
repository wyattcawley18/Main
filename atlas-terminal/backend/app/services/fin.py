"""FIN: income statement, balance sheet, cash flow and key ratios.

Two interchangeable sources behind one line-item schema:
  * FMP  — standardised statements; the free plan returns at most 5 periods.
  * SEC  — XBRL "company facts" exactly as filed in 10-K/10-Q; 10+ years, free.
`source=auto` uses FMP for <=5 periods and SEC beyond that (or when FMP is unavailable).
Nothing is interpolated. A line the filer did not tag is N/A. Computed lines (EBITDA, FCF,
ratios) are flagged and show their formula.
"""
from __future__ import annotations

from datetime import date

from ..core.cache import TTL, fetch
from ..core.markets import eod_meta
from ..core.models import DataUnavailable, NotFound, Sourced
from ..providers.registry import P
from .secmap import cik_for

# key, label, FMP field, [SEC us-gaap concepts], sign (+1 as reported / -1 flip so outflows are negative)
INCOME = [
    ("revenue", "Revenue", "revenue", ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet", "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesNetOfInterestExpense"], 1),
    ("cost_of_revenue", "Cost of Revenue", "costOfRevenue", ["CostOfGoodsAndServicesSold", "CostOfRevenue", "CostOfGoodsSold", "CostOfServices"], 1),
    ("gross_profit", "Gross Profit", "grossProfit", ["GrossProfit"], 1),
    ("rnd", "R&D Expense", "researchAndDevelopmentExpenses", ["ResearchAndDevelopmentExpense", "ResearchAndDevelopmentExpenseExcludingAcquiredInProcessCost"], 1),
    ("sga", "SG&A Expense", "sellingGeneralAndAdministrativeExpenses", ["SellingGeneralAndAdministrativeExpense"], 1),
    ("operating_expenses", "Operating Expenses", "operatingExpenses", ["OperatingExpenses"], 1),
    ("operating_income", "Operating Income", "operatingIncome", ["OperatingIncomeLoss"], 1),
    ("interest_expense", "Interest Expense", "interestExpense", ["InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"], 1),
    ("pretax_income", "Pre-tax Income", "incomeBeforeTax", ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesDomestic"], 1),
    ("income_tax", "Income Tax", "incomeTaxExpense", ["IncomeTaxExpenseBenefit"], 1),
    ("net_income", "Net Income", "netIncome", ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"], 1),
    ("eps_basic", "EPS (Basic)", "eps", ["EarningsPerShareBasic", "EarningsPerShareBasicAndDiluted"], 1),
    ("eps_diluted", "EPS (Diluted)", "epsDiluted", ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted"], 1),
    ("shares_basic", "Wtd Avg Shares (Basic)", "weightedAverageShsOut", ["WeightedAverageNumberOfSharesOutstandingBasic"], 1),
    ("shares_diluted", "Wtd Avg Shares (Diluted)", "weightedAverageShsOutDil", ["WeightedAverageNumberOfDilutedSharesOutstanding"], 1),
    ("dna", "D&A", "depreciationAndAmortization", ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet", "Depreciation"], 1),
]
BALANCE = [
    ("cash", "Cash & Equivalents", "cashAndCashEquivalents", ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", "Cash"], 1),
    ("st_investments", "Short-term Investments", "shortTermInvestments", ["MarketableSecuritiesCurrent", "ShortTermInvestments", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"], 1),
    ("receivables", "Receivables", "netReceivables", ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent"], 1),
    ("inventory", "Inventory", "inventory", ["InventoryNet"], 1),
    ("current_assets", "Total Current Assets", "totalCurrentAssets", ["AssetsCurrent"], 1),
    ("ppe", "PP&E (net)", "propertyPlantEquipmentNet", ["PropertyPlantAndEquipmentNet"], 1),
    ("goodwill", "Goodwill", "goodwill", ["Goodwill"], 1),
    ("intangibles", "Intangibles", "intangibleAssets", ["IntangibleAssetsNetExcludingGoodwill", "FiniteLivedIntangibleAssetsNet"], 1),
    ("total_assets", "Total Assets", "totalAssets", ["Assets"], 1),
    ("accounts_payable", "Accounts Payable", "accountPayables", ["AccountsPayableCurrent"], 1),
    ("current_liabilities", "Total Current Liabilities", "totalCurrentLiabilities", ["LiabilitiesCurrent"], 1),
    ("short_term_debt", "Short-term Debt", "shortTermDebt", ["LongTermDebtCurrent", "DebtCurrent", "ShortTermBorrowings"], 1),
    ("long_term_debt", "Long-term Debt", "longTermDebt", ["LongTermDebtNoncurrent", "LongTermDebt"], 1),
    ("total_liabilities", "Total Liabilities", "totalLiabilities", ["Liabilities"], 1),
    ("retained_earnings", "Retained Earnings", "retainedEarnings", ["RetainedEarningsAccumulatedDeficit"], 1),
    ("equity", "Shareholders' Equity", "totalStockholdersEquity", ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"], 1),
]
CASH = [
    ("net_income_cf", "Net Income", "netIncome", ["NetIncomeLoss", "ProfitLoss"], 1),
    ("dna_cf", "D&A", "depreciationAndAmortization", ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet", "Depreciation"], 1),
    ("sbc", "Stock-based Comp", "stockBasedCompensation", ["ShareBasedCompensation", "AllocatedShareBasedCompensationExpense"], 1),
    ("cfo", "Cash from Operations", "netCashProvidedByOperatingActivities", ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"], 1),
    ("capex", "Capital Expenditure", "capitalExpenditure", ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"], -1),
    ("cfi", "Cash from Investing", "netCashProvidedByInvestingActivities", ["NetCashProvidedByUsedInInvestingActivities", "NetCashProvidedByUsedInInvestingActivitiesContinuingOperations"], 1),
    ("dividends_paid", "Dividends Paid", "commonDividendsPaid", ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"], -1),
    ("buybacks", "Share Repurchases", "commonStockRepurchased", ["PaymentsForRepurchaseOfCommonStock"], -1),
    ("cff", "Cash from Financing", "netCashProvidedByFinancingActivities", ["NetCashProvidedByUsedInFinancingActivities", "NetCashProvidedByUsedInFinancingActivitiesContinuingOperations"], 1),
]
STATEMENTS = {"income": INCOME, "balance": BALANCE, "cash": CASH}
FMP_ENDPOINT = {"income": "income-statement", "balance": "balance-sheet-statement", "cash": "cash-flow-statement"}
INSTANT = {"balance"}
PER_SHARE = {"eps_basic", "eps_diluted"}
SHARE_COUNTS = {"shares_basic", "shares_diluted"}

# Ratio definitions: key, label, formula text, kind ("pct" | "x"), fn(row-getter)
RATIOS = [
    ("gross_margin", "Gross Margin", "Gross Profit / Revenue", "pct", lambda g: _div(g("gross_profit"), g("revenue"))),
    ("operating_margin", "Operating Margin", "Operating Income / Revenue", "pct", lambda g: _div(g("operating_income"), g("revenue"))),
    ("net_margin", "Net Margin", "Net Income / Revenue", "pct", lambda g: _div(g("net_income"), g("revenue"))),
    ("fcf_margin", "FCF Margin", "(CFO + CapEx) / Revenue", "pct", lambda g: _div(_add(g("cfo"), g("capex")), g("revenue"))),
    ("roe", "ROE", "Net Income / Shareholders' Equity (period end)", "pct", lambda g: _div(g("net_income"), g("equity"))),
    ("roa", "ROA", "Net Income / Total Assets (period end)", "pct", lambda g: _div(g("net_income"), g("total_assets"))),
    ("roic", "ROIC", "Operating Income × (1 − tax rate) / (Debt + Equity − Cash)", "pct", lambda g: _roic(g)),
    ("debt_equity", "Debt / Equity", "(Short-term + Long-term Debt) / Equity", "x", lambda g: _div(_add(g("short_term_debt"), g("long_term_debt"), allow_partial=True), g("equity"))),
    ("liab_assets", "Liabilities / Assets", "Total Liabilities / Total Assets", "x", lambda g: _div(g("total_liabilities"), g("total_assets"))),
    ("interest_cover", "Interest Coverage", "Operating Income / Interest Expense", "x", lambda g: _div(g("operating_income"), g("interest_expense"))),
    ("current_ratio", "Current Ratio", "Current Assets / Current Liabilities", "x", lambda g: _div(g("current_assets"), g("current_liabilities"))),
    ("quick_ratio", "Quick Ratio", "(Cash + ST Investments + Receivables) / Current Liabilities", "x", lambda g: _div(_add(g("cash"), g("st_investments"), g("receivables"), allow_partial=True), g("current_liabilities"))),
    ("tax_rate", "Effective Tax Rate", "Income Tax / Pre-tax Income", "pct", lambda g: _div(g("income_tax"), g("pretax_income"))),
    ("payout", "Payout Ratio", "−Dividends Paid / Net Income", "pct", lambda g: _div(None if g("dividends_paid") is None else -g("dividends_paid"), g("net_income"))),
]


def _div(a, b):
    if a is None or b in (None, 0):
        return None
    return a / b


def _add(*xs, allow_partial: bool = False):
    vals = [x for x in xs if x is not None]
    if not vals or (not allow_partial and len(vals) != len(xs)):
        return None
    return sum(vals)


def _roic(g):
    tax_rate = _div(g("income_tax"), g("pretax_income"))
    op = g("operating_income")
    debt = _add(g("short_term_debt"), g("long_term_debt"), allow_partial=True)
    eq, cash = g("equity"), g("cash")
    if op is None or tax_rate is None or eq is None or cash is None:
        return None
    invested = (debt or 0) + eq - cash
    return None if invested <= 0 else op * (1 - tax_rate) / invested


# ------------------------------------------------------------------ SEC XBRL extraction
def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


async def _sec_facts(symbol: str) -> Sourced:
    """Compact, cacheable subset of the company-facts JSON: only concepts we map."""
    cik = await cik_for(symbol)
    raw = await P.sec.companyfacts(cik)
    gaap = raw.data["facts"]["us-gaap"]
    wanted = {c for st in STATEMENTS.values() for row in st for c in row[3]}
    out: dict[str, list] = {}
    for c in wanted:
        if c not in gaap:
            continue
        units = gaap[c]["units"]
        unit = "USD" if "USD" in units else ("USD/shares" if "USD/shares" in units else ("shares" if "shares" in units else next(iter(units))))
        out[c] = [{"s": f.get("start"), "e": f["end"], "v": f["val"], "form": f.get("form"), "filed": f.get("filed"), "fp": f.get("fp"), "fy": f.get("fy")}
                  for f in units[unit] if f.get("form") in ("10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "40-F")]
    latest = max((f["filed"] for fs in out.values() for f in fs if f.get("filed")), default=None)
    return Sourced({"cik": cik, "name": raw.data.get("entityName"), "facts": out}, eod_meta("SEC EDGAR", as_of=latest, note="XBRL as reported in 10-K/10-Q"))


def _sec_periods(facts: dict, period: str) -> list[str]:
    """Fiscal period end dates, newest first, derived from duration facts actually filed."""
    ends: set[str] = set()
    for c in ("NetIncomeLoss", "ProfitLoss", "RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "NetCashProvidedByUsedInOperatingActivities"):
        for f in facts.get(c, []):
            if not f.get("s"):
                continue
            d = _days(f["s"], f["e"])
            if period == "annual" and 330 <= d <= 400 and f["form"] in ("10-K", "10-K/A", "20-F", "40-F"):
                ends.add(f["e"])
            elif period == "quarter" and 80 <= d <= 100:
                ends.add(f["e"])
    # Balance-sheet-only quarters (Q4 instants from the 10-K) are included for quarterly view
    if period == "quarter":
        for f in facts.get("Assets", []):
            ends.add(f["e"])
    return sorted(ends, reverse=True)


def _sec_value(facts: dict, concepts: list[str], end: str, period: str, instant: bool):
    """Latest-filed value for a period; returns (value, concept, filed, form) or (None, ...)."""
    for c in concepts:
        best = None
        for f in facts.get(c, []):
            if f["e"] != end:
                continue
            if instant:
                if f.get("s"):
                    continue
            else:
                if not f.get("s"):
                    continue
                d = _days(f["s"], f["e"])
                if period == "annual" and not (330 <= d <= 400):
                    continue
                if period == "quarter" and not (80 <= d <= 100):
                    continue
            if best is None or (f.get("filed") or "") > (best.get("filed") or ""):
                best = f
        if best is not None:
            return best["v"], c, best.get("filed"), best.get("form")
    if period == "quarter" and not instant:
        return _derive_quarter(facts, concepts, end)
    return None, None, None, None


def _latest(fs: list[dict]) -> dict | None:
    return max(fs, key=lambda f: f.get("filed") or "") if fs else None


def _derive_quarter(facts: dict, concepts: list[str], end: str):
    """10-Q cash flows (and Q4 everything) are reported year-to-date. Derive the single quarter as
    YTD(this quarter) − YTD(previous quarter) using two *reported* figures with the same start date."""
    for c in concepts:
        fs = [f for f in facts.get(c, []) if f.get("s")]
        cum = [f for f in fs if f["e"] == end and 150 <= _days(f["s"], f["e"]) <= 380]
        cur = _latest(cum)
        if not cur:
            continue
        prior_cands = [f for f in fs if f["s"] == cur["s"] and f["e"] < end and _days(f["s"], f["e"]) >= 80]
        if not prior_cands:
            continue
        prior_end = max(f["e"] for f in prior_cands)
        prior = _latest([f for f in prior_cands if f["e"] == prior_end])
        if not (80 <= _days(prior_end, end) <= 100):
            continue
        months = round(_days(cur["s"], end) / 30.4)
        return cur["v"] - prior["v"], f"{c} [derived: {months}M YTD − {months - 3}M YTD]", cur.get("filed"), cur.get("form")
    return None, None, None, None


def _fiscal_label(end: str, period: str, fy: int | None = None, fp: str | None = None) -> str:
    if period == "annual":
        return f"FY{end[:4]}"
    return end


async def _from_sec(symbol: str, kind: str, period: str, limit: int) -> dict:
    facts_s = await fetch(f"sec:facts:{symbol}", TTL["xbrl"], [("SEC EDGAR", lambda: _sec_facts(symbol))], f"XBRL facts {symbol}")
    facts = facts_s.data["facts"]
    ends = _sec_periods(facts, period)[:limit]
    if not ends:
        raise DataUnavailable(f"{kind} statement {symbol}", [NotFound("SEC EDGAR", "no periods found in XBRL filings").as_attempt()])
    defs = STATEMENTS[kind]
    rows = []
    for key, label, _fmpf, concepts, sign in defs:
        vals, srcs = [], []
        for e in ends:
            v, c, filed, form = _sec_value(facts, concepts, e, period, kind in INSTANT)
            vals.append(None if v is None else v * sign)
            srcs.append(None if c is None else f"us-gaap:{c} · {form} filed {filed}")
        rows.append({"key": key, "label": label, "values": vals, "sources": srcs,
                     "na": "not tagged under standard us-gaap concepts in this filing" })
    cols = [{"end": e, "label": _fiscal_label(e, period)} for e in ends]
    return {"source": "SEC EDGAR", "meta": facts_s.meta.to_dict(), "columns": cols, "rows": rows, "name": facts_s.data.get("name")}


# ------------------------------------------------------------------ FMP
async def _fmp_raw(symbol: str, kind: str, period: str, limit: int) -> Sourced:
    j = await P.fmp._get(f"/{FMP_ENDPOINT[kind]}", symbol=symbol, period=period, limit=min(limit, 5))
    if not j:
        raise NotFound("FMP", f"no {kind} statement for {symbol}")
    return Sourced(j, eod_meta("FMP", as_of=j[0].get("filingDate"), note=f"FMP standardised statements (free plan: max 5 periods)"))


async def _from_fmp(symbol: str, kind: str, period: str, limit: int) -> dict:
    raw = await fetch(f"fmp:{kind}:{period}:{symbol}", TTL["fundamentals"], [("FMP", lambda: _fmp_raw(symbol, kind, period, 5))], f"{kind} statement {symbol}")
    recs = raw.data[:limit]
    cols = [{"end": r["date"], "label": (f"FY{r.get('fiscalYear')}" if period == "annual" else f"{r.get('period')} {r.get('fiscalYear')}"),
             "filed": r.get("filingDate")} for r in recs]
    rows = []
    for key, label, fmpf, _c, sign in STATEMENTS[kind]:
        vals = []
        for r in recs:
            v = r.get(fmpf)
            # FMP already reports capex/dividends/buybacks as negative outflows
            vals.append(None if v is None else v)
        rows.append({"key": key, "label": label, "values": vals, "sources": [f"FMP {fmpf}"] * len(recs), "na": "not reported by FMP"})
    return {"source": "FMP", "meta": raw.meta.to_dict(), "columns": cols, "rows": rows}


# ------------------------------------------------------------------ public
def _add_computed(kind: str, st: dict) -> None:
    rows = {r["key"]: r for r in st["rows"]}
    n = len(st["columns"])

    def series(k):
        r = rows.get(k)
        return r["values"] if r else [None] * n

    if kind == "income":
        oi, dna = series("operating_income"), series("dna")
        st["rows"].append({"key": "ebitda", "label": "EBITDA", "computed": "Operating Income + D&A",
                           "values": [_add(a, b) for a, b in zip(oi, dna)], "na": "needs Operating Income and D&A"})
    if kind == "cash":
        cfo, capex = series("cfo"), series("capex")
        st["rows"].append({"key": "fcf", "label": "Free Cash Flow", "computed": "Cash from Operations + CapEx",
                           "values": [_add(a, b) for a, b in zip(cfo, capex)], "na": "needs CFO and CapEx"})


def _yoy(st: dict) -> None:
    """Year-over-year (or period-over-period for quarters: same quarter prior year) % change."""
    period_q = st.get("period") == "quarter"
    ends = [c["end"] for c in st["columns"]]
    for r in st["rows"]:
        v = r["values"]
        out = []
        for i, x in enumerate(v):
            j = None
            if period_q:
                # find the column ~1 year earlier
                for k in range(i + 1, len(ends)):
                    if 350 <= _days(ends[k], ends[i]) <= 380:
                        j = k
                        break
            else:
                j = i + 1 if i + 1 < len(v) else None
            prev = v[j] if j is not None else None
            out.append(None if x is None or prev in (None, 0) else (x - prev) / abs(prev) * 100)
        r["yoy"] = out


async def statement(symbol: str, kind: str, period: str = "annual", years: int = 5, source: str = "auto") -> dict:
    if kind not in STATEMENTS and kind != "ratios":
        raise ValueError("statement must be income, balance, cash or ratios")
    if period not in ("annual", "quarter"):
        raise ValueError("period must be annual or quarter")
    limit = max(1, min(years if period == "annual" else years * 4, 40))
    order = []
    if source in ("auto", "fmp") and not (source == "auto" and limit > 5):
        order.append("fmp")
    if source in ("auto", "sec"):
        order.append("sec")
    if source == "auto" and limit > 5:
        order.append("fmp")
    attempts: list[dict] = []
    kinds = list(STATEMENTS) if kind == "ratios" else [kind]
    for src in order:
        try:
            parts = {}
            for k in kinds:
                parts[k] = await (_from_fmp(symbol, k, period, limit) if src == "fmp" else _from_sec(symbol, k, period, limit))
                _add_computed(k, parts[k])
            if kind == "ratios":
                out = _ratios(parts)
            else:
                out = parts[kind]
            out["period"] = period
            out["statement"] = kind
            out["symbol"] = symbol
            out["fmp_capped"] = src == "fmp" and limit > 5
            _yoy(out)
            return out
        except DataUnavailable as e:
            attempts.extend(e.attempts)
        except Exception as e:  # provider errors raised directly by _fmp_raw are wrapped by fetch()
            attempts.append({"provider": src.upper(), "kind": "unavailable", "reason": str(e)[:200]})
    raise DataUnavailable(f"{kind} statement {symbol}", attempts)


def _ratios(parts: dict) -> dict:
    base = parts["income"]
    ends = [c["end"] for c in base["columns"]]
    lookup: dict[str, dict[str, float | None]] = {}
    for st in parts.values():
        for i, c in enumerate(st["columns"]):
            for r in st["rows"]:
                lookup.setdefault(c["end"], {})[r["key"]] = r["values"][i]
    rows = []
    for key, label, formula, kind, fn in RATIOS:
        vals = []
        for e in ends:
            d = lookup.get(e, {})
            v = fn(lambda k: d.get(k))
            vals.append(None if v is None else (v * 100 if kind == "pct" else v))
        rows.append({"key": key, "label": label, "computed": formula, "unit": "%" if kind == "pct" else "x", "values": vals,
                     "na": f"needs: {formula}"})
    return {"source": base["source"], "meta": base["meta"], "columns": base["columns"], "rows": rows}
