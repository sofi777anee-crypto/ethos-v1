"""Interactive CLI, Cron runner, Telegram Gateway, and HTTP Web/API Server entrypoint."""

import argparse
import json
import os
from pathlib import Path
import sys

from agent import AgentConfig, GeneralAIAgent, ProfileManager, TelegramGateway, create_http_server
from agent.backends import create_execution_backend
from agent.tui import TerminalUI, run_doctor


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="General AI Agent CLI (Production)")
    parser.add_argument(
        "--provider",
        choices=["gemini", "openai", "ollama", "litellm", "mock"],
        default=None,
        help="LLM provider (default: AGENT_PROVIDER env or gemini)",
    )
    parser.add_argument("--model", default=None, help="Model name")
    parser.add_argument("--profile", default="default", help="Named profile for isolated workspace & memory")
    parser.add_argument(
        "--data-root",
        default="",
        help="Directory that stores profile data (defaults to the current working directory)",
    )
    parser.add_argument("--backend", choices=["auto", "local", "docker", "docker-sandbox", "ssh"], default="auto", help="Linux execution backend (default: auto Docker sandbox if available)")
    parser.add_argument("--no-docker", action="store_true", help="Disable automatic Docker sandbox and use local Linux backend")
    parser.add_argument("--cache", action="store_true", help="Enable SQLite LLM response cache to save API cost")
    parser.add_argument("--backend-target", default="", help="Container name (docker) or user@host (ssh)")
    parser.add_argument("--stream", action="store_true", help="Stream tokens live in CLI")
    parser.add_argument("--doctor", action="store_true", help="Run environment diagnostics and exit")
    parser.add_argument("--prompt", default=None, help="Run a single prompt and exit")
    parser.add_argument("--run-cron", action="store_true", help="Run due scheduled cron jobs and exit")
    parser.add_argument("--serve", action="store_true", help="Start HTTP Web UI and OpenAI-compatible API server")
    parser.add_argument("--telegram", action="store_true", help="Start Telegram Bot Gateway")
    parser.add_argument("--host", default="127.0.0.1", help="HTTP server host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="HTTP server port (default: 8080)")
    parser.add_argument("--verbose", action="store_true", help="Print tool calls and results")
    parser.add_argument("--reflect", action="store_true", help="Force enable automatic self-reflection critic loop")
    parser.add_argument("--no-reflect", action="store_true", help="Disable automatic self-reflection critic loop")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    data_root = Path(args.data_root).expanduser().resolve() if args.data_root else Path(".").resolve()
    data_root.mkdir(parents=True, exist_ok=True)
    pm = ProfileManager(data_root)
    p_paths = pm.get_profile_paths(args.profile)

    config = AgentConfig(
        workspace_dir=p_paths["workspace_dir"],
        data_dir=p_paths["data_dir"],
    )
    if args.provider:
        config.provider = args.provider
    if args.model:
        config.model = args.model
    if getattr(args, "cache", False):
        config.enable_cache = True
    if args.reflect:
        config.enable_reflection = True
    elif args.no_reflect:
        config.enable_reflection = False

    def on_tool_call(name: str, arguments: dict) -> None:
        if args.verbose:
            print("\n" + tui.tool_call(name, arguments), file=sys.stderr)

    def on_tool_result(name: str, result: str) -> None:
        if args.verbose:
            print(tui.tool_result(name, result), file=sys.stderr)

    if args.doctor:
        p_paths['workspace_dir'].mkdir(parents=True, exist_ok=True)
        p_paths['data_dir'].mkdir(parents=True, exist_ok=True)
        print(json.dumps(run_doctor(p_paths['workspace_dir'], p_paths['data_dir']), ensure_ascii=False, indent=2))
        return 0

    tui = TerminalUI()

    if args.telegram:
        token = os.getenv("TELEGRAM_BOT_TOKEN", "")
        raw_allowed = os.getenv("TELEGRAM_ALLOWED_USERS", "")
        allowed = {int(x.strip()) for x in raw_allowed.split(",") if x.strip().isdigit()}
        try:
            gw = TelegramGateway(bot_token=token, base_config=config, allowed_user_ids=allowed)
            print("بوابة تيليجرام تعمل الآن (Long Polling)...")
            gw.run_forever()
        except KeyboardInterrupt:
            print("\nتم إيقاف بوابة تيليجرام.")
        except ValueError as exc:
            print(f"خطأ في تيليجرام: {exc}", file=sys.stderr)
            return 1
        return 0

    try:
        backend_kind = args.backend or os.getenv('AGENT_BACKEND', 'local')
        backend_target = args.backend_target or os.getenv('AGENT_BACKEND_TARGET', '')
        exec_backend = create_execution_backend(backend_kind, config.workspace_dir, target=backend_target, require_sandbox=config.require_sandbox)
        agent = GeneralAIAgent(
            config=config,
            on_tool_call=on_tool_call,
            on_tool_result=on_tool_result,
            execution_backend=exec_backend,
        )
    except ValueError as exc:
        print(f"خطأ في الإعدادات: {exc}", file=sys.stderr)
        print("تلميح: يمكنك التجربة بدون مفتاح عبر: python3 main.py --provider mock", file=sys.stderr)
        return 1

    try:
        if args.serve:
            server = create_http_server(agent, host=args.host, port=args.port)
            print(f"الخادم يعمل على: http://{args.host}:{args.port} (البروفايل: {args.profile})")
            print("واجهة OpenAI المتوافقة: POST /v1/chat/completions")
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                print("\nتم إيقاف الخادم.")
            finally:
                server.shutdown()
                if hasattr(server, "tenant_manager"):
                    server.tenant_manager.shutdown_all()
            return 0

        if args.run_cron:
            results = agent.run_due_cron_jobs()
            print(f"تم تنفيذ {len(results)} مهمة مجدولة.")
            return 0

        if args.prompt:
            print(agent.run(args.prompt))
            return 0

        print(tui.banner(config.provider, config.model, args.profile, agent.session_id))
        print(
            "الأوامر: /tools | /skills | /plugins | /processes | /memory | /sessions <بحث> | /usage | /compress | /cron | /clear | /exit\n"
        )

        while True:
            try:
                user_input = input("أنت > ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nإلى اللقاء!")
                break

            if not user_input:
                continue
            if user_input in ("/exit", "/quit"):
                print("إلى اللقاء!")
                break
            if user_input == "/clear":
                agent.reset_conversation()
                print(f"تم بدء جلسة جديدة ({agent.session_id}) مع تحديث لقطة الذاكرة.\n")
                continue
            if user_input == "/tools":
                print("الأدوات المتاحة:", ", ".join(agent.list_tool_names()), "\n")
                continue
            if user_input == "/skills":
                for s in agent.skill_manager.list_skills():
                    print(f"- {s.name}: {s.description}")
                print()
                continue
            if user_input == "/plugins":
                print("الإضافات المحمّلة:", agent.plugin_loader.loaded_plugins or "لا توجد إضافات", "\n")
                continue
            if user_input == "/processes":
                procs = agent.process_manager.list_processes()
                print(json.dumps(procs, ensure_ascii=False, indent=2) if procs else "لا توجد عمليات خلفية.", "\n")
                continue
            if user_input == "/memory":
                block = agent.memory_store.format_for_prompt()
                print(block or "الذاكرة المزدوجة (MEMORY.md / USER.md) فارغة حالياً.", "\n")
                continue
            if user_input == "/usage":
                print(json.dumps(agent.telemetry.summary(), ensure_ascii=False, indent=2), "\n")
                continue
            if user_input.startswith("/sessions "):
                q = user_input[len("/sessions "):].strip()
                hits = agent.session_store.search_sessions(q)
                if not hits:
                    print("لا توجد نتائج مطابقة في الجلسات السابقة.\n")
                else:
                    for h in hits:
                        print(f"- [{h['session_id']}] ({h['role']}): {h['snippet']}")
                    print()
                continue
            if user_input == "/compress":
                print(agent.compress_context(), "\n")
                continue
            if user_input == "/cron":
                jobs = agent.cron_scheduler.list_jobs()
                if not jobs:
                    print("لا توجد مهام مجدولة.\n")
                else:
                    for j in jobs:
                        print(f"- {j['job_id']} | {j['name']} | كل {j['interval_minutes']}د | الحالة: {j['last_status']}")
                    print()
                continue

            if args.stream:
                print("\nالوكيل > ", end="", flush=True)
                streamed = {"count": 0}

                def _on_tok(tok: str) -> None:
                    streamed["count"] += 1
                    print(tok, end="", flush=True)

                reply = agent.run_stream(user_input, on_token=_on_tok)
                if streamed["count"] == 0 and reply:
                    print(reply, end="", flush=True)
                print("\n")
            else:
                reply = agent.run(user_input)
                print(f"\nالوكيل > {reply}\n")
    finally:
        agent.shutdown()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
