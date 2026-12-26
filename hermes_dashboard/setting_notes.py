"""What a setting of Hermes does, in one sentence: the line under its name in the Config view inside Hermes.

Hermes has no such texts to give: its settings screen describes a few dozen settings, and the comments in config_defaults.py are for
developers and at times wrong. So each sentence is written here and checked against the code of Hermes; after # stands where to look when
Hermes changes. Rules: what happens, not the name in other words; if the setting works only under a condition, the sentence says so; no
numbers and no defaults (the default stands beside it, and changes); no advice. A setting that could not be checked has no sentence.
"""
from __future__ import annotations

from .i18n import _

# Not in DEFAULT_CONFIG as such, so the contract test cannot tell whether Hermes still has them: the parts of `model`, whose default is an
# empty text; a reserve; what the page itself puts together; and settings Hermes reads without giving them a default.
NO_DEFAULT_KNOWN = frozenset((
    "model.default", "model.provider", "model.base_url", "fallback_providers.1.model", "auxiliary.*", "agent.reasoning_effort", "stt.provider",
    "display.tool_progress", "group_sessions_per_user",
))


def notes() -> dict[str, str]:
    """{the name of a setting: what it does}, in the language of the build."""
    return {
        # ── model and reserves
        "model.default": _("The model that answers you"),  # hermes_cli/runtime_provider.py
        "model.provider": _("The service the model is reached through"),  # hermes_cli/runtime_provider.py
        "model.base_url": _("The address of the service for the model, if it is not the usual one"),  # hermes_cli/runtime_provider.py
        "fallback_providers": _("Models that step in when the main one fails, in this order"),  # hermes_cli/fallback_config.py
        "fallback_providers.1.model": _("The model that steps in when the main one fails"),  # hermes_cli/fallback_config.py
        "auxiliary.*": _("Small jobs around the answer; each can have a model of its own"),  # agent/auxiliary_client.py
        "auxiliary.vision.model": _("Describes pictures for a main model that cannot see them; if a model is set here, it usually does so for every main model"),  # agent/image_routing.py
        "auxiliary.compression.model": _("Writes the summary when a long chat is compressed; with a ChatGPT sign-in OpenAI usually does it itself"),  # agent/context_compressor.py, agent/native_compaction.py
        "auxiliary.approval.model": _("Judges risky commands while approvals.mode is smart, and new cron jobs in every mode"),  # approval/smart.py, tools/cronjob_consent.py
        "auxiliary.mcp.model": _("Answers MCP servers that ask Hermes for the reply of a model, unless the server names one itself"),  # tools/mcp/elicitation.py
        "auxiliary.title_generation.model": _("Gives chats their titles"),  # agent/title_generator.py
        "auxiliary.tts_audio_tags.model": _("Adds laughs, sighs and other marks to a text before Gemini or xAI speaks it, if such marks are switched on for that service"),  # speech/synthesis/providers.py
        "auxiliary.triage_specifier.model": _("Turns a short note on the Kanban board into a full task"),  # hermes_cli/kanban_specify.py
        "auxiliary.kanban_decomposer.model": _("Splits a Kanban task into smaller ones"),  # hermes_cli/kanban_decompose.py
        "auxiliary.profile_describer.model": _("Writes the short description of an agent"),  # hermes_cli/profile_describer.py
        "auxiliary.curator.model": _("Merges similar skills while curator.consolidate is on; used only together with a provider other than auto"),  # agent/curator.py
        "auxiliary.monitor.model": _("Rates how urgent new mails and the like are, for cron jobs that report only the important ones"),  # cron/scripts/classify_items.py
        "delegation.model": _("The model of subagents; empty means the one of the main agent"),  # agent/subagents/config.py
        "delegation.provider": _("The service for the model of subagents; empty means the one of the main agent"),  # agent/subagents/config.py
        "delegation.max_iterations": _("How many steps a subagent may take before it is stopped"),  # agent/subagents/config.py
        "delegation.reasoning_effort": _("How long subagents think before they answer; more is slower and costs more"),  # agent/subagents/config.py
        "delegation.max_concurrent_children": _("How many subagents of one task may work at once; the same number limits such tasks in the background"),  # agent/subagents/config.py, waves.py, background.py
        "delegation.inherit_mcp_toolsets": _("Whether a subagent with a limited set of tools keeps the MCP servers of the main agent"),  # agent/subagents/toolsets.py
        "prompt_caching.cache_ttl": _("How long Claude and a few other models keep the start of a chat ready, so that it costs less; most others ignore this setting"),  # agent/prompt_caching.py, agent/agent_runtime_helpers.py
        "model_catalog.url": _("Where Hermes gets its lists of suggested models for OpenRouter and Nous from"),  # hermes_cli/model_catalog.py
        # ── how the agent works
        "agent.max_turns": _("How many steps the agent may take on one request before it is stopped"),  # hermes_cli/config.py: resolve_turn_limit
        "agent.reasoning_effort": _("How long the model thinks before it answers; more is slower and costs more"),  # hermes_constants.py: resolve_reasoning_config
        "agent.restart_drain_timeout": _("How many seconds an answer in progress may still take when Hermes is stopped; a normal restart waits until it is finished"),  # gateway/restart.py, gateway/restart_when_idle.py
        "agent.clarify_timeout": _("How many seconds the agent waits for your answer to its question before it goes on without it"),  # approval/clarify_gateway.py
        "agent.disabled_toolsets": _("Groups of tools the agent does not get"),  # agent/agent_init.py
        "tool_loop_guardrails.hard_stop_enabled": _("Whether an answer is stopped when a tool other than commands, code or web pages keeps failing; messengers and cron jobs have a switch of their own"),  # agent/tool_guardrails.py
        "tool_loop_guardrails.non_interactive_hard_stop_enabled": _("Whether an answer in messengers and cron jobs is stopped when one tool keeps failing; there nobody is watching"),  # agent/tool_guardrails.py
        "tool_loop_guardrails.hard_stop_after.exact_failure": _("After how many identical failed calls of a tool the next one is refused"),  # agent/tool_guardrails.py
        "tool_loop_guardrails.hard_stop_after.same_tool_failure": _("After how many different failed calls of one tool the answer is stopped, if that stop is on"),  # agent/tool_guardrails.py
        "tool_loop_guardrails.hard_stop_after.idempotent_no_progress": _("After how many identical calls with the same result the next one is refused; for commands and the like only a warning"),  # agent/tool_guardrails.py
        "goals.max_turns": _("How many times the agent may go on by itself towards a goal before it pauses"),  # hermes_cli/goals/manager.py
        "cron.wrap_response": _("Adds the name of the job and how to stop it to every message a cron job sends"),  # cron/scheduler_delivery.py
        "file_read_max_chars": _("How much of a file the agent may read at once, in characters"),  # tools/builtin/files/tool.py
        "tool_output.max_bytes": _("How much of the output of a command the agent sees, in characters; of a longer one the middle is cut out"),  # tools/results.py, tools/terminal_tool_result.py
        "tool_output.max_lines": _("How many lines of a file the agent may read at once"),  # tools/builtin/files/models.py
        "tool_output.max_line_length": _("After how many characters a line of a file is cut"),  # tools/builtin/files/operations.py
        "tools.tool_search.enabled": _("Keeps the full descriptions of MCP, plugin and rarely used tools out of each request; the agent searches for them"),  # tools/deferral.py
        "tools.tool_search.threshold_pct": _("How much of the context the short list of searchable tools may take, in percent; Hermes also has a fixed limit"),  # tools/deferral.py
        "tools.tool_search.max_search_limit": _("How many tools the search may return for one query at most"),  # tools/deferral.py
        "timezone": _("The time zone the agent lives in; empty means the one of the computer Hermes runs on"),  # hermes_time.py
        # ── memory and long conversations
        "compression.enabled": _("Whether the older part of a long chat is replaced by a summary"),  # agent/agent_init.py: _parse_compression_config
        "compression.threshold": _("How full the context gets before a long chat is compressed, as a share; for most models Hermes raises a low value"),  # agent/context_compressor.py: _effective_threshold_percent
        "compression.tail_mode": _("How much of the latest part of a chat stays word for word: lean keeps little, legacy the share in compression.target_ratio"),  # agent/context_compressor.py: tail_token_budget
        "compression.target_ratio": _("How much stays word for word, as a share of the size at which compression starts; only if compression.tail_mode is legacy"),  # agent/context_compressor.py: tail_token_budget
        "compression.protect_last_n": _("How many of the last messages Hermes tries to keep word for word; it takes only a few even if more are set"),  # agent/context_compressor.py: _find_tail_cut_by_tokens
        "compression.protect_first_n": _("How many of the first messages stay word for word when a chat is compressed for the first time; not later"),  # agent/context_compressor_window.py: _effective_protect_first_n
        "compression.hygiene_hard_message_limit": _("After how many messages a chat in a messenger is compressed in any case; with compression off the oldest are left out"),  # gateway/run_turn_hygiene.py
        "memory.memory_enabled": _("Whether the agent keeps notes of its own between chats"),  # tools/memory_tool.py
        "memory.user_profile_enabled": _("Whether the agent keeps notes about you"),  # tools/memory_tool.py
        "memory.provider": _("The memory plugin that works beside the built-in notes; empty means only the notes"),  # agent/memory_provider.py
        "memory.memory_char_limit": _("How long the agent's own notes may get, in characters; they go into every chat"),  # tools/memory_tool_store.py
        "memory.user_char_limit": _("How long the notes about you may get, in characters; they go into every chat"),  # tools/memory_tool_store.py
        "memory.nudge_interval": _("After how many of your messages the agent looks for something to remember"),  # agent/review_signals.py
        "skills.index_desc_limit": _("How much of each description the agent sees in the list of skills, in characters; more costs tokens"),  # agent/skill_utils.py: get_skill_desc_limit
        "skills.guard_agent_created": _("Whether skills the agent writes in a chat are checked for dangerous code; those it writes in the background always are"),  # tools/skill_manager_tool.py: _scan_required
        "skills.write_approval": _("Whether changes the agent makes to skills wait for your approval"),  # approval/write_approval.py
        "curator.enabled": _("Whether skills the agent made and nobody uses are tidied up from time to time"),  # agent/curator.py: should_run_now
        "curator.consolidate": _("Whether a model also merges similar skills; that costs tokens"),  # agent/curator.py: get_consolidate
        "curator.stale_after_days": _("After how many days without use a skill is marked as stale"),  # agent/curator.py
        "curator.archive_after_days": _("After how many days without use a skill goes to the archive; it can be brought back"),  # agent/curator.py
        "curator.prune_builtins": _("Whether unused skills that came with Hermes are archived too"),  # tools/skill_usage.py
        "curator.backup.enabled": _("Whether the skills are copied before similar ones are merged; without this they cannot be rolled back either"),  # agent/curator_backup.py
        "curator.backup.keep": _("How many copies of the skills are kept; new ones are made automatically only if curator.consolidate is on"),  # agent/curator_backup.py
        # ── safety
        "approvals.mode": _("Who decides about risky commands: manual asks you, smart lets a model judge first, off runs them without asking"),  # approval/context.py
        "approvals.timeout": _("How many seconds Hermes waits for your approval of a command; without an answer it does not run"),  # approval/context.py
        "approvals.cron_mode": _("What a cron job does with a risky command: deny refuses it, approve runs it; not used while approvals.mode is off"),  # approval/gate.py
        "approvals.destructive_slash_confirm": _("Whether commands that drop a chat or a part of it, such as /new and /undo, ask first"),  # gateway/run_busy.py
        "command_allowlist": _("Kinds of risky commands that run without asking because you allowed them permanently"),  # approval/gate.py: _permanent_set
        "security.redact_secrets": _("Hides keys and passwords in what the tools return and in the logs"),  # agent/redact.py
        # ── terminal, web and other tools
        "terminal.backend": _("Where the commands of the agent run: on the computer Hermes runs on, in a container or on another machine"),  # terminal_backends/
        "terminal.env_passthrough": _("Environment variables the agent's commands get although Hermes would hold them back; its own keys and tokens never"),  # terminal_backends/env_passthrough.py
        "terminal.shell_init_files": _("Files the shell reads before the agent's commands, instead of its usual ones; only if terminal.backend is local"),  # terminal_backends/local.py
        "browser.cdp_url": _("The address of a running browser the agent uses instead of starting its own"),  # browser/session_cdp.py
        "x_search.model": _("The Grok model that searches X for the agent"),  # plugins/web/xai/x_search.py
        # ── voice
        "tts.provider": _("The service that reads answers aloud"),  # tools/tts_tool.py
        "tts.edge.voice": _("The voice, if answers are read by Edge"),  # speech/synthesis/providers.py
        "tts.openai.voice": _("The voice, if answers are read by OpenAI"),  # speech/synthesis/openai_compatible.py
        "stt.enabled": _("Whether voice messages are turned into text"),  # speech/transcription/transcriber.py
        "stt.provider": _("The service that turns speech into text"),  # speech/transcription/transcriber.py
        "stt.language": _("The language you speak; empty means it is detected; a language set for the service itself comes first"),  # speech/transcription/transcriber.py: _resolve_stt_language
        "stt.local.model": _("The model that turns speech into text on the computer Hermes runs on; a larger one is more accurate and slower"),  # speech/transcription/transcriber.py
        "stt.local.language": _("The language for the model on the computer Hermes runs on; empty means the one in stt.language"),  # speech/transcription/local.py
        "voice.voice_chat_mode": _("What a voice chat in the desktop app runs on: a live voice model, or one step after another: speech to text, the answer, reading it aloud"),  # speech/voice/live_engines.py
        # ── display
        "display.show_reasoning": _("Whether you see what the model thinks; in messengers it stays hidden until you turn this on yourself"),  # gateway/display_config.py
        "display.busy_input_mode": _("A message sent while the agent works: interrupt makes the agent turn to you at once, queue lets the message wait, steer adds it at the next step"),  # gateway/run_busy.py
        "display.language": _("The language of the built-in messages of Hermes, not of the answers"),  # agent/i18n.py
        "display.interim_assistant_messages": _("Whether you see what the agent says between its steps"),  # gateway/run_turn.py
        "display.tool_progress": _("How much you see of the tools while the agent works"),  # gateway/display_config.py
        "display.tool_progress_grouping": _("How the steps are shown in messengers: accumulate keeps them in one message, separate sends one for each"),  # gateway/run_turn_progress.py
        "display.platforms.telegram.streaming": _("Whether an answer appears in Telegram while it is written; needs streaming.enabled on and display.show_reasoning off"),  # gateway/config.py: enabled_for; gateway/run_turn_runner.py
        "streaming.enabled": _("Whether answers in messengers appear while they are written; not while display.show_reasoning is on there"),  # gateway/config.py: globally_enabled; gateway/run_turn_runner.py
        "dashboard.show_token_analytics": _("Whether the web panel of Hermes shows its own estimate of tokens and cost; this page does not need it"),  # web/src/App.tsx
        # ── messengers
        "group_sessions_per_user": _("Whether everybody in a group has a chat of their own with the agent; threads and topics are shared all the same"),  # gateway/session.py: build_session_key
        "telegram.allowed_chats": _("The only groups in Telegram the agent answers in; empty means any group; private chats are not affected"),  # plugins/platforms/telegram/adapter.py
        "telegram.extra.rich_messages": _("Whether tables, task lists and formulas arrive in Telegram laid out as such; they are harder to copy then"),  # plugins/platforms/telegram/adapter.py: _needs_rich_rendering
        "telegram.channel_prompts": _("Extra instructions for single groups and topics in Telegram"),  # gateway/platforms/base.py: resolve_channel_prompt
        # ── plugins, updates, telemetry
        "plugins.auto_apply": _("Whether updates of plugins are installed by themselves; those that need your approval are not"),  # hermes_cli/plugins_cadence.py
        "plugins.auto_update_check_hours": _("How often Hermes looks for updates of plugins, in hours; without the check none are installed either"),  # hermes_cli/plugins_cadence.py
        "updates.pre_update_backup": _("What is saved before Hermes updates itself: quick the most important, full everything, off nothing"),  # hermes_cli/update_cmd_maint.py
        "telemetry.shared_metrics.enabled": _("Whether Hermes counts how it is used; the counts stay on the computer it runs on unless telemetry.shared_metrics.send is on"),  # hermes_cli/observability/relay_shared_metrics.py
        "telemetry.shared_metrics.send": _("Whether those counts are sent to Nous; only if telemetry.shared_metrics.enabled is on"),  # hermes_cli/observability/shared_metrics_send_config.py
    }
