---
summary: "Each threshold's value and status, with watts per kilo where a weight is known."
intent: active
built: done
depends_on: [thresholds, threshold-estimation, zones]
---

# Threshold view

Thresholds lists three thresholds: FTP, run threshold pace and swim CSS; the heart-rate thresholds are
in the zone tables. Each is the value the
threshold estimate selects today, the same one the session targets and the athlete's Claude use, never a
number worked out on the page. A threshold not yet tested reads "not tested". One the estimate holds but
does not trust says it is not setting targets. One grown old is greyed. FTP adds watts per kilo when a
weight is known, from the profile's weight. A link opens the [training zones](../zone-tables/README.md). How a threshold is selected
is [Data's](../../../data/README.md).

## Open questions

- The outline asked for each threshold's source too (a test, a race, a declaration); the row does not
  show it. Should it?

## Works when

- AC-1: WHEN the athlete has no FTP THEN its row reads not tested and shows no number.
- AC-2: WHEN a threshold is held but not trusted THEN its row says it is not setting targets.
