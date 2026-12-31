"""A build by root of the pages of an agent that runs as another user: root keeps four small jobs and gives the rest away.

The agent writes into its home, and there it can put a link in the place of any file: root would read what the link leads to,
or write there. No check of ours is quicker than the agent, so the part that touches its home has no more rights than the
agent has. The process forks; the child becomes the user of the agent for good and makes the pages. Root, the parent,

- takes the lock and puts the finished pages into `paths.out_dir`, under names it knows itself;
- asks Anthropic for the bill, and hands over the answer, not the key;
- runs the command the owner named in `paths.hermes_cli`, for two questions only;
- reads its own crontab, and hands over the history of usage an earlier build by root has left.

The child is a fork that never becomes another program, so the kernel lets nobody of the same user look into it. The price: its
memory is a copy of that of root, with the key in it, and only a hole in Python itself would let a file of the agent get at it. What
the child says is not trusted: JSON of a known length, never pickle. The old way, by root alone (see whose.py), is left for a
dashboard the agent cannot read, and that is said before anything of the agent is looked at: nothing the agent does may lead there.
Stdlib only.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import shlex
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import traceback
from pathlib import Path

from . import render, whose
from .common import atomic_write
from .config import ADMIN_KEYS, START, Config, child_environment

ENGINE = Path(__file__).resolve().parent.parent
MOST_PAGE, MOST_HEAD, MOST_ASKED = 256 * 2**20, 2**20, 100
MOST_SECONDS = 900              # the agent can stop the child, or give it a file that never ends, and the next builds wait for the lock
# What the programs started with the rights of the agent get to see of the environment of root. No list of what looks like a
# secret: a password can stand in any variable.
PASSED = re.compile(r"PATH|LANG|LANGUAGE|LC_\w+|TZ|TERM|PYTHONIOENCODING|PYTHONUTF8|PYTHONDONTWRITEBYTECODE|HERMES_HOME|HERMES_DASHBOARD_\w+"
                    r"|CODEX_WEEKLY_INPUT_BUDGET|CODEX_SUB_USD_MO|MODEL_MAIN")
# Files an earlier build by root left in the cache, readable by root only, and what stands at the beginning of each. The agent
# can move another file of root there, so the name alone proves nothing.
LEFT = {"dashboard-usage.db": (b"SQLite format 3\0", b"kept_sessions"), "anthropic_cost.json": (b"{", b'"data_through"'),
        "provider-status.json": (b'{\n  "error": ', b'"asked_at"')}


class Refused(Exception):
    """The child asked for what it has no business to ask."""


class Impossible(Exception):
    """The pages cannot be made this way here; the text says why and what to do about it."""


class Closed(Exception):
    """The user of the agent has no right to what the build needs. The text is for the owner, and no traceback goes with it."""


class Line:
    """One end of the line between the two: a head in JSON, then as many bytes as it says."""

    def __init__(self, end: socket.socket):
        self.end, self.turn = end, threading.Lock()         # two questions to Hermes are asked at once

    def say(self, head: dict, body: bytes = b"") -> None:
        words = json.dumps({**head, "size": len(body)}).encode()
        self.end.sendall(struct.pack("!I", len(words)) + words)
        self.end.sendall(body)

    def _bytes(self, n: int) -> bytes:
        parts = []
        while n:
            got = self.end.recv(min(n, 2**20))
            if not got:
                raise EOFError
            parts.append(got)
            n -= len(got)
        return b"".join(parts)

    def hear(self) -> tuple[dict, bytes] | None:
        """None = the other end is gone."""
        try:
            length = struct.unpack("!I", self._bytes(4))[0]
        except EOFError:
            return None
        if length > MOST_HEAD:
            raise Refused("a head too long")
        head = json.loads(self._bytes(length))
        size = head.get("size") if isinstance(head, dict) else None
        if type(size) is not int or not 0 <= size <= MOST_PAGE:
            raise Refused("a size that is none")
        return head, self._bytes(size)

    def ask(self, head: dict) -> tuple[dict, bytes]:
        with self.turn:
            self.say(head)
            answer = self.hear()
        if answer is None:
            raise EOFError("root is gone")
        return answer


# ── root ──────────────────────────────────────────────────────────────

def build(cfg: Config, lang: str | None, out_dir: Path, agent: whose.Agent, make) -> list[Path]:
    """`make(cfg, lang, out_dir)` with the rights of the agent; the pages that were written. Raises Impossible before anything was made."""
    from .build import _BuildLock, _warn_if_open_to_all     # it needs this module
    from .provider_status import command
    out_dir = Path(os.path.abspath(out_dir))
    by_agent = whose.can_change(out_dir, agent)             # root does not write where the agent can turn the way
    cfg.expand_home()                                       # "~" in the settings is the home of root
    cfg.crontab = _own_crontab()
    cli = command(cfg)                                      # of another user's agent only one that user cannot change
    cfg.ask_root = bool(cli)
    names = {render.page_name(one, cfg, *kind) for one in cfg.languages for kind in ((), ("connectors",))}
    if by_agent:
        return _both(cfg, lang, out_dir, agent, make, cli, names, False)
    out_dir.mkdir(parents=True, exist_ok=True)
    if whose.can_change(out_dir, agent):                    # it was not there, and somebody was quicker
        raise SystemExit(f"[owner] {agent.name} can change {out_dir}, which was made just now; nothing is written there")
    with _BuildLock(out_dir) as lock:
        if not lock.held:
            return []
        written = _both(cfg, lang, out_dir, agent, make, cli, names, True)
        if cfg.get("views.memory_map", False):
            _warn_if_open_to_all(out_dir)
        return written


def _both(cfg: Config, lang, out_dir: Path, agent: whose.Agent, make, cli: str | None, names: set, by_root: bool) -> list[Path]:
    ours, theirs = socket.socketpair()
    sys.stdout.flush()
    sys.stderr.flush()
    pid = os.fork()
    if not pid:
        _child(cfg, lang, out_dir, agent, make, Line(theirs), by_root)        # does not come back
    theirs.close()
    written, late = None, threading.Timer(MOST_SECONDS, ours.shutdown, (socket.SHUT_RDWR,))
    late.daemon = True
    late.start()
    try:
        written = _serve(cfg, Line(ours), out_dir, cli, names, by_root, agent.uid)
    except (OSError, EOFError) as e:                        # it went away in the middle of a word
        print(f"[owner] {type(e).__name__}: {e}", file=sys.stderr)
    finally:
        late.cancel()
        late.join()
        ours.close()
        with contextlib.suppress(OSError):
            os.killpg(pid, 9)                               # with what it has started; it has said its last word, or never will
        os.kill(pid, 9)
        os.waitpid(pid, 0)
    if written is None:
        raise SystemExit(f"[owner] the build with the rights of {agent.name} has failed, see above, or took more than {MOST_SECONDS // 60} minutes; "
                         "no page was made by root instead")
    return written


def _serve(cfg: Config, line: Line, out_dir: Path, cli: str | None, names: set, by_root: bool, agent_uid: int) -> list[Path] | None:
    """Do for the child what only root can. Everything it says is checked. None = it ended without a last word."""
    from .provider_status import _ask, is_question
    first = line.hear()                     # said before it has seen anything of the agent; later no word leads to the old way
    if first is None:
        return None
    if first[0].get("what") == "impossible":
        raise Impossible(str(first[0].get("why"))[:500])
    if first[0].get("what") != "ready":
        raise Refused("it has not said that it can")
    written, asked = [], 0
    while True:
        said = line.hear()
        if said is None:
            return None
        head, body = said
        what = head.get("what")
        asked += 1
        if asked > MOST_ASKED:
            raise Refused("too many questions")
        if what == "page" and by_root and head.get("name") in names:
            target = out_dir / head["name"]
            atomic_write(target, body)
            written.append(target)
        elif what == "written" and not by_root and isinstance(head.get("names"), list):
            written = [out_dir / n for n in sorted(names) if n in head["names"]]
        elif what == "hermes" and cli and is_question(head.get("args")):
            code, out, err = _ask(cfg, cli, *head["args"])
            line.say({"code": code, "err": err}, out.encode("utf-8", "replace")[:MOST_PAGE])
        elif what == "bill":
            line.say({}, _bill(cfg))
        elif what == "left" and head.get("name") in LEFT:
            _hand_over(cfg, line, head["name"], agent_uid)
        elif what == "done":
            return written
        else:
            raise Refused(f"no such job: {str(what)[:40]!r}")


def _own_crontab() -> str:
    try:
        return subprocess.run(["crontab", "-l"], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _bill(cfg: Config) -> bytes:
    """The answer of Anthropic as the collector writes it, b"" = none. The collector works in an empty folder of root: the
    export and the last bill in the cache of the agent are the business of the child."""
    with tempfile.TemporaryDirectory(prefix="hermes-agent-dashboard-") as empty:
        env = child_environment(Path(empty), {"PYTHONPATH": str(ENGINE), "HERMES_DASHBOARD_CACHE_DIR": empty})
        env.pop("HERMES_DASHBOARD_ANTHROPIC_COST_CSV", None)
        env.pop("HERMES_DASHBOARD_COST_CSV", None)
        try:
            r = subprocess.run([sys.executable, "-c", START, "hermes_dashboard.collectors.anthropic_cost"], env=env, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, errors="replace", timeout=60)
            if r.returncode or r.stderr.strip():
                print(f"[collector] anthropic_cost: rc={r.returncode} {r.stderr.strip()[-300:]}", file=sys.stderr)
            return (Path(empty) / "anthropic_cost.json").read_bytes()
        except (OSError, subprocess.SubprocessError) as e:
            if not isinstance(e, FileNotFoundError):        # that one is only no answer, and the reason is in the log
                print(f"[collector] anthropic_cost: not run ({type(e).__name__})", file=sys.stderr)
            return b""


def _hand_over(cfg: Config, line: Line, name: str, agent_uid: int) -> None:
    """An open file instead of a name: what was looked at is what the child gets. The folder has to be the agent's: the way there
    may lead to the cache of an agent of root's own, where a file of the same name lies."""
    begins, holds = LEFT[name]
    folder = fd = -1
    try:
        folder = os.open(cfg.cache, os.O_RDONLY | os.O_DIRECTORY)
        if os.fstat(folder).st_uid == agent_uid:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        if fd >= 0 and whose.is_own_file(fd):
            head = os.pread(fd, 2**16, 0)
            if head.startswith(begins) and holds in head:
                line.say({"given": True})
                socket.send_fds(line.end, [b"."], [fd])
                return
    except OSError:
        pass
    finally:
        for one in (folder, fd):
            if one >= 0:
                os.close(one)
    line.say({"given": False})


