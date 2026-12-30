"""A second opinion on a training decision (idea 22): another model reads traen and the coach's draft before a block, a
taper or a return is written to the plan. The coach decides; the reader can change nothing and block nothing.

**Why.** The coach that made a plan does not see what it left out, and going over its own words again does not show it
either. A reader that judges before it sees the coach's answer is pulled by it less (E-S331; for models, arXiv
2607.05904 and 2608.25869). So the order is code's, not the prompt's: the reader writes its own view first, then sees
the draft, and only then the reasons.

**What it is not.** Not the check of the weekly review (``traen.chat.check``), which holds figures and promised edits to
what is stored and says nothing of whether the coaching is good. Not an independent opinion either: models share
many of their errors (E-S332), and this one is the in-app coach's own. And no result is claimed of it: one athlete's
block cannot show whether a changed plan was better (E-S334). traen records what was raised, what was changed and why,
and what to watch for.

The modules:

- ``report``: the reader's answer, and what code holds of the rule that makes a point ``material``;
- ``reader``: the reader's texts (product text, tier 2) and its three steps;
- ``store``: asking, waiting, answering and the limits, over ``second_opinions``;
- ``runner``: the job in the app process (``traen.job_queue``).

The two published tools (``traen.app.tools.opinions``) ask for one and read it; both coaches have them. The athlete
reads every opinion under Memory, and ``traen chat status`` prints the counts.
"""
