"""
Rental listings → calibrated rent model → euro rent and yield for sale listings.

    python -m greeceapt.rent scrape      # Spitogatos rentals → data/rentals.db
    python -m greeceapt.rent sample      # pick the stratified vision sample (--grow N: add N new)
    python -m greeceapt.rent vision      # Qwen V2 condition score on the sample (resumable)
    python -m greeceapt.rent train       # fit + spatial CV → data/rent_model.json + report
    python -m greeceapt.rent pairs       # flats for sale and for rent at once → validation

The full pipeline refreshes rentals and retrains monthly (``refresh.refresh_if_due``); the GUI's
"Update rent model" runs scrape → sample --grow → vision → train → re-rank.
"""
