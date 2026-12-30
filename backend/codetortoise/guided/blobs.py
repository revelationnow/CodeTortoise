"""The names under which a review keeps its guided read. They stand alone, so that whoever only drops or keeps those blobs, as
the pipeline does, loads nothing else of the guided read."""
BLOB = "guided_read"                   # the finished read; each run of the review starts by dropping it
STATE = "guided_state"                 # how far its making is (guided/making.py)
ASKED = "guided_asked"                 # what the last read asks its creator (guided/answers.py), kept while a run makes the next
SCENES = "guided_scenes"               # the animated scenes of that read (guided/scenes.py), dropped with it
REPLIES = "guided_answer:"            # with a key after it: a model's raw reply (llm/replies.py), kept through re-runs
CALLS_FROM = "guided_calls_from"       # the last AI call before this review's run, from where the read's allowance counts
BEFORE = "guided_before"               # the read and scenes that the last run dropped (guided/keeping.py), until the next is stored
CALLERS = "guided_callers"             # who calls the functions the slides show (guided/callers.py), dropped with the read
OWN_MARK = "guided-place-"            # how the key of a mark begins that settles a place without a check
