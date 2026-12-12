"""The per-athlete Garmin pull through Garmin's Personal API (WORKLOG D219, D272).

``personal_api`` is the client; ``vault`` encrypts/decrypts the athlete's key at the app
boundary; ``store`` is the athlete-scoped data access over ``garmin_credentials``;
``service`` runs the pull.
"""
