# Crosstown

Crosstown is a chat application. It sends easy questions to a small model and hard questions to a larger model. Each
model is from a different provider, so one free limit does not stop the others. It shows the cost and the latency live,
and it continues to work when a model fails.

![The cloud connection fails during an answer. The partial text stays, and the local model starts below it.](docs/connection-lost.png)

The pictures use fake models.

## Start

You need macOS, [uv](https://docs.astral.sh/uv/), Node.js 24, and [Ollama](https://ollama.com). Docker is optional.
To commit, you also need [gitleaks](https://github.com/gitleaks/gitleaks) (`brew install gitleaks`): it stops a commit that
has a secret.

```sh
make setup   # locked dependencies, the local model (2 GB), a new .env file, and the scan for secrets
make dev     # then open http://localhost:3000
```

Each key in `.env` adds one model. Without a key, the local model answers everything.

| Size | Model | Free key | Free limit |
| --- | --- | --- | --- |
| Small | gpt-oss-120b | [Groq](https://console.groq.com/keys), `GROQ_API_KEY` | 100 requests a day |
| Medium | Gemini 3.5 Flash-Lite | [Google](https://aistudio.google.com/apikey), `GEMINI_API_KEY` | See AI Studio |
| Large | GLM-5.3 | [OpenRouter](https://openrouter.ai/settings/keys), `OPENROUTER_API_KEY` | 50 requests a day |
| Local | llama3.2:3b in Ollama | None | None |

The limits are from 2026-12-28. The free tiers can use your prompts, so do not send private data. Google does not permit
its free tier in an application for users in the EEA, Switzerland, or the UK.

| Command | Result |
| --- | --- |
| `make demo` | Four fake models: no key and no Ollama. Has the "Disconnect the cloud" button. |
| `make start` | All services, with traces, metrics, and alerts in Docker. Grafana: http://localhost:3001 |
| `make test` / `make lint` | All tests / the linter and type checkers |
| `make eval` | Get and rate the evaluation answers |
| `make check` | Release gate. It fails if the router loses more than 5 quality points. |

## How it works

```mermaid
flowchart TD
  UI[Chat UI, Next.js] <-->|query in, stream out| G
  E[Evaluation] <-->|same API| G
  subgraph G[Gateway, FastAPI]
    R[1. Router] --> C[2. Recovery] --> M[3. Model client, LiteLLM] --> L[4. Cost ledger, SQLite]
  end
  G -->|easy| S[Small model, Groq]
  G -->|hard| A[Medium model, Google]
  G -->|many difficult parts| B[Large model, OpenRouter]
  G -->|private, or the others fail| O[Local model, Ollama]
  G -->|traces, metrics| T[Collector, Tempo, Prometheus, Grafana]
```

**Router** (`gateway/crosstown/router.py`). A pure function. It adds points for code, mathematics, data extraction,
writing, advice, many instructions, and long input. Below 0.35, the small model answers. At or above it, the medium
model answers. So one difficult part alone, such as a percentage, stays with the small model. Without a small cloud
model, the local model answers the easy questions, and the limit is 0.25. Only the highest score, 1.0, goes to the large
model, because its free limit is small. Only the 0.25 is measured. A manual selection always wins. A short follow-up
such as "make it faster" stays with the model of the last question, if that model is larger. "Try Medium" below an
answer of the small model corrects a wrong selection.

**Chats.** The History page shows the chats of each day, and searches, opens, and deletes them. You can copy an answer
or its code, edit your last question, and get a new answer. A deleted chat loses all its text, but its time and cost
stay in the totals. The line below an answer shows the model, why the router selected it, the time, and the cost. In a
wide window, drag the line between the chat and the city to change their widths. The Activity pages have the requests,
costs, and tests. The Profile page shows your use and deletes all your chats. The Privacy page tells what the app
stores, and how long.

**Recovery** (`recovery.py`, `breaker.py`). Each request tries each model one time only, in this order:

| Selected | Then |
| --- | --- |
| Small | Local, medium, large. With a difficult part: medium, large, local |
| Medium | Large, small, local |
| Large | Medium, small, local |
| Local | None. The question never goes to a provider |

A model that is not set up is not in the list. The local model is not in it if the chat is too long for it.

| Failure | Action |
| --- | --- |
| No token in the limit (small and medium 10 s, large 20 s, local 60 s) | Cancel the call and start the next model |
| Error before the first token | Start the next model and show a notice |
| Error after some tokens | Keep the partial text and start a new answer below it |
| HTTP 429 | Obey `Retry-After` and use the other models until then |
| 3 failures in sequence | Stop calls for 30 s, then send one test request |
| All models fail | Show an error and a Retry button, and keep the question |
| The user leaves or reloads the page | Continue the answer. The page shows it again from the start |
| The user selects Stop, or asks again in the same chat | Cancel the model call and save the partial text |

The time limit applies to the first token and to each token after it. A lost network gives no error, so an answer
would wait forever without the second use.

**Public mode** (`CROSSTOWN_PUBLIC=true`). For a site with many visitors. A login is never necessary.

- A random cookie separates the visitors. The database has only its hash. Without the cookie, the chats are lost.
- One visitor can ask 6 questions a minute and 40 a day. All visitors together can ask 400 a day.
- One network address can ask 100 questions a day, so a new cookie does not start a new limit. The host in front of the
  app must write the address in `X-Real-IP`.
- A question has a maximum of 8,000 characters. A long chat must start again.
- A chat is deleted 30 days after its last question.
- The page tells visitors that the providers can use their questions.

**Login with Google** (`gateway/crosstown/login.py`). Optional, for public mode. It stays hidden until
`CROSSTOWN_GOOGLE_CLIENT_ID` and `CROSSTOWN_GOOGLE_CLIENT_SECRET` are set. See `.env.example`.

- With a login, a person has the same chats on each device, for 30 days after the last question. Without it, a chat is
  deleted after one day. The chats of the browser move to the account at the login.
- After 90 days, a person must sign in again.
- The app asks Google only for the account number and the email. The account number is the key, because an email can
  change. The database has only the hash of the cookie, and a log out ends the login on the server.
- "Delete account" on the Profile page removes the email, the account number, and the text of all chats. The time and the cost stay in the
  totals, without a person. "Download your data" gives all chats and requests as a file.

The browser uses only the address of the web app, which forwards `/api` to the gateway. The gateway refuses other sites.
`SECURITY.md` has the trust boundaries, the limits, and the accepted risks.

**Container** (`Dockerfile`). One container has the web app and the gateway, in public mode and without the local model.
Only the web app is open to the internet. Run one copy only and give it a disk, because the chats are in SQLite and the
running answers are in memory. `ops/test-container.sh` builds it and tests it with fake models and 512 MB of memory.

**Cost.** `input tokens x input price + output tokens x output price`, at list price, although the free tier costs $0.
The local model costs $0. This does not include electricity. The large model uses the price of the version that is not
free. Each request keeps its price version. A stopped answer has no token count from the provider, so its count is an
estimate.

**City** (`web/lib/skyline.ts`, `web/lib/draw.ts`). Each building is one question with its newest answer, from the
newest 60 requests. "Answer again" and "Edit" build the same building again, on the same place. The Requests page keeps
the earlier answers as "replaced", because they have a cost.

| In the picture | Meaning |
| --- | --- |
| Color | The model: green is local, blue is small, red is medium, lilac is large |
| Train and signal | Your question, and the decision of the router |
| Height and lit windows | The time, from 0 s to 6 s or more, and the tokens |
| Crane | The answer runs. A crane that does not move is on an answer that did not complete |
| Broken tower next to a complete one | The first answer was lost, and the next model started a new one |
| Dashed track, and dark stripes in the disc | This model is not available |
| Bright buildings | The open chat. Click a different building to open its chat |
| Name of a district | Click it to see all the chats of this district, then select one if you want to |

In a window narrower than 1100 px, the city is a small strip without the list of a district. Use the History page there.

You type the question first, and its subject selects the district and the building (`district.py`). Words such as
"Goa" and "recipe" decide immediately. If no word agrees, the local model selects the district after the answer, so
it delays nothing and the question stays on your Mac. A chat stays in the district of its first question. The
animation never delays an answer. A deleted chat loses its building.

![The Requests page](docs/requests.png)

## Evaluation

The question: how much cost does the router save, and how much quality does it lose?

The results below are for two models only: the local model and gpt-oss-120b. In this section, "medium" is gpt-oss-120b.
It was the medium model until 2026-12-30, and it is the small model now. Gemini 3.5 Flash-Lite and GLM-5.3 are not
measured yet.

**The router meets the cost target and misses the quality target.** The final test ran one time, on 2026-12-28, with
100 queries that were not used for tuning. The threshold was 0.25. The costs use the price of 2026-12-20.

| Policy | Quality (0 to 100) | Cost of 100 queries | To the medium model |
|---|---|---|---|
| Router | 85.0 | $0.0105 | 36% |
| Medium only | 99.6 | $0.0387 | 100% |
| Local only | 77.2 | $0 | 0% |

| | Result | Target |
|---|---|---|
| Cost saving | 73% | 40% or more |
| Quality loss | 14.6 points (95% confidence interval: 9.0 to 20.2) | 5 points or less |

The router loses no quality on mathematics, code, and facts. The loss is from two types that have few difficult words:
open questions (router 77, medium 99) and data extraction (router 53, medium 100), where the local model often uses the
wrong JSON keys. The 50 tuning queries predicted a smaller loss of 6.6 points. `make check` fails with this router.

After this test, the router changed: it now sends data extraction, writing, and advice to the medium model. The result
above does not include these changes. On the 150 tuning queries, the loss is now 3.8 points (95% confidence interval:
2.3 to 5.3) and the saving is 52%, at the price of 2026-12-28. Most of this loss is from explanations and comparisons.
They stay local, because their long medium answers would decrease the saving to 30%. A fair test needs new queries:
`evals/queries.jsonl` has 100, and the 100 used ones are now tuning queries. The new test is not complete.

To repeat the test, first move `evals/answers/`, `evals/results.json`, and `evals/review.md` to another folder. If you
changed the router because of these results, also write new test queries.

1. Add `GROQ_API_KEY` and `GEMINI_API_KEY` to `.env`.
2. Run `make eval`. Each answer is saved, so a rate limit only stops it: run it again to continue.
3. Set `THRESHOLD` in `router.py` to the value that `make eval` shows. It uses the 150 tuning queries only.
4. Run `make eval-final` one time. It uses the other 100 queries. The Tests page, below Activity, shows the result.
5. Check 20 decisions of the judge in `evals/review.md`.

Of the 100 test queries, code checks 70: mathematics, Python with unit tests, data extraction, and facts. A Gemini
model rates the 30 open queries two times, with the answers in both orders. Model code runs in a macOS sandbox with
no network and no file writes. The targets are 40% less cost and a loss of 5 points or less.

## Limits

- Without public mode, the app is for one user on one computer. It has no login, and the gateway listens only on
  `127.0.0.1`.
- The router uses keywords. It can be wrong about a short question that is difficult.
- The districts use English words. For other languages, the local model selects the district.
- The local model is `llama3.2:3b`, which fits in 8 GB of RAM. With 16 GB, you can use `qwen3.5:4b`: run
  `ollama pull qwen3.5:4b`, set `CROSSTOWN_LOCAL_MODEL=ollama_chat/qwen3.5:4b` in `.env`, and start the app again. On 13
  open tuning queries, its quality was 87 and `llama3.2:3b` had 72. On a Mac with 8 GB, a long answer took 120 s, not
  40 s. The final test did not use this model.
- With 100 queries, a very small quality difference cannot be proved.
- LiteLLM is locked to 1.106.12. Version 1.107.0 was
  [compromised](https://docs.litellm.ai/blog/security-incident-oct-21-2026). Do not install it.

## Telemetry

`make start` sets `OTEL_EXPORTER_OTLP_ENDPOINT`. Then each answer has an "Open the trace" link. Traces have the request
ID. Metrics do not, because each ID would make a new time series. Neither has the text of a question. The alerts are
in `ops/alerts.yml`: error rate, slow first token, and daily cost. To test them, run
`promtool test rules ops/alerts_test.yml`.
