"""The plan store: items beside the sessions (package 2).

Its formats are ``traen/schemas/plan_items.py``. The modules: ``write`` (the envelope and the write,
``put_items``), ``checks`` (its refusals and warnings), ``frozen`` (the frozen-past guard), ``undo``
(``undo_item_write``, ``revert_item``) and ``brief`` (``build_brief``, the opening read). Its read sits
below the analytics, in ``traen.plan.items_read``. The store takes its engine or session from its
caller, and its measures stamp and threshold read are injected (``traen.analytics.plan_measures``).
``traen/coach/__init__.py`` does not import this package. The session write (``traen/coach/write/``)
imports ``checks`` alone, in ``txn``, for the item ids a session write's reason names; the
``commitment-authorship`` check follows that closure, so nothing here may reach a commitment writer
or expander. No model job reaches this package or its read (``store-not-in-model-jobs``).
"""
