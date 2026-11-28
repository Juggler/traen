"""Session analysis — the session toolkit's reads (#320, #321).

``builtin_reads`` holds ``activity_detail`` and ``plan_compare``. The session toolkit —
``subject`` (one activity resolved once), ``segments`` (``session_structure``), ``windows``
(ids → offsets → stored bins), ``series`` (``session_series``), ``stats``
(``session_stats``), ``context`` (``session_context``), and toolkit II's
``kinetics`` (``session_kinetics``) with ``recovery`` (the block it carries on a
rest), ``compare`` (``session_compare``), ``signature`` + ``history``
(``session_history``) — serves its seven reads through ``toolkit_reads``. Pure
analytics: no writes, no clock, streams only through ``analytics.streams.read_stream``,
and anchors only through the threshold pipeline's ``build_threshold_dict``.

Nothing in this package opens a session: a read takes the session its caller already
holds, inside the athlete scope the caller already entered.
"""
