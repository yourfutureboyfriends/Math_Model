from api.ml.cpi_challenger import DOMAINS, feature_panel


def test_each_token_excludes_later_source_releases_and_stale_inputs():
    days = ["2024-01-10", "2024-02-10", "2024-03-10"]
    history = [(day[:7], day, 0) for day in days]
    events = [dict(event=domain, date=day, period=day[:7], actual=i)
              for i, day in enumerate(days) for domain in DOMAINS]
    events.append(dict(event="us_payrolls", date="2024-03-11", period="2024-03", actual=999))
    assert feature_panel(events, history) == [[0]*4, [1]*4, [2]*4]
    for event in events:
        if event["event"] == "us_payrolls":
            event["date"] = "2023-01-01"
    assert feature_panel(events, history) is None


def test_auxiliary_labels_and_release_edges_obey_publication_cutoff():
    from api.ml.cpi_challenger import released_core, release_edges

    days = ["2024-01-10", "2024-02-10", "2024-03-10"]
    events = [dict(event=kind, date=day, period=day[:7], actual=i)
              for i, day in enumerate(days) for kind in DOMAINS[:2]]
    events.append(dict(event="us_core_cpi", date="2024-03-11", period="2024-01", actual=999))
    assert released_core(events, days[1]) == {"2024-01": 0, "2024-02": 1}
    assert released_core(events, "2024-03-11")["2024-01"] == 0
    before = set(map(tuple, release_edges(events, days[1]).T))
    after = set(map(tuple, release_edges(events, days[2]).T))
    assert before == {(n, n) for n in range(4)}
    assert after - before == {(0, 1), (1, 0)}
