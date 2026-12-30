# orberad-name-topics

<img src="docs/orberad.svg" align="right" width="72" alt="The logo of Orberad">

A short **topic** of one to three words beside each agent's name (`invoice tests`) and, if you ask
for it, a **one-line summary** of what the agent is doing or asking. A plugin for
[Orberad](https://github.com/Vasissualiyp/orberad).

<img src="docs/screenshots/list.png" width="520" alt="Four agents in the list, each card with a grey topic badge such as invoice tests">

## What it does

- The topic is a grey badge on the agent's card; the summary is its tooltip.
- A model you name makes them, in the background and rarely: a topic when an agent has none or its
  task changed a lot (and the last one is at least 30 minutes old), a summary when the agent's text
  changed (at most every 10 minutes), at most 40 calls a day (UTC) and 4 a pass.
- Without a model, or when the day's calls are used up, the topic is made of the first words of the
  task, and no summaries are made.

## What you need

- [Orberad](https://github.com/Vasissualiyp/orberad) with plugin interface 1.12 or newer (below 2).
- Optional: a model (an OpenAI- or Ollama-compatible HTTP server, or a program such as a coding
  harness in one-shot mode).
- No third-party Python package and no other plugin.
- The work runs in the web server. **Enable it on one machine only**: every web server with the
  plugin enabled makes its own calls.

## Install

1. [Install Orberad](https://github.com/Vasissualiyp/orberad#install).
2. Add the plugin:

   ```sh
   orberad plugin add https://github.com/Vasissualiyp/orberad-name-topics
   ```

3. It is off until you turn it on. With Ollama on the same computer, add to `config.toml`:

   ```toml
   [plugins.name-topics]
   enabled = true
   summary = true

   [plugins.name-topics.model]
   kind = "http"
   api = "ollama"
   url = "http://127.0.0.1:11434"
   model = "a-small-model"       # a model you have pulled
   ```

   Without the `model` table the topics are made of the task's words. Other servers and harnesses:
   [docs/model.md](docs/model.md).

4. Restart the server: `orberad web restart`.
5. See that it works: within half a minute the cards of the list carry a badge, and
   `orberad name-topics` lists the topics.

### From a checkout

Name the folder in the config file in place of `orberad plugin add`, then restart the server:

```toml
[plugins]
paths = ["~/src/orberad-name-topics"]
```

### Update, switch off, remove

```sh
orberad plugin update name-topics      # for a plugin added from git
orberad plugin disable name-topics     # `orberad plugin enable name-topics` turns it on again
orberad plugin remove name-topics      # keeps your settings; --purge deletes its stored data too
orberad web restart                    # after any of these
```

A checkout named in `[plugins] paths` is updated with `git pull` and removed by taking it out of the
file. More: [plugins in Orberad](https://github.com/Vasissualiyp/orberad/blob/main/docs/plugins.md).

## Use it

There is nothing to press: open the list of agents. To see what was made, and by what:

```
$ orberad name-topics
box1/fake-4168f7421cf0  reading index  model  16s  Builds an index of the notes
box1/fake-c740d1c76982  invoice tests  model  11s  Runs the tests and waits for approval
model: http openai a-small-model, calls today: 8/40
$ orberad name-topics test "please fix the flaky invoice archive tests"
invoice tests
```

`--json` prints the same as one object. `test` asks the model once (it counts against the day's
cap), exits with 3 when that fails and 2 without a model. An agent may list the topics but may not
run `test`.

The picture and the output show made-up data; the answers come from a stand-in model.

## Settings

In `[plugins.name-topics]`.

| Setting             | Default                                                     | Meaning                                                             |
| ------------------- | ----------------------------------------------------------- | ------------------------------------------------------------------- |
| `enabled`           | `false`                                                     | turn it on                                                          |
| `summary`           | `false`                                                     | also make one-line summaries                                        |
| `keywords_fallback` | `true`                                                      | a topic from the task's words when no model answer can be had       |
| `max_per_day`       | `40`                                                        | model calls a day (UTC), 0 to 10000                                 |
| `max_per_pass`      | `4`                                                         | 1 to 50                                                             |
| `interval_s`        | `30`                                                        | seconds between passes, 5 to 3600                                   |
| `topic_min_gap_s`   | `1800`                                                      | 0 to 86400                                                          |
| `summary_min_gap_s` | `600`                                                       | 0 to 86400                                                          |
| `max_input_chars`   | `2000`                                                      | 200 to 8000                                                         |
| `summary_words`     | `["working", "needs_permission", "waiting_input", "error"]` | states that get summaries                                           |
| `model` (table)     | none                                                        | see [docs/model.md](docs/model.md); absent or `kind = ""`: no model |

The Settings page (the "Settings" link of the plugin on the Plugins page) can change the settings
above except `[plugins.name-topics.model]`, of which it can change only the model name. A change needs a
restart of the server. A bad value gives the default, and `orberad name-topics` says so.

## Privacy and security

Only what goes to the model you configured:

- for a topic: the task, the last prompt (300 characters) and the place (the directory, shortened);
- for a summary: the task, the last output (800 characters) and what the agent asks for.

It is redacted with core's secret patterns (and `ORBERAD_REDACT_EXTRA`), which is best effort, and
capped at `max_input_chars`. **The agent's screen is never sent.** The reply is not trusted: only a
JSON object of the exact shape is used, shown as plain text.

A command runs in a new empty directory with a cleaned environment and bounded time and output. It
never shows up as an agent. A harness may still list such one-shot sessions in its own session list.

Topics and summaries are kept in `<state>/plugins/name-topics/topics.json`, each topic with the first 200
characters of the task it was made from. Those of agents gone from the fleet are dropped after 7 days.

The plugin cannot force a harness to run without tools: see [docs/model.md](docs/model.md).

## Limits / not verified yet

- No topic in the chat header or in terminal titles.
- On a card with a long title the badge can be cut off.
- The tests use a stand-in model. No real model server or harness was tried.

## For other plugins

- card field: `card.x["name-topics"] = {"topic": str, "summary"?: str}`;
- bus event: `name-topics.changed {"refs": [ref]}`, after which core computes that field again.

## Development

Python 3.11 or newer and a checkout of orberad. The plugin itself is not installed: the tests
load it from this directory.

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e "path/to/orberad[dev]"   # pytest, Playwright, ruff
playwright install chromium                    # for the browser tests

python -m pytest -q                            # -m "not e2e" leaves the browser tests out
ruff format --check . && ruff check .
orberad plugin check .
```

## Licence

AGPL-3.0-or-later, see [LICENSE](LICENSE).
