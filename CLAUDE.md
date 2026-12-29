# Crosstown

- Checks: `make test` and `make lint`. Commands and structure: `README.md`.
- Before you change the web app, read `web/DESIGN.md`. Use only the values in `web/app/tokens.css`.

## Security rules

Read `SECURITY.md` before you change the gateway, the login, or a header.

- Check all rights in the gateway. A check in the web app is only for usability.
- Each new route has the parameter `visitor: Visitor`, and each query uses it. A chat of a different visitor gives the
  same 404 as a missing one. Add a route to `OPEN` in `gateway/tests/test_security.py` only if it has no visitor data.
- Each request body extends `Strict`. Each text and each list has a maximum length.
- A `GET` route changes nothing, because the origin check permits a `GET` without an origin.
- A route that calls a provider, or that is slow, has a limit for each address (`limits.py`).
- SQL has parameters only. A regular expression for user text must be fast for 20,000 bad characters: add a test.
- A model answer is data. Never run it, never show it as HTML, and never format it on the server.
- Do not write a question, an email, a cookie, an address, or a chat ID to the log.
- Do not use `GATEWAY` in a link: on the server, it is the internal address.
- A new setting is a field of `Config`. A wrong value stops the start (`config.py`).
- Pin each new action to a commit and each new image to a digest.
- For each security fix, first write a test in `gateway/tests/test_security.py` that fails.
