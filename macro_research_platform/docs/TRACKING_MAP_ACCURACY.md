# Maritime and aircraft observation maps — research and changes

Reviewed 11 November 2026 against the provider documentation below.

## Research findings

- OpenSky distinguishes `time_position` from `last_contact`. Only the former timestamps coordinates; refreshing a message or fetching a snapshot does not refresh the position.
- readsb-style feeds expose `seen_pos`, relative to the provider snapshot clock (`now`). Network delay must not be added to the reported freshness. Missing `seen_pos` cannot safely fall back to last-message age (`seen`).
- Digitraffic REST AIS positions use `timestampExternal` in milliseconds; the AIS timestamp field may be a second within a minute. The MQTT location schema uses a separate seconds clock. Do not mix those schemas.
- Global Fishing Watch vessel presence is a grid based on sampled vessel positions. It is historical presence, not a live precise fix. Missing AIS activity has several possible causes.
- Callsign route databases contain usual schedules, not confirmed flight plans. Great-circle references are not observed paths or operational arrival forecasts.

## Implemented

Aircraft: snapshot-aware position clocks; no message-age fallback; stale detail fixes removed; stale track endpoints cannot establish present route progress. Reported tracks exclude invalid/future coordinates and split after ten-minute gaps or implied speeds over 1,200 knots. These are conservative visualization guards, not a validated aircraft anomaly detector. No projected marker is appended to an observed track. Route references require a positive proximity match and remain dashed. Projection status is recorded per point, unknown altitude has a separate band, search misses explain the observation-window limit, and freshness/altitude filters and manual refresh are available.

Maritime: Baltic fallback respects requested bounds, caches per bounds, retains provider timestamps and rejects missing/old fixes. Both maps use consistent wrapped-longitude viewport membership and export visible observations, source, viewport and filter context as JSON. Existing separation of historical AIS cells from recent receiver reports remains intact.

## Coverage improvements requiring further data access

Higher ocean coverage requires an appropriate licensed satellite AIS feed and verified commercial terms; extra map markers cannot supply missing observations. Confirmed flight plans, diversion-aware destinations and scheduled arrival information require an appropriate licensed operational aviation source. The existing provider-readiness panel should be used to distinguish configuration from actual fresh regional observations. Regional counts must not be interpreted as market share, throughput, actual passengers or cargo carried.

## Sources

- OpenSky REST state vectors: https://openskynetwork.github.io/opensky-api/rest.html
- Fintraffic marine API: https://www.digitraffic.fi/en/marine-traffic/ and https://meri.digitraffic.fi/swagger/
- ADS-B Exchange published readsb-style field definitions: https://www.adsbexchange.com/version-2-api/
- adsb.lol API and usage terms: https://api.adsb.lol/docs
- Global Fishing Watch data caveats: https://api-doc.globalfishingwatch.org/our-apis/documentation/docs/v3/general-api-doc/data-caveats

## Validation

Regression tests cover position/message clock separation, provider millisecond clocks, future and stale fixes, Baltic bounds filtering, date-line viewports, discontinuous flight tracks and existing maritime evidence guards. Browser inspection confirms controls render and unknown-altitude filtering updates the observed sample. These checks do not independently certify upstream coordinates.