# ── the agent ─────────────────────────────────────────────────────────

def become(agent: whose.Agent) -> None:
    """For good. Raises if anything of root is left: then nothing is built."""
    try:
        os.setsid()                 # no terminal of root to type into
    except PermissionError:         # a command typed in a shell leads a group and cannot leave: a child of it can, and this one waits for it
        sys.stdout.flush()
        sys.stderr.flush()
        if pid := os.fork():
            os._exit(1 if os.waitpid(pid, 0)[1] else 0)
        os.setsid()
    with open(os.devnull, "rb") as nothing:
        os.dup2(nothing.fileno(), 0)
    os.setgroups([])                # nor those this system knows for the user: one of a container may only share the number
    os.setgid(agent.gid)
    os.setuid(agent.uid)            # from root all three, with the saved one
    if {os.getuid(), os.geteuid()} != {agent.uid} or {os.getgid(), os.getegid()} != {agent.gid}:
        raise PermissionError("the rights of root were not given up")
    if sys.platform != "darwin" and os.getgroups() not in ([], [agent.gid]):        # there it names the groups of the user, whatever was set
        raise PermissionError("the groups of root were not given up")
    try:
        os.setuid(0)
    except PermissionError:
        pass
    else:
        raise PermissionError("root can be had back")
    try:                            # a file of the agent may be a link to it, and there stands all root has in its environment
        open("/proc/self/environ", "rb").close()
    except OSError:
        pass
    else:
        raise PermissionError("this system lets a user look into a process that was root's: set the sysctl fs.suid_dumpable to 0 or 2")
    os.umask(0o022)
    for name in list(os.environ):
        if not PASSED.fullmatch(name) or name in ADMIN_KEYS:
            del os.environ[name]
    os.environ["HOME"] = agent.home


