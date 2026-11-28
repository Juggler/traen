"""The dashboard's pages: Today, Week, Session, Activity, Plan and Stats/Profile.

``dashboard`` holds the payload builders each page is made of (they read the analytics and the
stores below them, and nothing below the pages imports them); ``build`` assembles each page from
them; ``cache`` stores what it built and serves it until a write makes it stale (the rule, the data
version and its trigger: ``cache``'s docstring). The web routes and any rebuild outside a request
go through here, so both make the same page.
"""
