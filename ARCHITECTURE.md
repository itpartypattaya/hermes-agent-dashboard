# How it is built

For whoever changes the code, a person or a model. What the dashboard shows and how to set it up is in the [README](README.md).

## The way of the data

```
state.db, cron/, config.yaml, memory, logs/, gateway_state.json
        read only  →  gen_*.py, one card each  →  build.py  →  HTML files  →  web server, or the frame in Hermes
                      numbers, then HTML        one page a language
```

A build is one process that reads, writes the pages and ends. Nothing runs between builds except the settings page of a separate installation.
Python 3.9 and its standard library, no packages.

There are two ways to run it, from the same engine:

| | Separate installation | Plugin of Hermes |
|---|---|---|
| Started by | cron of the owner, `bin/hermes-agent-dashboard` | `plugin/dashboard/plugin_api.py`, when the page is opened |
| Settings | `dashboard.json`, the settings page | `embedded.py`, and a `dashboard.json` in the folder of the plugin |
| Writes to | `paths.out_dir`, `cache/` | only the folder Hermes gives the plugin |
| Languages in a build | all in `i18n.languages` | the one Hermes is in; pages of the others are removed |
| Around the page | its own menu and switches | title, tabs and scrolling drawn by `plugin/desktop/plugin.js` |

In the code the second one is `cfg.data` being set. `tools/build_plugin.py` makes the tree of the plugin; the modules in `NOT_IN_PLUGIN` are not in it, so nothing
else may import them without a check.

## Which file for what

- `build.py`: the order of a build and the sections of the page. `render.py`: the frame of the page, menu, scripts.
- `config.py`: `dashboard.json` and its defaults. `settings.py`, `settings_schema.py`: the form that edits it.
- `common.py`: paths, time, the database, and **who paid**: `primary_cond()`, `paid()`, `free_cond()`, `fallback()` are the only place where a request
  is called the main model, a paid reserve or free. A card that counts by itself will disagree with the one beside it.
- `gen_<name>.py`: one card or section. `usage_history.py`, `quota_history.py`, `history.py`: what is kept after Hermes deletes it.
  `usage_history.py` also keeps `kept_lines`, who wrote every message, when and with which tool: a question about these goes to `message_lines()` in
  `common.py`, not to `messages`, where SQLite reads gigabytes of text to answer it. A build asks each question once (`recall()`), though the agent goes on writing.
- `provider_status.py`, `gen_memory_map.py`: the only questions to the command `hermes`.
- `provider_log.py`: when and why a provider last refused, from `logs/errors.log`. Only the time, the provider and one word for the reason leave it.
- `gen_speech.py`: who turns speech into text, from `stt` of config.yaml and the words the core writes into `logs/agent.log`; the contract test compares them.
- `price_list.py`: what a model costs per million tokens, from the public list Hermes keeps in its home (`models_dev_cache.json`).
- The defaults of Hermes, for the Config page inside it: `plugin_api.py` reads `DEFAULT_CONFIG` of `hermes_cli.config`, a module Hermes publishes for plugins, and
  hands it to the build on the standard input (`--defaults`, `cfg.defaults`). The build itself imports nothing of the core.
- `unroot.py`: a build by root that gives its rights away; not in the plugin.
- `whose.py`: whether the agent belongs to the user who builds, and whether that user gets to it: `out_of_reach()` ends a build before it puts an empty page in the place of a good one,
  `unreadable()` names in the log what is there but closed. What is printed as a command goes through `shlex.quote()`, and none is given for a path the agent may have chosen.
- `is_there()` in `common.py`, not `Path.is_file()`, where a closed file must not look like none: since Python 3.14 the latter says False instead of raising.
- `setting_notes.py`: what a setting of Hermes does, in one sentence, for the same page. Written here and checked against the code of Hermes; the contract
  test finds a setting that was renamed or dropped, not one whose meaning has changed.
- `i18n.py`, `locales/*.json`: the English text is the key; `Style` is what a language does with numbers, dates, plurals and marks.
- `assets/`: the styles and scripts, put into the page by the build.

## Borders that must hold

1. **Read only.** `state.db` is opened with `connect_ro()`, other databases with `?mode=ro`. Nothing of the agent is ever written.
2. **No files with keys.** `.env` and `auth.json` are not opened. The state of keys is what `hermes auth list` prints.
3. **What is not known is "—"**, not zero, and an estimate is called one. A reader that fails returns "not known", and the card says so.
4. **A section fails alone.** Every one is called through `_safe()` in `build.py`; with `detail=False` where an error could quote private text.
5. **Data is text.** Everything from outside goes through `esc()`, values in SQL through parameters or `sql_str()`.
6. **The page of the plugin sends nothing** and runs only scripts with the word of its build (`cfg.nonce`).
7. **No private strings in the repository.** The demo and the tests are made up; the hygiene test looks for the rest.
8. **Nothing of another user is started.** The agent writes into its home, so whatever a build starts from there, or gives that home to, asks `other_agent()` in
   `whose.py` first; `git` goes through `sysinfo.git()`,
   except in `gen_config.py`, which is not started at all then. A module is started with `START` of `config.py`: `python -m` looks in the current folder first (the plugin uses it with `cwd=ROOT`).
9. **Root stays out of the home of another user's agent.** Before the fork root looks there for two things only: whose the files are (`whose.agent_of()`) and, unless told
   another place, `dashboard.json`. Then `unroot.py` forks, the child becomes that user and runs `_make()`, and root does four small jobs for it; one of them opens a file it
   left itself in the cache, and looks at what it has opened. A new thing only root can do is a new branch in `_serve()`, which checks every word of the child, and a field of
   `Config` that is `None` elsewhere. The way of v0.21.2, by root alone, is taken only on the first word of the child, before it has seen anything of the agent: no
   state of the agent's files may lead there. The memory of the child is a copy of that of root, so it must not start another program before `become()`.

## To add a card

1. Read and count in `gen_<name>.py`, in a function without HTML; draw in another one.
2. Call it in `build.py` through `_safe()`.
3. Every text through `_()`, then `python tools/extract_strings.py all` and the eight files in `locales/`.
4. Data for it in `tools/make_demo.py`: `python tools/make_demo.py demo` shows it without an agent.
5. A test of what the reader should see, also with no data, with an old `state.db` and in Arabic, where the page is mirrored.
6. A field Hermes writes and nobody read before: also in `contract/`, which runs against the real Hermes.

Tests: `python -m unittest discover -s tests`. `main` takes changes by pull requests with green checks, releases too.
