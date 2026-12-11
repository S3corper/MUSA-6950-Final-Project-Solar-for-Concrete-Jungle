# AI Solar HK full-region validation report

- Roof reference: mesh-derived proxy masks only. Central + Mong Kok train; Kwun Tong validates; Tin Shui Wai tests.
- Tin Shui Wai mean IoU: 0.649, including background assigned by the footprint mask. Roof-only mean IoU: 0.474. Obstacle IoU: 0.182; available-roof IoU: 0.766. These scores apply only to the reference type above.
- Station calibration reconciles daily GHI for 366 days across all four areas; unscaled fallback days: 0.
- Prescribed 900/1,000/1,100 roof scenarios were run and checked for monotonicity.
- No façade window or obstacle field survey was used. WWR and vertical exclusions are scenario values.

## Matched external validation

- **Manual roof-area check:** Not run: no matched building-level reference supplied.
- **EMSD irradiation comparison:** Not run: no matched building-level reference supplied.
- **Feed-in Tariff capacity comparison:** Not run: no matched building-level reference supplied.

The generated manual-validation template identifies the intended five roof models per area where available. The 3D horizon excludes terrain and objects outside 174 m. Neither capacity nor avoided CO₂ should be interpreted as a verified outcome.
