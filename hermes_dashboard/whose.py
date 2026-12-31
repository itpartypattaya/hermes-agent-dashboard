"""Whose agent is it? A build by another user than the one Hermes runs as starts nothing that user can change.

The agent writes into its home: its code, its plugins, config.yaml, the settings of git. Whoever starts something from there
lends the agent his own rights, and a build by root lends it the machine. Hermes itself is no exception, wherever it is
installed: it loads the plugins of the home it is given.

Only starting is prevented here. Such a build still reads and writes in a folder of somebody else, so the advice stays:
build the pages as the user of Hermes. Stdlib only.
"""
from __future__ import annotations

import os
import shlex
import stat
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

from .config import Config
from .i18n import _

# What Hermes writes or runs. In Docker the home itself may belong to root and only these to the agent.
OF_THE_AGENT = ("state.db", "gateway_state.json", "config.yaml", "cron", "sessions", "memories", "skills", "plugins", "hermes-agent", ".git")
# What a build starts or loads out of it, looked at together with the folders on the way there.
STARTED = ("hermes-agent/venv/bin/python", "hermes-agent/venv/bin/hermes", "hermes-agent/venv/pyvenv.cfg", "hermes-agent/venv/lib",
           "hermes-agent/hermes_cli/__init__.py", "hermes-agent/hermes_cli/config.py", ".git/config")
# What most of the numbers come from, for unreadable().
READ = ("state.db", "config.yaml", "gateway_state.json", "memory_store.db", "logs", "logs/agent.log", "logs/agent.log.1", "logs/errors.log", "logs/errors.log.1",
        "logs/gateway.log", "cron", "cron/jobs.json", "cron/executions.db", "memories", "skills", "plugins", "dashboard")


def _me() -> int | None:
    """None = a system without such owners (Windows)."""
    return os.geteuid() if hasattr(os, "geteuid") else None


@lru_cache(maxsize=None)
def _has_members(gid: int) -> bool:
    """Debian gives /usr/local to a group nobody is in: that is no one who could write there. A group this system does not
    know may be one of a container."""
    import grp
    import pwd
    try:
        named = grp.getgrgid(gid).gr_mem
    except KeyError:
        return True
    return bool(named) or any(user.pw_gid == gid and user.pw_uid != 0 for user in pwd.getpwall())


def _anothers(path, me: int, on_the_way: bool = False) -> bool:
    """Can a user who is neither the one who builds nor root change what is at this very path? A folder `on_the_way` to
    a file may be open to all if it is sticky, like /tmp: nobody can swap there what is not his own."""
    for look in (os.lstat, os.stat):        # a link and what it leads to
        try:
            st = look(path)
        except (FileNotFoundError, NotADirectoryError):
            return False
        except OSError:
            return True
        if st.st_uid not in (0, me):
            return True
        # Root has the most to lose and looks at the rights as well. For others a group is as a rule their own.
        sticky = on_the_way and stat.S_ISDIR(st.st_mode) and st.st_mode & stat.S_ISVTX
        if me == 0 and not stat.S_ISLNK(st.st_mode) and not sticky and (
                st.st_mode & stat.S_IWOTH or st.st_mode & stat.S_IWGRP and st.st_gid != 0 and _has_members(st.st_gid)):
            return True
    return False


def _way(path):
    """(what the system passes on the way to this file, is it above it), from the top: folders, links, and where those lead."""
    at, rest, links = Path("/"), list(Path(os.getcwd(), path).parts[1:]), 0
    yield at, bool(rest)
    while rest:
        name = rest.pop(0)
        if name == "..":            # of the folder a link has led to, not of the one the link lies in
            at = at.parent
            continue
        part = at / name
        yield part, bool(rest)
        try:
            leads_to = Path(os.readlink(part))
        except OSError:             # no link
            at = part
            continue
        links += 1
        if links > 40:              # nor does the system go on
            return
        rest[:0] = leads_to.parts[1:] if leads_to.is_absolute() else leads_to.parts
        if leads_to.is_absolute():
            at = Path("/")


def changeable(path) -> Path | None:
    """The first thing on the way to this file that another user can change: the file, a folder above it, a link."""
    me = _me()
    return None if me is None else next((part for part, above in _way(path) if _anothers(part, me, on_the_way=above)), None)


def other_agent(cfg: Config) -> Path | None:
    """What another user can change of the agent, None = it is the agent of the one who builds. An agent that runs as root
    itself, also in a container, cannot be told from the root who builds."""
    me = _me()
    if me is None or cfg.data:              # inside Hermes the build is started by Hermes
        return None
    for path in (cfg.home, *(cfg.home / name for name in OF_THE_AGENT)):
        if _anothers(path, me):
            return path
    named = [os.path.expanduser(str(cfg.get(key))) for key in ("paths.venv_python", "paths.node") if cfg.get(key)]
    if cfg.get("memory_map.python"):
        named.append(cfg.path_in_home(cfg.get("memory_map.python")))
    if cfg.get("memory_map.plugin_dir"):
        named.append(cfg.path_in_home(cfg.get("memory_map.plugin_dir")) / "memory_map.py")
    home = Path(os.path.abspath(cfg.home))
    for path in (*(cfg.home / name for name in STARTED), *named):
        if not os.path.lexists(path):
            continue
        if me == 0:
            found = changeable(path)        # programs named in the settings may be anywhere
        else:                               # the Python of a venv is often a link to one somebody else installed: that is no agent
            path = Path(os.path.abspath(path))
            found = next((part for part in (path, *path.parents) if home in part.parents and os.lstat(part).st_uid not in (0, me)), None)
        if found:
            return found
    return None


