"""``python -m logatlas assistant-check`` - is the assistant ready on this machine?

Step by step, stopping at the first failure with what to do:

1. the Copilot SDK imports (version);
2. its native runtime is on disk (where, which version) - downloaded only with ``--download``;
3. the runtime starts over the chosen transport (stdio / in-process) and answers a ping;
4. authentication (GitHub sign-in or token, or the BYOK endpoint);
5. the models offered;
6. a one-line prompt is answered;
7. one tool call round trip through the LogAtlas assistant on a bundled sample;
8. one approval round trip (the check answers "deny", so nothing changes).

``--simulated-model`` points the runtime at the scripted stand-in for a language model
(``logatlas.assistant.simulated.server`` on 127.0.0.1, started and stopped by the check): steps
3 - 8 then exercise the real SDK and runtime without a Copilot licence. Exit code 0 / 1.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time


class Failed(Exception):
    def __init__(self, what: str, todo: str):
        super().__init__(what)
        self.todo = todo


def _out(ok: bool, step: str, detail: str) -> None:
    print(f"[{'ok' if ok else 'FAIL'}] {step}: {detail}", flush=True)


def _settings(args, server):
    from . import config as cfg

    s = cfg.load()
    if args.transport:
        s.transport = args.transport
    if server is not None:
        s.mode, s.provider, s.byok_type = "copilot", "byok", "openai"
        s.byok_base_url = server.base_url
        s.model = "scripted-stand-in"
        os.environ["LOGATLAS_CHECK_KEY"] = "not-a-secret"
        s.byok_key_env = "LOGATLAS_CHECK_KEY"
        s.sources["provider"] = "check"
    else:
        s.mode = "copilot"
    return s


async def _raw_steps(s, rt: str) -> None:
    """Steps 3 - 6 with the SDK directly."""
    from copilot import CopilotClient, RuntimeConnection

    home = s.home_dir() / "check"
    home.mkdir(parents=True, exist_ok=True)
    os.environ["COPILOT_SKIP_CLI_DOWNLOAD"] = "1"
    env = {**os.environ, "COPILOT_TELEMETRY_DISABLED": "true"}
    conn = (RuntimeConnection.for_inprocess(base_directory=str(home)) if s.transport == "inprocess" else
            RuntimeConnection.for_spawned_stdio(path=rt, env=env, working_directory=str(home), base_directory=str(home)))
    github = None
    if s.provider == "github":
        token, _ = s.github_token()
        github = {"token": token} if token else None
    else:
        github = {"use_logged_in_user": False}
    client = CopilotClient(mode="empty", runtime=conn, github=github)
    t0 = time.perf_counter()
    try:
        await client.start()
        pong = await client.ping("logatlas")
    except Exception as exc:  # noqa: BLE001
        raise Failed(f"the runtime did not start ({type(exc).__name__}: {exc})",
                     "check the runtime path and that it can run here (antivirus, execute permission); "
                     "try --transport stdio / inprocess") from exc
    _out(True, "3 runtime", f"started over {s.transport} in {time.perf_counter() - t0:.1f} s, ping: "
                            f"{getattr(pong, 'message', pong)}")
    try:
        if s.provider == "github":
            a = await client.get_auth_status()
            if not a.is_authenticated:
                raise Failed(f"not signed in ({a.status_message})",
                             "sign in to GitHub Copilot on this machine, or set a token in "
                             + "/".join(s.token_env_names()) + "; or use a company endpoint (BYOK)")
            _out(True, "4 authentication", f"{a.auth_type} as {a.login} on {a.host}")
        else:
            _out(True, "4 authentication", f"BYOK {s.byok_type} at {s.byok_base_url}, key "
                                           + ("from " + s.byok_key_env if s.byok_key() else "none"))
        try:
            if s.provider == "byok":
                raise LookupError("BYOK: the model is the configured one")
            models = await client.list_models()
            names = [getattr(m, "id", str(m)) for m in models]
            _out(True, "5 models", f"{len(names)}: {', '.join(names[:12])}" + (" ..." if len(names) > 12 else ""))
            from .backends.copilot_sdk import model_row

            # what choosing a model needs (docs/assistant.md, decision D5)
            print("     id | tool calls | context window | cost multiplier | organisation policy")
            for m in models:
                r = model_row(m)
                print(f"     {r['id']} | {r['toolCalls']} | {r['contextWindow']} | {r['multiplier']} | {r['policy']}")
        except Exception as exc:  # noqa: BLE001 - BYOK endpoints often have no listing
            if s.provider == "github":
                raise Failed(f"listing models failed ({exc})", "check the Copilot licence / network / proxy") from exc
            _out(True, "5 models", f"no listing from the endpoint ({type(exc).__name__}); configured model {s.model}")
        opts = {"system_message": {"mode": "replace", "content": "Answer in one short line."},
                "tools": {"available_tools": []}, "github": {"telemetry_enabled": False}, "working_directory": str(home)}
        if s.provider == "byok":
            prov = {"name": "byok", "type": "openai" if s.byok_type == "ollama" else s.byok_type, "base_url": s.byok_base_url}
            if s.byok_key():
                prov["api_key"] = s.byok_key()
            opts["github"]["capi"] = {"enabled": False}
            opts["inference"] = {"default_provider": "byok", "providers": [prov]}
        if s.model:
            opts["model"] = s.model
        session = await client.create_session(**opts)
        try:
            t0 = time.perf_counter()
            reply = await session.send_and_wait("Reply with the word OK.", timeout=120)
            text = getattr(getattr(reply, "data", None), "content", None)
            if not text:
                raise Failed("no answer to a one-line prompt", "see the runtime's errors above; check quotas / proxy")
            _out(True, "6 one-line prompt", f"{text.strip()[:80]!r} in {time.perf_counter() - t0:.1f} s")
        finally:
            await session.disconnect()
    finally:
        await client.stop()


def _service_steps(s) -> None:
    """Steps 7 - 8 through the LogAtlas assistant service on a bundled sample."""
    from ..api.core import Api
    from ..samples import list_samples
    from .service import AssistantService

    api = Api()
    sample = next((x for x in list_samples() if x["available"] and x["id"] == "drogon"), None) or \
        next((x for x in list_samples() if x["available"]), None)
    if sample is None:
        raise Failed("no bundled sample to test on", "run from the source folder (data/ holds the samples)")
    env = json.loads(api.call("open_sample", json.dumps({"id": sample["id"]})))
    if not env["ok"]:
        raise Failed(f"could not open the {sample['id']} sample: {env['error']['message']}", "see the message")
    svc = AssistantService(api, s)
    try:
        def turn(text, on_approval="deny"):
            seq = svc.log.seq
            svc.send(text, {"view": "statistics", "filter": {}})
            events, t0 = [], time.perf_counter()
            while time.perf_counter() - t0 < 300:
                r = svc.poll(seq, 500)
                for e in r["events"]:
                    seq = e["seq"]
                    events.append(e)
                    if e["type"] == "approval_request":
                        svc.respond(e["approvalId"], decision=on_approval)
                    if e["type"] == "question":
                        svc.respond(e["questionId"], answer=(e.get("choices") or ["yes"])[0])
                if any(e["type"] == "turn_end" for e in r["events"]):
                    return events, time.perf_counter() - t0
            raise Failed("no answer within 300 s", "check the model endpoint / quotas")

        events, dt = turn("What is the mean porosity per zone? Use the curve_statistics tool.")
        tools = [e for e in events if e["type"] == "tool_end"]
        msgs = [e for e in events if e["type"] == "message"]
        errs = [e for e in events if e["type"] == "error"]
        if errs:
            raise Failed(f"error: {errs[0]['message']}", "see the message")
        if not tools or not msgs:
            raise Failed(f"no tool call ({len(tools)}) or no answer ({len(msgs)})",
                         "the model did not use the tools: try another model (LOGATLAS_ASSISTANT_MODEL)")
        _out(True, "7 tool round trip", f"{sample['id']}: tools {[t['tool'] + ':' + t['status'] for t in tools]}, "
                                        f"answer {msgs[-1]['text'][:70]!r} in {dt:.1f} s")
        events, dt = turn("Load the 3D grid of the project (it is a change; I will decide).")
        asked = [e for e in events if e["type"] == "approval_request"]
        if not asked:
            raise Failed("the model did not ask to change anything", "try the prompt again or another model; "
                                                                      "changes must always raise an approval")
        denied = [e for e in events if e["type"] == "tool_end" and e["status"] == "denied"]
        if not denied or api.project.grid is not None:
            raise Failed("a denied change was not reported as denied, or the grid was loaded anyway",
                         "report this as a bug (logatlas/assistant/service.py authorize)")
        _out(True, "8 approval round trip", f"asked: {asked[0]['sentence']!r}; answered deny -> denied, "
                                            f"nothing changed, in {dt:.1f} s")
    finally:
        svc.shutdown()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="logatlas assistant-check", description=__doc__.split("\n\n")[0])
    ap.add_argument("--simulated-model", action="store_true",
                    help="use the scripted stand-in for a language model (no Copilot licence needed)")
    ap.add_argument("--download", action="store_true", help="download the runtime if it is missing (about 250 MB)")
    ap.add_argument("--transport", choices=("stdio", "inprocess"), help="override the transport setting")
    args = ap.parse_args(argv)
    print("LogAtlas assistant check" + (" (scripted stand-in for the model: NOT a language model)"
                                        if args.simulated_model else ""), flush=True)
    server = None
    try:
        from . import sdkprobe

        try:
            import copilot  # noqa: F401
        except ImportError as exc:
            raise Failed(f"the Copilot SDK does not import ({exc})", 'pip install "logatlas[assistant]"') from exc
        _out(True, "1 SDK", f"microsoft-copilot-sdk {sdkprobe.sdk_version()} (pins runtime {sdkprobe.runtime_version()})")
        from . import config as cfg

        rt, where = sdkprobe.runtime_path(cfg.load().runtime_path)
        if rt is None and args.download:
            from copilot._cli_download import get_or_download_cli

            os.environ.pop("COPILOT_SKIP_CLI_DOWNLOAD", None)
            print("downloading the runtime ...", flush=True)
            get_or_download_cli()
            rt, where = sdkprobe.runtime_path(cfg.load().runtime_path)
        if rt is None:
            raise Failed(f"the runtime is not at {where}",
                         "run with --download; behind a firewall set COPILOT_CLI_DOWNLOAD_BASE_URL to a mirror, or "
                         "copy the bundle there, or set COPILOT_CLI_PATH / LOGATLAS_ASSISTANT_RUNTIME")
        _out(True, "2 runtime", rt)
        if args.simulated_model:
            from .simulated import server as srv

            server = srv.start()
            os.environ.setdefault("NO_PROXY", "127.0.0.1,localhost")
            os.environ.setdefault("no_proxy", "127.0.0.1,localhost")
            print(f"     scripted model endpoint at {server.base_url} (this check only)", flush=True)
        s = _settings(args, server)
        asyncio.run(_raw_steps(s, rt))
        _service_steps(s)
    except Failed as exc:
        _out(False, "check", str(exc))
        print(f"       what to do: {exc.todo}", flush=True)
        return 1
    finally:
        if server is not None:
            server.shutdown()
    print("all steps passed", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
