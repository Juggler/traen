"""The general data access behind ``query_training_data``: one read-only SQLite query over an
in-memory snapshot of the calling athlete's own rows (WORKLOG D206).

``dictionary`` is the one source of the snapshot's columns and their meaning, ``schema`` its
tables, ``snapshot`` builds and caches it (its docstring holds the snapshot's rules),
``sqlite_run`` runs one query under the lockdown, and ``service`` answers a call.
"""