class Agent(NamedTuple):
    uid: int
    gid: int
    home: str           # of the user, not of Hermes
    name: str
    groups: frozenset       # what it may change through them; the build gets none, see unroot.become()


def agent_of(cfg: Config) -> Agent | None:
    """Whose rights a build by root has to take, see unroot.py. None = nobody builds as root, the agent is root's own, or
    the files do not tell whose it is: a folder of root that a group may write into."""
    if _me() != 0 or not other_agent(cfg):
        return None
    for path in (cfg.home, *(cfg.home / name for name in OF_THE_AGENT)):
        try:
            st = os.lstat(path)         # who put a link there, not whose file it leads to
        except OSError:
            continue
        if st.st_uid:
            break
    else:
        return None
    import pwd
    try:
        user = pwd.getpwuid(st.st_uid)
        gid, home, name = user.pw_gid, user.pw_dir, user.pw_name
        groups = {gid, *os.getgrouplist(name, gid)}
    except KeyError:                    # a user of a container
        gid, home, name = st.st_gid, str(cfg.home), f"uid {st.st_uid}"
        groups = {gid}
    return Agent(st.st_uid, gid or 65534, home, name, frozenset(groups))       # never the group of root


def out_of_reach(home: Path) -> str:
    """Why whoever builds does not get to the folder of the agent, "" = he does. In Docker the container brings the agent there, on the
    host the folder may lie in /root; and cron of root without HERMES_HOME looks into /root/.hermes. The pages would come out empty and take
    the place of the last good ones."""
    if _me() is not None:
        for part, _above in _way(home):
            if os.path.lexists(part) and not os.path.islink(part) and not os.access(part, os.X_OK):       # what a link leads to comes next
                # no command: the agent may have chosen where the way goes, and whoever reads this is root
                return (f"{shlex.quote(str(part))} is closed to uid {_me()}, so nothing can be read in {shlex.quote(str(home))}. Move or bind-mount the folder of the agent to "
                        "where that user gets, and name that place in HERMES_HOME or paths.hermes_home")
    return "" if os.path.isdir(home) else f"there is no folder {shlex.quote(str(home))}. Name the one of Hermes in HERMES_HOME or paths.hermes_home"


def left_by_us(home: Path) -> str:
    """Earlier versions made a folder where HERMES_HOME led by a slip, with nothing but their cache in it. A new Hermes has an empty one, and gets its pages."""
    if not os.path.lexists(home / "cache") or any(os.path.lexists(home / name) for name in (*OF_THE_AGENT, *READ)):
        return ""
    return f"nothing of Hermes is in {shlex.quote(str(home))}, only the cache of the dashboard. Name the right folder in HERMES_HOME or paths.hermes_home"


def unreadable(cfg: Config) -> list[str]:
    """What is there and closed to whoever builds: on the page it looks as if there were none. What lies in a closed folder is not seen, the folder is named."""
    budgets = [] if cfg.data else [cfg.path_in_home(cfg.get("paths.budgets_env", "dashboard/budgets.env"))]
    return [f"{path} cannot be read by uid {_me()}: the pages are made without it, and what comes from it is missing there or is the default"
            for path in (*(cfg.home / name for name in READ), *budgets)
            if os.path.lexists(path) and not _broken(path) and not os.access(path, os.R_OK | (os.X_OK if os.path.isdir(path) else 0))]


def _broken(link) -> bool:
    try:
        os.stat(link)
    except FileNotFoundError:
        return True
    except OSError:             # it leads to where this user does not get
        pass
    return False


def can_change(path, agent: Agent) -> bool:
    """Can the agent change this path or anything on the way to it?"""
    for part, above in _way(path):
        try:
            st = os.lstat(part)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:             # a file system that keeps root out
            return True
        may_write = st.st_mode & stat.S_IWOTH or st.st_mode & stat.S_IWGRP and st.st_gid in agent.groups
        if st.st_uid == agent.uid or may_write and not stat.S_ISLNK(st.st_mode) and not (above and st.st_mode & stat.S_ISVTX):
            return True
    return False


def is_own_file(fd: int) -> bool:
    """An open file that is the builder's alone: no link to it under another name."""
    st = os.fstat(fd)
    return stat.S_ISREG(st.st_mode) and st.st_uid == _me() and st.st_nlink == 1


def refused(cfg: Config, program) -> bool:
    """A program from anywhere else: root, and whoever builds the pages of another user's agent, starts none another user can change."""
    return bool((_me() == 0 or other_agent(cfg)) and not cfg.data and changeable(program))


def why_not() -> str:
    """For the page, in the place of what was not made."""
    return _("Another user than the one who builds these pages can change the folder or the programs of the agent, so the build starts nothing from there. "
             "Build the pages as the user of Hermes.")


def warnings(cfg: Config) -> list[str]:
    """What the log has to say about it, before anything else is done."""
    found = other_agent(cfg)
    if not found:
        return []
    said = [f"{found} can be changed by another user than the one who builds (uid {_me()}). Nothing of the agent is started: "
            "no config map, no memory map, no git, and `hermes` only if paths.hermes_cli or HERMES_DASHBOARD_HERMES_CLI names one. Build the pages as the user of Hermes, see \"Which user builds the pages\" in the README"]
    return said + exposed(cfg)


def exposed(cfg: Config) -> list[str]:
    """What no care of the build can make good: another user can change the build itself."""
    said = []
    for what, path in (("the dashboard itself", Path(__file__)), ("its settings file", cfg.path)):
        if path and (at := changeable(path)):
            said.append(f"{what} can be changed by that user too ({at}): this build cannot be made safe from the inside")
    return said
