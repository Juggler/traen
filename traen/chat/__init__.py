"""The in-app coach chat (WORKLOG D298): one continuous conversation per athlete with a coach on Claude.

The athlete talks to their coach on the Coach screen; the coach reads their training and writes their plan
through traen's published tools, as the athlete's own Claude does through the plugin, and the two coaches
share the plan (each write is labelled with who made it: ``coach`` here, ``mcp`` there). The chat is traen's
third model call, its subagent the fourth and the check of its weekly review the fifth. Its rules, each said once, here:

- **One thread per athlete, stored whole** (``traen/db/coach_chat_models.py``). Every Messages API message is
  kept verbatim and append-only, because a thinking block is valid only after the exact history that
  produced it: nothing sent is ever edited, reordered or dropped from the history a request replays.
- **A turn** (``turns``): the athlete's message, then a clock line, then the coach's reply, as many tool
  rounds as it takes. One turn of a thread runs at a time; the athlete can stop it (Stop) or run a failed
  one again (Retry). It runs in the app process, an asyncio task beside the request that started it.
- **The clock line** (``clock``): a ``role: "system"`` message after every athlete message, written by
  traen: the athlete's local date and time, how long since their previous message, what changed in traen
  since then, as counts, and the coach's open wake-ups. The coach therefore always knows the day and the gap.
- **The athlete card** (``card``, built by ``traen.app.athlete_card``): with the day's first message, one page on who
  the athlete is, what they want and where they stand, written by code from what is stored, before the clock line.
- **Epochs and compaction** (``compaction``): an epoch freezes the system prompt, the tools and the model, so
  the cached prefix stays byte-identical. The conversation is compacted on demand (Anthropic's
  ``compaction`` parameter) every night when the athlete has been quiet for two hours, and in the
  background once a request passes ``coach_compact_at_tokens``; the summary block starts the next epoch. After a
  nightly one the latest messages follow it word for word, so the morning's answer meets what the coach wrote.
  A release's new prompt and tools land at the nightly compaction.
- **The weekly review** (``review``): in the night after Sunday, after that night's compaction, traen sends
  the review the owner wrote as a turn of its own (a ``review`` message, not the athlete's words). Once it is
  answered, a fresh reader without the conversation checks the answer against what traen stores (``check``), what
  it finds goes to the coach as one more turn (a ``check`` message), and traen compacts again.
- **A look between two reviews** (``looks``): when something happened that may change the days ahead (what the athlete
  wrote, a key session with no trace or cut short, a test, a race, a day a coach set), found by the fixed rules of
  ``traen.coach.events``, traen sends the coach a ``look`` message as a turn of its own. The coach checks those days
  and mostly leaves them; the athlete gets a push only when the plan changed, the coach asks something, or it had
  told them that it would look.
- **Wake-ups** (``traen.coach.wake_ups``): the coach acts only when a message comes, and with its ``wake_ups`` tool
  it asks for one: a note to itself, a latest day, and at most one thing that wakes it sooner. What is due goes out
  in a look. The app calls them follow-ups, and the athlete reads them in Memory.
- **Search** (``tools``): ``search_conversation`` and ``read_conversation`` find and read any message of the
  thread, with its date, so nothing the athlete said is lost to a summary.
- **Tools**: the 35 published traen tools, called in process as the athlete (``caller="coach"``, same gates
  and row-level security), the two chat tools, ``read_training_evidence`` (the plugin's evidence skill),
  ``run_subagent``, ``wake_ups``, ``close_look`` (how a look ends), and two over PubMed (``pubmed``).
- **A subagent** (``subagent``): work that reads much and answers little (a deep look into the athlete's recordings, a
  question to PubMed) the coach can hand to a fresh model that only reads. It waits for the report inside its own
  turn, and what the subagent read never enters the conversation.
- **Cost**: every request is one ``llm_cost_events`` row (consumer ``coach:turn``, ``coach:compact``,
  ``coach:subagent`` or ``coach:check``); a thread's ``monthly_cap_usd`` bounds a calendar month's spend (``cap``),
  the second opinions' (``traen.opinion``, consumer ``coach:opinion``) included.

What the athlete sees comes from ``display``; the web routes are ``traen.app.coach_api``; the process-level
runner (adoption at boot, the sweep: nightly compaction, the weekly review and its check, a look) is ``runtime``.
"""