def _child(cfg: Config, lang, out_dir: Path, agent: whose.Agent, make, line: Line, by_root: bool):
    code, end = 1, line.end.fileno()
    try:
        for fd in map(int, os.listdir("/dev/fd")):      # the lock among them: whoever holds it after us stops every build to come
            if fd > 2 and fd != end:
                with contextlib.suppress(OSError):      # the one of the list itself is closed already
                    os.close(fd)
        if any(os.environ.get(k) for k in ADMIN_KEYS):
            cfg.bill = lambda: line.ask({"what": "bill"})[1]
        become(agent)
        _possible()
        line.say({"what": "ready"})
        if closed := whose.out_of_reach(cfg.home):
            raise Closed(closed)
        if not by_root:
            _may_write(out_dir)
        if cfg.ask_root:
            cfg.ask_root = lambda *args: _asked(line.ask({"what": "hermes", "args": list(args)}))
        _take_over(cfg, line, agent)
        if by_root:
            cfg.publish = lambda target, page: line.say({"what": "page", "name": target.name}, page.encode("utf-8"))
        written = make(cfg, lang, out_dir)
        if not by_root:
            line.say({"what": "written", "names": [p.name for p in written]})
        sys.stdout.flush()
        sys.stderr.flush()
        line.say({"what": "done"})
        code = 0
    except Impossible as e:
        line.say({"what": "impossible", "why": str(e)})
        code = 0
    except Closed as e:
        print(f"[owner] {e}", file=sys.stderr)
    except BaseException:           # noqa: BLE001 — a copy of the parent must not go on as the parent
        traceback.print_exc()
    finally:
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        finally:
            os._exit(code)


