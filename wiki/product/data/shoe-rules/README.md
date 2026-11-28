---
summary: Says which kind of shoe each kind of planned run wants, and which of the athlete's shoes that is.
intent: active
built: done
---

# Shoe rules

A fixed table gives each of eleven kinds of run (a general run fits no other) an order of shoe types: the
first type the athlete owns is picked; a later type is a stand-in, as the line says. It is a convention (no study prescribes a shoe
per kind of session); the athlete's own choice always wins. A trail shoe is the last stand-in on road runs
and a road shoe stands in on a trail run, so every run but a test gets a shoe while the athlete owns an
active shoe other than track spikes or other; spikes are for the track only. Between two shoes of one type,
the first-choice mark decides, then the fewer kilometres (a convention). A test keeps its protocol's last
test's shoe if the athlete chose or confirmed it, else none. An other shoe is picked only for a test. A
pick reads no limit.
## Works when
- AC-1: WHEN a new run workout type has no row THEN the table test fails.
  verified: tests/traen/test_shoe_rules.py::test_every_run_workout_type_maps_to_exactly_one_row
- AC-2: WHEN two shoes of one type are active THEN the first-choice mark decides, whatever the distance.
  verified: tests/traen/test_shoe_rules.py::test_the_first_choice_mark_decides_a_tie_whatever_the_distance
- AC-3: WHEN a race-prep session meets an athlete with no race shoe THEN the tempo shoe is picked.
  verified: tests/traen/test_shoe_rules.py::test_a_race_prep_session_with_no_race_shoe_gets_the_tempo_shoe
- AC-4: WHEN a shoe reaches its limit THEN the warning is exactly the template, with no wear or injury word.
  verified: tests/traen/test_shoe_rules.py::test_the_warning_is_exactly_the_template, tests/traen/test_shoe_rules.py::test_the_warning_holds_no_injury_or_wear_word
- AC-5: WHEN the athlete owns any shoe that stands in for a kind of run THEN every run of that kind gets a shoe; a lone race shoe gets an easy run, as a stand-in.
  verified: tests/traen/test_shoe_rules.py::test_no_holes_every_set_of_shoes_gets_a_pick_exactly_when_the_kind_can_use_one, tests/traen/test_shoe_pick_job.py::test_a_lone_race_shoe_gets_an_easy_run_as_a_stand_in
- AC-6: WHEN a line says which shoe was picked THEN it holds no word of fitness, wear or speed.
  verified: tests/traen/test_shoe_rules.py::test_no_line_holds_a_banned_word
