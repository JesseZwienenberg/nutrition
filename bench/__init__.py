"""The chat bench: real situations, sent to the real model, scored by code.

``tests/`` checks the chat with scripted answers and never calls the API, so
it cannot tell whether the model follows its instructions. This does:

    python -m bench.run --model fast            # needs ANTHROPIC_API_KEY
    python -m bench.run --model balanced --only vandaag,klein-bolletje

- ``library.py``  a made-up Dutch library (products with variations, meals, a
  log, notes) and a fixed Open Food Facts catalogue. Never Jesse's database.
- ``cases.py``    the situations, from CHAT_WISHES.md, each with what the chat
  must do, as checks on the card it makes.
- ``run.py``      runs them through ``chat.ask`` (a fresh SQLite file each),
  plays Jesse's taps (Add, ✕, Cancel) between turns, scores and writes a
  report with what each situation cost.

Web search and the estimator (Balanced) are the real ones; only Open Food
Facts is replaced, so results do not depend on that site. It costs money: a
whole round is about $0.30 on Fast and $4 on Balanced. Jesse's rule is about
10 cents a run, and more only after asking him: run the few situations a
change is about (--only), and --max-cost (default 0.10) stops the rest. In
GitHub Actions: the workflow "Chat bench", by hand only, with the secret
CHAT_BENCH_API_KEY.
"""
