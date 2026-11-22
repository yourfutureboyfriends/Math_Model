"""Named cross-asset research baskets. ETF exposures use the US-listed vehicle's own price history."""
MARKET_BASKETS = {
    "cross_asset": {
        "label": "Cross-asset ETFs (13)",
        "symbols": ["SPY", "QQQ", "IWM", "EFA", "EEM", "IEF", "TLT", "TIP", "LQD", "GLD", "DBC", "UUP", "VNQ"],
        "note": "US/intl equities, Treasuries, TIPS, credit, gold, commodities, dollar, REITs — the classic trend-following universe.",
    },
    "us_sectors": {
        "label": "US sector ETFs (11)",
        "symbols": ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY", "XLRE", "XLC"],
        "note": "SPDR sectors; XLRE from 2015 and XLC from 2018.",
    },
    "country_etfs": {
        "label": "Country equity ETFs (20)",
        "symbols": ["SPY", "EWJ", "EWG", "EWU", "EWC", "EWA", "EWZ", "FXI", "EWY", "EWT", "EWH", "EWS", "EWW",
                    "EWL", "EWQ", "EWP", "EWI", "EWN", "EWD", "INDA"],
        "note": "Country momentum / value rotation universe; INDA from 2012.",
    },
    "bonds_credit": {
        "label": "Bonds & credit ETFs (9)",
        "symbols": ["SHY", "IEF", "TLT", "TIP", "LQD", "HYG", "EMB", "MBB", "AGG"],
        "note": "Duration, inflation-linked, IG/HY/EM credit, mortgages.",
    },
    "real_assets": {
        "label": "Commodities & real assets (7)",
        "symbols": ["GLD", "SLV", "DBC", "USO", "UNG", "DBA", "VNQ"],
        "note": "USO and UNG are futures funds with heavy roll costs — their long-run returns are poor by construction.",
    },
    "factor_etfs": {
        "label": "US factor ETFs (7)",
        "symbols": ["MTUM", "QUAL", "USMV", "VLUE", "SIZE", "IWF", "IWD"],
        "note": "Short history (most from 2013).",
    },
    "municipal_credit": {
        "label": "US municipal bond ETFs", "symbols": ["MUB", "VTEB", "SUB", "HYD"],
        "note": "National, short-duration and high-yield municipal bond funds.",
    },
    "international_rates": {
        "label": "International bond ETFs", "symbols": ["BNDX", "IGOV", "BWX", "EMLC", "VWOB"],
        "note": "International sovereign and aggregate bond funds with different currency exposures.",
    },
    "listed_real_estate": {
        "label": "Listed real estate ETFs", "symbols": ["VNQ", "VNQI", "IYR", "REET", "SCHH"],
        "note": "US and global listed real estate securities.",
    },
    "infrastructure": {
        "label": "Listed infrastructure ETFs", "symbols": ["IGF", "GII", "PAVE", "IFRA"],
        "note": "Global infrastructure operators and US infrastructure-related equities.",
    },
    "fx_majors": {
        "label": "Major FX pairs", "symbols": ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X", "JPY=X", "CHF=X", "CAD=X"],
        "note": "Spot foreign exchange pairs. Three-letter tickers have USD as their base currency.",
    },
    "crypto_spot": {
        "label": "USD crypto spot", "symbols": ["BTC-USD", "ETH-USD", "SOL-USD", "XRP-USD", "ADA-USD", "LINK-USD", "AVAX-USD", "LTC-USD"],
        "note": "USD-denominated spot assets. Historical availability varies by asset.",
    },
}

# All other baskets contain US-listed exchange-traded funds or commodity products.
LISTED_PRODUCTS = frozenset(symbol for key, basket in MARKET_BASKETS.items()
                            if key not in {"fx_majors", "crypto_spot"} for symbol in basket["symbols"])
