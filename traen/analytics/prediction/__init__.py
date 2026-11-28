"""The prediction record (session stimulus W2c): what a planned session was predicted to be
when it was written, recorded immutably on its plan revision and scored against.

- :mod:`.models`: the record's shapes and the one anchor snapshot a write reads;
- :mod:`.tables`: the content hash of every table a prediction applies, computed at import;
- :mod:`.record`: issuing a record (the write side);
- :mod:`.scoring`: reading the record in force at an activity's start (the scorer's side).

Nothing is imported here, so the write side never pulls in the scorer's reads.
"""
