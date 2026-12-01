# Engineering for one user

This note is the reason for three small pieces in SmartScan. They are the usual practice even when nobody else uses the app.

## An eval is not a unit test

A unit test checks a function you wrote: given this input, the function returns that output. Those tests mock Groq, so they still pass if the real model starts inventing totals.

An eval is a fixed list of questions you care about, with the answer you already know. After you change a prompt, a model, or the retrieval code, you ask the same questions again. If a total moves, the eval fails. That is how you prove the app still works, instead of trusting one chat that looked fine.

The list is [backend/evals/cases.json](../backend/evals/cases.json). The scorer in [backend/evals/score.py](../backend/evals/score.py) only looks at text. It does not call a model, so the scorer itself can be unit-tested. The runner calls the real app.

Index the five receipt PDFs first, then from `backend/`:

```
python -m evals.run_eval
```

It prints pass or fail and how many seconds each question took. It does not upload files and it does not clear Qdrant. Ten cases is enough for one person. A larger set is the same idea with more rows.

## A timeout is a deadline

A request to Groq can hang on a stalled network. Without a deadline, the chat waits until the browser gives up, and the server keeps the worker busy. The usual practice is to set a limit on the client, fail that one request, and not try the same call again. A retry would turn one 45-second stall into two.

`GROQ_TIMEOUT_SECONDS` defaults to 45. The Groq client is created with `max_retries=0`. The only extra try in this app is the known "model called a tool" error, which fails fast and is a different bug.

## Fail closed

The grounding checker reads the draft answer and the retrieved text. It returns PASS, REVIEW, or FAIL.

- PASS: the claims match the receipts. Show the answer.
- REVIEW: some claims match and some do not. Show the answer, and the chat says to check it. A person can still read it.
- FAIL: an important claim is not in the receipts. Hide the draft and say it was not found.

If the checker returns text that is not JSON, it did not check anything. Showing the draft anyway means an unchecked answer on a money question. Fail closed means treat that as FAIL and hide the answer. Fail open would show it and hope it is right. For receipts, fail closed is the safer default. REVIEW is kept for the real mixed case, not for a broken checker.

## One shared key, then a separate account

Localhost does not need a password. A public address is different: anyone who finds the URL can upload a PDF, ask questions, or clear the index.

`SMARTSCAN_API_KEY` is an extra gate for the whole server. Leave it empty on your machine. `/health` stays open so Docker can check that the process is up. When the key is set, every `/api` route also needs `X-API-Key`. The chat page asks for it once and keeps it in the browser tab.

Each person also has an account. The login token is signed and expires after 14 days. Uploading, clearing, and asking only touch that person's documents. A wrong password and a missing username look the same. Eight wrong tries in ten minutes pause that name. If Groq or the document index fails, the chat says so and does not show an unchecked answer or another person's files.

PDFs indexed before accounts have no owner. Sign in and analyse them again.

