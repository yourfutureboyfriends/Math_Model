# New Markets planning pages

| Page / command | Navigation | Purpose |
| --- | --- | --- |
| Execution planner / EXEC | Research tools | Estimate participation capacity, required full trading sessions, half-spread crossing, additional slippage and commission. |
| Scenario stress lab / STRESS | Research tools | Apply manual base-currency return shocks to signed NAV weights; inspect P&L and percentage-point contributions without silently normalizing incomplete exposures. |
| FX cash-flow planner / FXH | Rates & FX | Net signed foreign receipts/payments within each exact settlement date and compare partially hedged versus unhedged settlement cash flows. |

All pages are searchable from Markets commands and navigation, work without external feeds and export their assumptions and results as JSON. Inputs are illustrative and session-local; they are not account holdings, executable orders or live prices. Each page shows formulas and exclusions. FX rates use base currency per one foreign unit, and a single assumed forward rate applies to all dates; real term quotes may differ. Stress returns must already include FX effects when relevant.

Validation covers order cost decomposition, volume limits, signed short exposures, incomplete weights, same-date netting, different-date separation, payment/receipt signs, zero/full hedges, invalid dates and non-finite arithmetic. Rendering and navigation tests verify that the pages are registered and usable. Browser checks verified all three pages, interactive order-size recalculation and zero-residual full FX hedging.
