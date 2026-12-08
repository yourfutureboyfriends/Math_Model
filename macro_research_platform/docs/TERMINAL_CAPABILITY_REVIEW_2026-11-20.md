# Terminal capability review · 20 November 2026

This source-level review covers six workspaces. Navigation counts refer to registered panels and functions. Runtime checks in this round covered the supply-chain API and focused component behaviour. The earlier APP_AUDIT_NEXT_STAGE.md records the scope of the previous browser sweep.

| Workspace | Existing implementation inspected | Gap or follow-up |
|---|---|---|
| Macro | 53 navigation entries including event datasets, release monitoring, regime models and scenario analysis. Macro Studio records a UK paper pilot. | Event-driven supplier research needed a country screen. SGEO now identifies named suppliers with documented manufacturing in the selected country. An automatic event-to-holdings impact calculation would require dated positions and exposure weights. |
| Trading | 29 navigation entries. The trade lifecycle and execution workbench already calculate shortfall and can capture benchmark evidence. | A country screen can now start from a saved watchlist. This measures supplier counts. Portfolio P&L attribution requires contract- or issuer-specific exposure estimates. Broker execution and market-data entitlements need a separate operational review. |
| Quant | 11 navigation entries covering strategy research, validation and provider health. The archive supports observation-date cutoffs. | Research on historical supply-chain factors needs more prospective history, entity coverage and out-of-sample labels. |
| Markets | 130 function codes at entry, 131 after SGEO. All 131 occur in MarketsPage. No alias collision found in the registered literal names. Linked Launchpad windows, options, bond analysis, alerts and watchlists already exist. | Added interactive evidence maps, peer overlap, country filtering, the basket monitor and a linked research layout. SEC search candidates and awarded counterparties use distinct maps. |
| Private equity | WorldwideDiscovery, Pipeline, Workbench and LBO handoff cover company discovery and deal research. | Disclosure records support private names and registry IDs. Deal-level automatic counterparty reconciliation still requires a reliable identifier crosswalk. |
| ML | AutonomousStatus, Decisions, Operations and FactorDiscovery expose forecast state, training and validation evidence. | No broad, independently labelled supplier-network prediction benchmark was established by this review. The labelled retrieval panel measures a narrower task. |

## Bloomberg reference points

Bloomberg's supply-chain georisk work combines company connections, facilities and corporate structure. Moriah's geographic screen uses disclosed manufacturing locations. A supplier with sites in multiple countries can appear in multiple country screens. Missing documentation leaves exposure unknown.

[Supply Chain Georisks Report](https://professional.content.cirrus.bloomberg.com/professional2023/insights/data/supply-chain-georisks-report/)

Bloomberg PORT brings positions, risk and performance into one workflow. Position-weighted exposure would be a useful extension after source coverage and currency conventions can support it. BQuant combines computation with programmatic access to Bloomberg datasets. Moriah's local research infrastructure and data rights require separate evaluation.

[Portfolio & Risk Analytics](https://professional.bloomberg.com/products/bloomberg-terminal/portfolio-analytics/) · [BQuant](https://professional.bloomberg.com/products/bloomberg-terminal/research/bquant/)
