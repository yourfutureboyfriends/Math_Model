import { MktFunction, findFunction } from '@/components/markets/functions';

export const NOTES: Record<string, string> = {};
export const GROUP_NOTES: Record<MktFunction['group'], string> = {
  'Security': 'Check the listing currency, reporting currency, fiscal period and share basis before comparing companies. A quote timestamp does not date financial statements.',
  'Markets': 'Compare matched trading dates, currency bases and eligible universes. Missing quotes are unavailable observations, not unchanged prices or zero activity.',
  'Rates & FX': 'Check quote direction, percent versus basis points, tenor and observation date. Indicative curves and calculated forwards are not executable dealer prices.',
  'Economy & policy': 'Distinguish observation period, release date and revision vintage. Current revised series cannot establish what was known at the time of a backtest.',
  'Alternative data': 'Coverage and reporting delays determine what can be inferred. Observed activity and model proxies do not establish complete real-world flows.',
  'Research': 'Check sample coverage, event dates and publication dates. Rankings and model outputs depend on their inputs and are research screens.',
  'My tools': 'User entries, saved captures and model responses have different provenance from provider observations. Saved views do not update their historical inputs automatically.',
};
export function pageEvidence(code: string): string {
  const f = findFunction(code); return NOTES[f?.code ?? code] ?? (f ? GROUP_NOTES[f.group] : GROUP_NOTES.Markets);
}

