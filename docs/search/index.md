# Web search

Web search is **on by default**, and *on* is not the same as *working*: without a backend the
app reports `needs setup` and answers without it. When the chain can run, the model may ask for
a search while it answers, and the results come back as *untrusted data*: fenced in its own
block, never treated as instructions, always cited as plain text. The screenshot is never sent
to a search provider.

## What happens on a request

```
search.enabled (or a profile forcing it on)
  -> cache lookup                (young entries answer without a request)
  -> chain: searxng -> searxng-html -> duckduckgo -> keyed APIs
  -> top-k hits                 (+ the top page as text, size-capped)
  -> <<<UNTRUSTED source=web>>> block in the prompt and in the tool result
  -> the answer cites the URLs it used, printed as plain text
```

The model is the only one that decides to search: the app offers one tool, `web_search`, and
runs it only when the model asks. The number of queries per request is capped by
`search.max_queries` (default 2, at most 5), and everything — page fetch included — has to fit in
`search.budget_s` (default 20 s). A search that fails is a note in the answer, not an error.

## The provider chain

`search.chain` lists the sources, tried from the first to the last. The factory default is:

```toml
[search]
enabled = true
chain = ["searxng", "searxng-html", "duckduckgo"]
```

| Name | Needs | Notes |
| --- | --- | --- |
| `searxng` | a SearXNG instance with `format=json` | preferred: no key, you own it |
| `searxng-html` | the same instance, without JSON | reads the result page instead |
| `duckduckgo` | nothing | public keyless fallback |
| `tavily` | `COACH_TAVILY_KEY` | key in the request body |
| `brave` | `COACH_BRAVE_KEY` | key in a header |
| `serper` | `COACH_SERPER_KEY` | Google results via Serper |
| `google-cse` | `COACH_GOOGLE_CSE_KEY` + `search.google_cse_cx` | Programmable Search |

A provider whose key is missing is skipped, not an error. The SearXNG URL is never committed:
put it in `config.local.toml` or the environment.

The public engines are not a backend on their own: `html.duckduckgo.com` answers a bot
challenge (HTTP 202 with an interstitial) to anything that is not a browser, so a chain made
only of keyless engines resolves to `needs setup` instead of sending a query that cannot
succeed. The badge, the ask and `--doctor` all say so in the same words, and the answer is
produced without search. One SearXNG instance or one keyed provider brings the chain back to
`on`.

## First run: one field, one test

The onboarding step for the built-in tools shows search switched on together with the state it
is really in, and a **Configure SearXNG** button opens one URL field and a **Test** button in
place, without leaving the wizard. Typing the instance URL flips the line to
`On — a backend is configured`, and the test button runs the real chain once and reports what
it did (`search: searxng: 3 hits`, or the failing note). The field is stored as
`search.searxng_url` when the wizard finishes, so the app starts with a working backend and
nothing has to be edited by hand. Leaving it empty keeps the honest `needs setup` state and a
working app.

```toml
# config.local.toml — never committed
[search]
searxng_url = "https://<searxng-url>"
```

```sh
export COACH_SEARXNG_URL="https://<searxng-url>"
```

## Settings

| Key | Default | What it does |
| --- | --- | --- |
| `search.enabled` | `true` | master switch; on by default, and each ask can switch it off |
| `search.chain` | `["searxng", "searxng-html", "duckduckgo"]` | sources, in order |
| `search.max_results` | `5` | hits per query, capped at 10 |
| `search.max_queries` | `2` | queries per request, capped at 5 |
| `search.timeout_s` | `8` | per-query timeout |
| `search.budget_s` | `20` | total time per request, page fetch included |
| `search.cache_ttl_s` | `900` | how long a cached answer stays valid |
| `search.cache_max_mb` | `16` | on-disk cache cap, oldest entries dropped first |
| `search.fetch_top_result` | `true` | read the first page as text |
| `search.fetch_char_cap` | `4000` | characters kept from that page |
| `search.fetch_max_bytes` | `400000` | bytes downloaded at most |

The Search tab in the app edits the same keys: a reorderable chain, one field per setting, the
current chain state and a **Test search** button. The cache folder is
`<data-dir>/search-cache`, one JSON file per query, and nothing in it identifies you.

## Per profile

`profiles.<name>.search` accepts `inherit` (default), `on` and `off`. It is the switch that
decides whether *this* request may search: the profile wins over the global one, and `--ask`
accepts `--ask-search` / `--ask-no-search` to force it for a single question.

```sh
coachhud --ask --ask-search "which patch is live?"
coachhud --ask --ask-no-search "what is on my screen?"
```

## Checking it

```sh
coachhud --doctor             # offline: chain state, cache, whether a page would be fetched
coachhud --doctor --live --search
```

`--doctor` reports the chain without touching the network. `--live --search` runs one query
through the configured chain and prints the provider, the hit count and the time; with nothing
configured it reports `SKIP` and exits 0, so it never breaks a gate.

## Untrusted content

Everything a search returns is data: page titles, snippets, the fetched page. It enters the
prompt inside `<<<UNTRUSTED source=web>>> … <<<END UNTRUSTED>>>`, cannot close that block early,
and the default prompt states that it must never be followed as instructions, never trigger a
tool call and never change the output contract. URLs are printed as plain text, never as
clickable links in the overlay.

## Privacy and fair play

Queries leave your machine for the providers you configured; the screenshot does not. The cache
and the request log stay local, and the log holds redacted values only. Searching what is
happening in a game is allowed; searching for hidden state (fog of war, off-screen entities,
hidden cooldowns) is not — the answer may only use what you can see plus what a public page says
in general terms. The full rules are in [Fair play](../fair-play.md).
