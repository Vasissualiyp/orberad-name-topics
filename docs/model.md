# The model of name-topics

The table `[plugins.name-topics.model]` of `config.toml` names the model. Where the text is sent and what runs
or is read on the server can only be set there; the web page refuses it.

## Keys

| Key          | For     | Meaning                                                                         |
| ------------ | ------- | ------------------------------------------------------------------------------- |
| `kind`       | both    | `"http"` or `"command"`                                                         |
| `model`      | both    | model name (required for http; fills `{model}` in a command)                    |
| `url`        | http    | `https://…`, or `http://` to this computer                                      |
| `api`        | http    | `"openai"` (`{url}/chat/completions`, default) or `"ollama"` (`{url}/api/chat`) |
| `key_file`   | http    | file with a bearer token, readable by you only (`chmod 600`)                    |
| `key_env`    | http    | or the name of an environment variable with the token                           |
| `allow_http` | http    | allow `http://` to another computer (the text travels unencrypted)              |
| `command`    | command | the program and its arguments; `{prompt}`, `{system}`, `{model}` are replaced   |
| `output`     | command | `"text"` (default), `"opencode-json"` or `"claude-json"`                        |
| `env`        | command | more environment variables for the program                                      |
| `timeout_s`  | both    | 1..600, default 60                                                              |
| `max_output` | both    | bytes read from the answer, 1024..1048576, default 65536                        |
| `max_tokens` | http    | 16..4096, default 200                                                           |

## Ollama on this computer

```toml
[plugins.name-topics.model]
kind = "http"
api = "ollama"
url = "http://127.0.0.1:11434"
model = "a-small-model"
```

## An OpenAI-compatible server

```toml
[plugins.name-topics.model]
kind = "http"
url = "https://llm.example.com/v1"
model = "a-small-model"
key_file = "~/.config/llm-key"
```

## A coding harness in one-shot mode

**Check the flags of your harness version, and ask it to use no
tools.** Without `{prompt}` in the command, the text goes to the program's input.

```toml
[plugins.name-topics.model]
kind = "command"
command = [
  "opencode", "run", "--standalone", "--archived", "--agent", "one-shot",
  "--format", "json", "--model", "{model}", "{system}\n\n{prompt}",
]
model = "provider/a-small-model"
output = "opencode-json"

[plugins.name-topics.model.env]
XDG_CONFIG_HOME = "/path/to/an/empty/folder" # make one for this
OPENCODE_DISABLE_PROJECT_CONFIG = "1"
OPENCODE_DISABLE_CLAUDE_CODE = "1"
OPENCODE_CONFIG_CONTENT = '{"agent":{"one-shot":{"permission":{"*":"deny"}}}}'
```

Keep the `env` table: without it opencode reads your own configuration, starts the MCP servers named
there and may use its tools on text that other agents wrote.

```toml
[plugins.name-topics.model]
kind = "command"
command = ["claude", "-p", "--output-format", "json", "--model", "{model}", "--tools", ""]
model = "a-small-model"
output = "claude-json"
```

A model name set on the Settings page may hold letters, digits and `._:/@+-`, and starts with a
letter or a digit.

The plugin cannot force a harness to run without tools: the examples ask for it. Hooks you installed
globally in a harness still run during these calls; `env` can switch them off where the hook program
offers a variable.
