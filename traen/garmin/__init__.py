"""Per-user Garmin onboarding + sync (step 6).

``vault`` encrypts/decrypts the per-user Garmin secrets at the app boundary;
``store`` is the athlete-scoped data access over ``garmin_credentials``. The
per-user mint/pull and the freshener bridge build on these (6b/6c).
"""
