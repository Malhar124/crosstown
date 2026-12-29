# Security

This file tells what the app protects, how, and what it does not protect. No app is fully secure.

**Report a problem:** use "Report a vulnerability" on the Security tab of the GitHub repository. Do not open a public
issue.

## Trust boundaries

| Boundary | Data that you cannot trust | Protection |
|---|---|---|
| Browser to web app | Address, cookies, headers | The host writes `X-Real-IP`. `web/proxy.ts` permits only the scripts of the page |
| Web app to gateway | The full request: the web app only forwards it | `gateway/crosstown/app.py` checks the origin, the address, the limits, the input, and the visitor |
| Gateway to a model | The answer. A question can control it | An answer is only text. It has no tools and no access to data. The browser shows no HTML and no images from it |
| Gateway to Google | The reply to a login | `login.py` checks the state, the nonce, PKCE, the issuer, the audience, and the time |
| Gateway to the database | Nothing: only the gateway uses the file | SQL with parameters, file permissions `0600`, only hashes of cookies |

The gateway listens only on `127.0.0.1`. Local mode has no visitors: one person uses it on one computer.

## Roles

There is no administrator role, and no route shows the data of all visitors.

| Role | Rights |
|---|---|
| Guest (a random cookie) | Their own chats, requests, and costs. A chat is deleted after one day |
| Account (login with Google) | The same, on each device. A login ends 30 days after the last question, and always after 90 days |

A chat of a different visitor and a chat that does not exist give the same reply.

## Routes without a visitor

`/evals` (public test results), `/login`, `/login/callback`, and `/logout` (ends only the login of its own cookie). A
test fails if a new route does not use the visitor and is not on this list. All routes have the origin check and the
request limit. The web app also has `/health`.

## Limits in public mode

| Limit | Value |
|---|---|
| Questions of one visitor | 6 a minute, 40 a day |
| Questions of one network address | 100 a day |
| Questions of all visitors | 400 a day |
| Requests of one network address | 300 a minute |
| Login replies and downloads of one network address | 10 a minute |

The address limits are in memory, so a restart sets them to zero. The other question limits are in the database.

## Accepted risks

- **Many addresses.** A person with many network addresses can use all 400 questions of a day. The models then stop
  until the next day. They cost nothing, because the keys are for free tiers.
- **Shared address.** The people in a large network share its limit of 100 questions a day.
- **The host.** If the host does not replace `X-Real-IP`, a visitor can select their own address limit.
- **The model providers.** They get the text of each question, and the free tiers can use it. The Privacy page tells this.
- **Text in the database.** It is not encrypted. A person with access to the server can read it.
- **Styles.** The policy permits styles in elements, because React and KaTeX need them. It does not permit scripts there.
- **An answer that is slow to format.** It can stop the browser tab of its own visitor for some seconds, but not the server.
- **KaTeX 0.16** has a Low advisory (GHSA-238p-pmpm-9mq7). The app does not use the trust setting, and `rehype-katex` does
  not work with the corrected version. Look again at each Dependabot report.
- **No alerts.** The log has each refused request, without personal data. Nobody gets a message about it.

## After a leak

1. **Stop the use.** Make a new key at the provider, change it in the host, and delete the old one:
   [Gemini](https://aistudio.google.com/apikey), [Groq](https://console.groq.com/keys),
   [OpenRouter](https://openrouter.ai/settings/keys), [Google login](https://console.cloud.google.com/auth/clients).
2. **End all logins** if a cookie or the database leaked: delete all rows of the table `logins`, then restart.
3. **Look at the log** for `Refused` and `A login failed`, and at the use of the keys at each provider.
4. **Remove the secret from git** only after step 1. A copy can exist, so a new key is always necessary.
5. **Tell the people** if their chats or emails leaked. Ask for legal advice first: some laws give only 72 hours.
6. **Write a test** that fails because of the cause. Then correct the cause.