// Page-specific guidance, registered at module load (before pageEvidence() can be called).
function note(codes:string,text:string){for(const code of codes.split(' '))NOTES[code]=text;}
note('DCF VAL','Inspect cash-flow basis, currency-matched discount rates, reinvestment, dilution and terminal assumptions. Compare scenarios and reverse expectations; valuation is a conditional model output.');
note('CRWD','Ranks are within each market (its region where a market has fewer than 20 stocks), from the platform\u2019s latest consensus snapshot. Short interest is per market: FINRA (US), FCA aggregates of 0.2%+ (UK), SFC (Hong Kong), JPX holders of 0.5%+ (Japan, a lower bound) and ASIC (Australia); other markets get no short score. Ownership figures are Yahoo\u2019s. The score describes positioning risk and is untested as a signal.');
note('CONS','Recorded by the platform each weekday at 23:00 UTC from Yahoo\u2019s consensus for the global universe (largest stocks in 49 markets). Estimates are in each company\u2019s reporting currency. A day that wasn\u2019t recorded is missing for good. Yahoo\u2019s own 30-day comparison is available from day one; comparisons with our snapshots need 30 or 90 days of history. Stocks whose Yahoo trend is on an older share basis are left out of revisions.');
note('TEAR','Each block names its source and is fetched on its own, so one missing provider leaves a note instead of an error. Fundamentals and factor scores are from the company\u2019s own SEC filings; analyst and earnings figures are Yahoo consensus; filing events cover the days the event feeds have read. Highlights restate facts from the blocks; they are not a recommendation.');
note('SHRT','Scores are sector percentiles from each company\u2019s latest filings and Massive prices; a company with too few figures gets no score. Short interest is FINRA\u2019s bi-monthly file (settled about two weeks before publication) against shares outstanding, not free float. Borrow fees are IBKR\u2019s and change through the day. The combined score is untested; only its component factors have been tested, long side.');
note('THEME','EDGAR full-text search matches exact words (no plurals or stems) in filings and their exhibits from the last few days onward; counts are documents, and EDGAR stops counting at 10,000. A mention can be boilerplate risk language: read the passage. The company list reads the first 2,000 matching documents.');
note('EVNT','Insider, 13D and 8-K feeds read every filing in SEC\u2019s daily index for the last 30 days (through the last business day; today\u2019s filings appear tomorrow). Tickers are matched by CIK, so a filer without a listed ticker shows none. Earnings reactions use Massive daily closes; 13F adds lag the quarter by up to 45 days; revisions are Yahoo consensus for S&P 500 members only. Only the earnings-drift and 13F feeds have been tested by the platform.');
note('FSCR','Figures come from each company\u2019s own XBRL filings as first filed, so periods differ between companies; check the period column. Sector percentiles use SIC-based sectors, and banks and insurers have EV-based ratios left blank. Foreign filers keep growth and margins in their reporting currency; their multiples use today\u2019s FX rate.');
note('GE WPE RV EQS','Negative or missing earnings do not create meaningful P/E multiples. Compare trailing versus forward EPS, accounting periods, currency and sector composition; inspect the covered sample.');
note('OMON OVDV OSA OVME PROB IMPM UOA','Inspect bid/ask spreads, quote age and open interest date. Greeks and implied probabilities are model estimates; option-implied distributions are risk-neutral rather than forecasts of actual outcomes.');
note('SI BORROW DARK','Short-sale volume is trading activity, not outstanding short interest. Off-exchange reports and short-interest snapshots have separate dates; public observations do not establish current borrow availability.');
note('INSD MGMT HDS 13F','Use trade, filing and reporting dates separately. Insider transactions can be planned or private; institutional holdings are delayed snapshots and do not reveal all shorts or an actual purchase ledger.');
note('ECO ECST ECOS ECFC NOW','Use release-time vintages for historical signals. A trend-based surprise differs from actual-minus-consensus. Revisions and missing releases can change apparent model skill.');
note('COT','CFTC reports generally describe Tuesday positions published Friday; holidays change the schedule. Net positioning is an outstanding exposure, not a live cash-flow measure.');
note('SHIP','AIS is a receiver sample. Historical grid cells are approximate and delayed. Reported at-anchor status does not prove a berth queue, and draft or typical capacity does not establish actual cargo.');
note('FLY','Aircraft counts depend on receiver coverage. Last position time differs from last radio contact. Optional projected coordinates, usual callsign routes and typical capacity are estimates, not confirmed location, itinerary or load.');
note('CORR BETA FAC','Inspect aligned observation counts, return intervals and currency bases. Cross-market closing times affect correlations; missing observations must not be silently treated as zero returns.');
note('COMP TRA MRR','Compare the same date window and dividend-adjustment basis. Local-currency performance differs from investor-currency performance. A return/volatility ratio is not a cash-rate-adjusted Sharpe ratio.');
note('PORT AWP HGRL','Risk depends on return alignment, weights, FX and available history. Historical volatility/correlation and VaR are conditional estimates; missing holdings can understate exposure.');
note('SEAS TECH RRG EDGE ALPHA PROOF','Inspect sample size, benchmark, observation cutoff and out-of-sample results. Many tested rules inflate apparent significance; costs, survivorship and data revisions matter.');
note('CDSX CDSA CRED TRACE','Distinguish transactions, spread indices and dealer quotes. Reported bond/CDS activity is delayed and incomplete; a proxy spread is not an executable single-name CDS price.');
note('ETFA FSRC FLOW','Match price, NAV, shares-outstanding dates and currency. Issuance estimates and ETF pressure are different quantities; creations can be in-kind, so estimates are not observed cash transfers.');
note('WIRP FOMC FWCV SWAP FRD','Check day-count, compounding and interpolation assumptions. Futures-implied rates include premia; model-implied probabilities depend on the assumed policy-rate outcomes.');
note('FA EM ERN EARN PGEO DDIS CRPR','Check fiscal versus calendar periods, units, restatements and GAAP versus adjusted fields. Synthetic credit assessments are model outputs, not agency ratings.');
note('MAP WEI RMON CTRY IMAP MOST BRDT IMOV MEMB','Check exchange/session time and constituent coverage. An incomplete sample can bias movers, breadth, aggregate valuation and country comparisons. Exchange pins are approximate city locations.');
note('N CN TRAN DS CF AI','Read the original source and publication/filing date. Search extracts and generated summaries may omit qualifications; confirm numerical claims against the linked document.');
note('PRED','Prices are venue-specific, contract-specific observations with fees, liquidity and resolution rules. They are not objective probabilities or a cross-venue risk-free arbitrage guarantee.');
note('WETR EIA QUAK','Check observed versus forecast values, reporting period, units and geographic coverage. Physical observations do not by themselves establish a security-price effect.');
