"""Source-scoped, manually labelled retrieval checks. Results apply only to this panel."""
from api.marketdata.issuer_network import network

# Labels from Apple FY2023 supplier list p.2, TSMC 2024 supplier awards,
# and Rolls-Royce's 21 February 2024 STARLUX order announcement.
# A reversed direction is a negative for the cited document only.
LABELS = [
    ("AAPL", "apple", "3M", "Apple", True),
    ("AAPL", "apple", "Apple", "3M", False),
    ("AMAT", "tsmc", "Applied Materials, Inc.", "Taiwan Semiconductor Manufacturing Company Limited", True),
    ("應用材料股份有限公司", "tsmc", "Taiwan Semiconductor Manufacturing Company Limited", "Applied Materials, Inc.", False),
    ("RR.L", "rolls", "Rolls-Royce", "STARLUX Airlines", True),
    ("2646.TW", "rolls", "STARLUX Airlines", "Rolls-Royce", False),
]


def evaluate():
    tp = fp = fn = tn = 0
    for query, source, supplier, buyer, expected in LABELS:
        rows = network(query)["rows"]
        found = any(source in row["issuer"].lower() and (row["supplier"],row["buyer"]) == (supplier,buyer) for row in rows)
        tp += found and expected
        fp += found and not expected
        fn += not found and expected
        tn += not found and not expected
    return {"true_positive":tp, "false_positive":fp, "false_negative":fn, "true_negative":tn,
            "precision":tp/(tp+fp) if tp+fp else None,"recall":tp/(tp+fn) if tp+fn else None}


if __name__ == "__main__":
    print(evaluate())