def _asked(answer: tuple[dict, bytes]) -> tuple[int, str, str]:
    head, out = answer
    return head["code"], out.decode("utf-8", "replace"), head["err"]


def _possible() -> None:
    """Looks at the engine and at Python only, nothing the agent could have changed."""
    for path in (ENGINE / "hermes_dashboard" / "locales", ENGINE / "assets", Path(os.__file__).parent):
        if not os.access(path, os.R_OK | os.X_OK):
            raise Impossible(f"{path} cannot be read by that user; move it to a folder everybody can read and only root can write to, /opt for example")


def _may_write(out_dir: Path) -> None:
    """Root does not do it instead: the agent could take the right away from itself, or put a link to a folder of root there."""
    there = next(p for p in (out_dir, *out_dir.parents) if p.exists())
    if not os.access(there, os.W_OK | os.X_OK):
        raise Closed(f"paths.out_dir lies where that user can change it, but {there} is closed to him. Choose a folder outside, or, if {out_dir} "
                              f"is a folder and no link, give it to him: chown -R {os.getuid()}:{os.getgid()} {shlex.quote(str(out_dir))}")


def _take_over(cfg: Config, line: Line, agent: whose.Agent) -> None:
    """A file of root in the cache can be neither read nor written any more: a copy of our own takes its place."""
    cache = cfg.cache
    made = cache.is_dir()
    if not os.access(cache if made else cfg.home, os.W_OK | os.X_OK):
        what = f"chown -h {agent.uid}:{agent.gid}" if made else f"install -d -o {agent.uid} -g {agent.gid}"
        # a link in this place may be the agent's: root would give away what it leads to
        advice = "It is a link, look where it leads" if cache.is_symlink() else f"As root: {what} {shlex.quote(str(cache))}"
        print(f"[owner] {agent.name} cannot write into {cache if made else cfg.home}: nothing can be kept in {cache}. {advice}", file=sys.stderr)
        return
    for name in LEFT:
        path = cache / name
        if not os.path.lexists(path) or os.access(path, os.R_OK | os.W_OK) or not line.ask({"what": "left", "name": name})[0].get("given"):
            continue
        with os.fdopen(socket.recv_fds(line.end, 1, 1)[1][0], "rb") as old:
            atomic_write(path, old.read(), mode=0o600)
