"""Thresholds that several stages apply, defined once so they cannot drift apart.

No imports from the project: the collectors, the photo layers and scoring all read these.
"""

# A flat first advertised longer ago is not ranked (scoring), not sent to the image model
# (Layer 1), and an ad whose own publication is older is set aside by the collector and Layer 0.
MAX_DAYS_ON_MARKET = 180   # decided 2026-11-16 (was 120)

# Fewer photos than this: Layer 0 drops the ad, scoring does not rank a flat with fewer usable ones.
MIN_USABLE_PHOTOS = 3

# A photo condition score below this: Layer 2 drops the flat and the cost model excludes it.
MIN_CONDITION_SCORE = 3.0

# A flat smaller than this is not ranked: the rent model has no rentals this small to learn a rent
# from (4 of 5,888 in Nov 2026).
MIN_AREA_SQM = 20
