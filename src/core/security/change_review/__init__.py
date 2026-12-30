"""The change review built into every run (the quality plan, S tickets).

The review reads the change itself — its added lines, its files — before any
model is asked: what does the change touch (S1), what can be proved about it
(S2), which scenarios must exist (S3), and what only the owner can answer
(S4).  Areas are not findings; they say where to look.
"""
