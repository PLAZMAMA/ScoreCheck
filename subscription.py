"""OpenCode adapter. Only the OpenCode client manages the local SDK connection."""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from providers import ProviderError

HERE = Path(__file__).resolve().parent
ENV_KEYS = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_GENERATIVE_AI_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
)


def environment(all_providers=False):
    env = {k: v for k, v in os.environ.items() if all_providers or k not in ENV_KEYS}
    env["PATH"] = os.pathsep.join(
        [
            env.get("PATH", ""),
            str(Path.home() / ".local/bin"),
            str(Path.home() / ".opencode/bin"),
            "/opt/homebrew/bin",
            "/usr/local/bin",
        ]
    )
    return env


def command(name):
    path = shutil.which(name, path=environment()["PATH"])
    if not path:
        raise RuntimeError(f"Install {name} first. See README.md.")
    return path


def terminal(argv, all_providers=False):
    # Let the provider's own interactive client handle all callbacks and secrets.
    if sys.platform == "darwin":
        script = 'set loginCommand to system attribute "SCORECHECK_LOGIN"\ntell application "Terminal"\nactivate\ndo script loginCommand\nend tell'
        subprocess.run(
            ["osascript", "-e", script],
            check=True,
            env={
                **environment(all_providers),
                "SCORECHECK_LOGIN": "cd /private/tmp && " + shlex.join(argv),
            },
        )
    elif sys.platform == "win32":
        subprocess.Popen(
            argv,
            creationflags=subprocess.CREATE_NEW_CONSOLE,
            env=environment(all_providers),
        )
    else:
        subprocess.Popen(
            [command("x-terminal-emulator"), "-e", *argv],
            env=environment(all_providers),
        )


def claude_signed_in():
    info = subprocess.run(
        [command("claude"), "auth", "status", "--json"],
        capture_output=True,
        check=False,
        env=environment(),
        timeout=25,
    )
    try:
        data = json.loads(info.stdout)
    except ValueError:
        return False
    return (
        data.get("loggedIn") is True
        and data.get("authMethod") == "claude.ai"
        and data.get("apiProvider", "firstParty") == "firstParty"
    )


class Subscription:
    scope = "subscription"

    def __init__(self, provider, model=""):
        self.provider = provider
        self.model = model

    def call(self, action, **params):
        command("opencode")
        if not (HERE / "node_modules/@opencode/client/dist/promise/index.js").exists():
            raise RuntimeError(
                "OpenCode SDK missing. Run npm ci --ignore-scripts in the ScoreCheck folder."
            )
        if (
            self.scope == "subscription"
            and action != "login"
            and self.provider == "Anthropic"
            and not claude_signed_in()
        ):
            raise RuntimeError(
                "Use claude auth login to sign in with a Claude subscription, then connect Claude Agent."
            )
        with tempfile.TemporaryDirectory(prefix="scorecheck-") as tmp:
            p = subprocess.run(
                [command("node"), str(HERE / "opencode.mjs")],
                input=json.dumps(
                    dict(
                        scope=self.scope,
                        action=action,
                        provider=self.provider,
                        model=self.model,
                        **params,
                    )
                ),
                capture_output=True,
                check=False,
                encoding="utf8",
                cwd=tmp,
                env=environment(self.scope == "all"),
                timeout=3680 if action == "generate" else 65,
            )
        try:
            result = json.loads(p.stdout)
        except ValueError:
            raise RuntimeError(
                "OpenCode SDK did not start. Check Node.js 22+, OpenCode v2 and npm ci --ignore-scripts."
            ) from None
        if result.get("error"):
            raise ProviderError(result["error"], result.get("status"), result.get("retryAfter"))
        return result["result"]

    def login(self):
        info = self.call("login")
        if self.provider == "Anthropic" and not claude_signed_in():
            terminal([command("claude"), "auth", "login"])
            return "Complete Claude login in Terminal. Click Connect again to connect Claude Agent."
        if not all(re.fullmatch(r"[A-Za-z0-9_-]+", s) for s in info.values()):
            raise RuntimeError("Unexpected OpenCode integration identifier.")
        terminal(
            [
                command("opencode"),
                "auth",
                "login",
                info["id"],
                "--method",
                info["method"],
            ]
        )
        return (
            "Complete sign-in in Terminal or your browser, then click Refresh models."
        )

    def models(self):
        return self.call("models")

    # The model's Python runs only inside macOS's sandbox. Elsewhere it gets no tool.
    tools = sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").exists()

    def generate(self, prompt, files, work=None):
        params = {}
        if work:
            # Created before any model code runs. Helpers stay in the isolated work directory.
            for helper in ("scan_guide.py", "score_events.py"):
                shutil.copyfile(HERE / helper, work / helper)
            shutil.copytree(HERE / "schema", work / "schema")
            roots = {os.path.realpath(p) for p in (sys.prefix, sys.base_prefix)}
            brew = ("/opt/homebrew/Cellar", "/opt/homebrew/opt", "/opt/homebrew/lib")
            if any(r.startswith("/opt/homebrew/") for r in roots):
                roots.update(brew)  # a Homebrew Python loads libraries from these
            python = {"exe": sys.executable, "roots": sorted(roots)}
            params["tools"] = {"work": str(work.resolve()), "python": python}
        return self.call(
            "generate", prompt=prompt, files=[str(p.resolve()) for p in files], **params
        )


class OpenCodeProvider(Subscription):
    """All configured routes, including non-subscription and custom providers."""

    scope = "all"

    def catalog(self):
        return self.call("catalog")

    def login(self):
        info = self.call("login")
        if not info["interactive"] or not info["authID"]:
            if info["env"]:
                return (
                    "Set "
                    + ", ".join(info["env"])
                    + " in the OpenCode service environment, restart the service and refresh models."
                )
            return "This route has no interactive login. Configure it in OpenCode or refresh models if already available."
        target = info["authID"]
        if not re.fullmatch(r"[A-Za-z0-9_@][A-Za-z0-9_.@/-]*", target):
            raise RuntimeError(
                "Use /connect in OpenCode for this integration, then refresh models."
            )
        if target == "claude-agent" and not claude_signed_in():
            terminal([command("claude"), "auth", "login"])
            return "Finish Claude login, then click Connect again."
        terminal([command("opencode"), "auth", "login", target], all_providers=True)
        return "Choose the login method in Terminal. Finish connecting, then click Refresh models."
