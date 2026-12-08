# Tracker map workspace

Shipping and Flight trackers now include **Map workspace · saved views, sample comparison & research note**.

- **Named views:** save the map centre, zoom and active filters; restore or delete each view. Up to 20 views are kept in this browser, separated by login, fund and tracker. Saved views contain settings, not live observations. Browser storage is not an access-control boundary or a cloud backup.
- **Reference comparison:** capture the visible unique identifiers, then compare a later sample. The result distinguishes newly observed, retained and no longer observed identifiers. Changing viewport dimensions, centre, zoom, filters or source flags the samples as not directly comparable. Even identical settings do not establish comparable receiver coverage. These are not arrival/departure events or economic activity estimates. Captures require loaded data and a settled map viewport.
- **Research record:** write a session note and export JSON containing the note, current filters, map bounds, source label and optional reference/comparison samples. Notes and comparisons stay in memory until exported; navigating away clears them. Exported records are personal research material, not verified investment cases.

These tools use the observations already loaded by the trackers. They do not add provider requests or depend on a new external API. They do not restore unavailable live feeds.
