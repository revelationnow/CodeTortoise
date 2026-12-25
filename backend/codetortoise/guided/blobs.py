"""The names under which a review keeps its guided read. They stand alone, so that whoever only drops or keeps those blobs, as
the pipeline does, loads nothing else of the guided read."""
BLOB = "guided_read"                   # the finished read; each run of the review starts by dropping it
REPLIES = "guided_answer:"            # with a key after it: a model's raw reply (llm/replies.py), kept through re-runs
