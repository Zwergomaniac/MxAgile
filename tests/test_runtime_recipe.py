"""Behavioral C1 fixtures for the opt-in mxcli runtime recipe composer."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from mxcli_runtime_recipe import resolve_runtime_recipe


def request(help_text: str, **updates):
    value = {
        "project_root": str(ROOT),
        "project_mpr": str(ROOT / "Project.mpr"),
        "binary": {"path": str(ROOT / "mxcli.exe"), "source": "PROJECT_LOCAL"},
        "version_output": "mxcli 10.24.0",
        "help_command": ["help", "run"],
        "help_output": help_text,
        "detach": True,
        "purpose": "verification",
        "operating_mode_resolution": {
            "operating_mode": {
                "mode": "CLOSED-AUTONOM",
                "detection": {"source": "fixture"},
                "tool_authority": {"status": "AUTONOMOUS_ROUTE_ELIGIBLE", "mxcli_permitted": True},
            }
        },
        "required_checks": {"readiness": ["APPLICATION_REACHABLE"], "fixture": ["seed-data-ready"], "identity": ["requested-role"], "authentication": ["demo-user-switch"]},
    }
    value.update(updates)
    return value


def project_config(**local_runtime):
    return {"runtime": {"verification": "local_first"}, "local_runtime": local_runtime}


BASE_HELP = """Usage: mxcli run --local --detach --db-type <backend> -p <project.mpr> --dbname <name>
Options:
  --local
  --detach
    --db-type <backend> Select the database backend
    hsqldb Local embedded database backend
    postgresql External database server
  -p <project.mpr>
  --dbname <name>
  --constant <name=value>
"""


# Unchanged recorded mxcli 0.35 run help; C2 and paths below remain fixtures.
RECORDED_RUN_HELP = (
    'Run a Mendix app with a warm, Docker-free dev loop (--local).\n'
    '\n'
    "'mxcli run --local' keeps a mxbuild --serve process and a standalone Mendix\n"
    'runtime hot. The first build is cold (~10-15s); after that a model change\n'
    'rebuilds incrementally (~1s) and is applied without a full restart:\n'
    '\n'
    '  - page / microflow / text change  -> hot reload_model (no restart)\n'
    '  - entity / view / association      -> runtime restart (metamodel is\n'
    '                                        reconciled only at startup)\n'
    '\n'
    'The serve build reports which is needed, so the right action is chosen\n'
    'automatically. With --watch, mxcli rebuilds and hot-applies on every change.\n'
    '\n'
    'As a background service (what an agent should use \u2014 a tool call must return):\n'
    '\n'
    '  mxcli run --local --watch --detach -p app.mpr   # returns once the app serves\n'
    '  mxcli exec x.mdl -p app.mpr && mxcli run wait -p app.mpr   # applied / failed\n'
    '  mxcli run status -p app.mpr                     # one line\n'
    '  mxcli run stop -p app.mpr                       # nothing left behind\n'
    '  mxcli run restart -p app.mpr                    # same arguments, detached\n'
    '\n'
    "--detach writes <projectDir>/.mxcli/run-state.json and sends the loop's output to\n"
    '<projectDir>/.mxcli/run.log. Never manage the app with nohup, sleep/grep/curl\n'
    'polling loops or pkill: each of those questions has a command above.\n'
    '\n'
    'Requirements:\n'
    "  - A JDK matching the project's Settings > Model > JavaVersion (21 up to Mendix\n"
    '    11.13, 25 from 11.14)\n'
    '  - A reachable PostgreSQL (the devcontainer provides one); the database must\n'
    "    already exist. Defaults: 127.0.0.1:5432, user 'mendix', db from the project\n"
    '    name. Override with --db-host/--db-name/--db-user/--db-password.\n'
    '  - --db-type hsqldb runs against the built-in file database instead of\n'
    '    PostgreSQL, so no database server is needed. Its data lives under the\n'
    "    project's deployment directory and is meant for local development only.\n"
    '\n'
    'With --hub, the running app is exposed in a browser at a public URL through an\n'
    'mxcli tunnel-hub, without leaving this machine: a tunnel client reverse-tunnels\n'
    'the local app out over 443, and the runtime boots with ApplicationRootUrl set to\n'
    'the hub URL so the app works under that origin. --hub implies --local.\n'
    '\n'
    '--hub is available in the Linux build only. The tunnel exists to get a preview\n'
    'out of a Linux container, so shipping it in the Windows and macOS binaries would\n'
    'only get them flagged by endpoint security for a capability they never use. On\n'
    'those platforms --hub fails with an explanatory message; run mxcli inside the\n'
    "project's devcontainer to use it.\n"
    '\n'
    'The Mendix runtime log \u2014 server-side stack traces and your microflow LOG\n'
    'output \u2014 is written to <projectDir>/.mxcli/runtime.log so a server-side error\n'
    'is debuggable (the browser only shows a generic dialog). mxcli both tees the\n'
    "runtime JVM's stdout/stderr to the file and attaches a Mendix file log\n"
    'subscriber after start, so the application log lands there too (a standalone\n'
    'runtime attaches no subscriber by default). The path is printed at boot;\n'
    'override with --runtime-log <path>, or "-" to disable.\n'
    '\n'
    "With --test-endpoint, the app hosts mxcli's token-guarded test endpoint, so\n"
    "'mxcli test <files> -p <app.mpr> --attach' runs a suite against this already-warm\n"
    'app instead of booting a runtime of its own \u2014 a couple of seconds instead of ~30.\n'
    'The endpoint has to be installed before the boot (its handler is registered by\n'
    'the after-startup microflow, which only runs at startup), so it cannot be added\n'
    "to an app that is already up. Your project's own after-startup microflow is\n"
    'chained, not displaced, so the app still boots the way you expect. The endpoint\n'
    'is removed and the project restored when the app stops.\n'
    '\n'
    "Two things to know: tests then run against THIS app's database, not a scratch\n"
    'one, and while the app is up its model carries a microflow-executing endpoint \u2014\n'
    'guarded by a per-run token, loopback-only, and limited to the generated\n'
    'MxTest.Test_* microflows, but present. Leave the flag off for a normal dev loop.\n'
    '\n'
    'With --debug, the microflow debugger is enabled at boot and a session is started,\n'
    "so 'mxcli debug break/paused/step/continue' works from another terminal (use the\n"
    'same -p). No breakpoints exist until you set one, so --debug alone does not change\n'
    'runtime behaviour; it is turned back off on shutdown.\n'
    '\n'
    'With --metrics, a Prometheus meter registry is registered at boot and the runtime\n'
    'serves metrics at http://127.0.0.1:<admin-port>/prometheus. With --trace, the\n'
    'bundled OpenTelemetry agent is attached (spans -> the runtime log via the console\n'
    'exporter) with default span filters (unfiltered tracing is ~10x slower). The\n'
    'console exporter omits timestamps and parent span IDs, so for flame charts pass\n'
    '--trace-otlp <endpoint> to export to an OTLP collector (e.g. http://127.0.0.1:4318)\n'
    'instead. Use --runtime-setting Key=Value (repeatable) to merge any other runtime setting into\n'
    'the boot config (the admin config action replaces rather than merges, so mxcli\n'
    'folds these into its single boot call), e.g. a different Metrics.Registries type or\n'
    'custom OpenTelemetry span filters. Scheduled events run (ScheduledEventExecution=ALL,\n'
    "where the runtime's own default is NONE); --runtime-setting ScheduledEventExecution=NONE\n"
    'turns them off.\n'
    '\n'
    'Examples:\n'
    '  mxcli run --local -p app.mpr\n'
    '  mxcli run --local -p app.mpr --watch\n'
    '  mxcli run --local -p app.mpr --test-endpoint   # then: mxcli test tests/ -p app.mpr --attach\n'
    '  mxcli run --local -p app.mpr --debug          # then: mxcli debug break \u2026 -p app.mpr\n'
    '  mxcli run --local -p app.mpr --app-port 8081 --db-name myapp\n'
    '  mxcli run --hub https://hub.example.com -p app.mpr            # browser preview\n'
    '  mxcli run --hub https://hub.example.com --hub-secret u:pass -p app.mpr --watch\n'
    '  mxcli auth hub login && mxcli run --hub https://hub.mxcli.org -p app.mpr  # authed hub\n'
    '\n'
    'Usage:\n'
    '  mxcli run [flags]\n'
    '  mxcli run [command]\n'
    '\n'
    'Available Commands:\n'
    "  clear-sessions Sign every user out of the local app, freeing the unlicensed runtime's 6 session slots\n"
    '  restart        Stop the local app and start it again, detached, with the same arguments\n'
    '  status         One line: is the local app running, where, and how did the last change go\n'
    '  stop           Stop the local app and every process it started, then return\n'
    '  wait           Block until the last model change is applied (or failed); --ready waits for boot\n'
    '\n'
    'Flags:\n'
    "      --admin-port int                M2EE admin API port (default: the configuration's, else 8090)\n"
    "      --allow-call                    With --test-endpoint: let 'mxcli test --attach' run a test straight against this app, without injecting or building it, when every statement of the test is one the endpoint can execute. The endpoint then calls the microflows a test names and reads and writes data in a system context, so it is off unless asked for\n"
    "      --app-port int                  HTTP port for the app (default: the configuration's, else 8080)\n"
    '      --build-timeout duration        Limit for one mxbuild --serve build, e.g. 45m (default $MXCLI_BUILD_TIMEOUT, else 30m). The cold first build of a large app can take many minutes\n'
    '      --configuration string          Which project configuration\'s constant values to run with (default: the only one, or "Default")\n'
    '      --constant stringArray          Set a constant for THIS RUN only: Module.Name=value (repeatable). Wins over the configuration and is never written to the project. A literal value is visible in shell history and in ps; Module.Name=@env:VAR reads an environment variable and Module.Name=@file:path reads a file (owner-only permissions, checked on Unix and not on Windows) instead, and @@ starts a literal value with @ \u2014 see docs/11-proposals/PROPOSAL_constant_values.md\n'
    "      --db-admin-password string      Password for --db-admin-user, used only by --ensure-db and never passed to the runtime. PGPASSWORD or a .pgpass file for postgres works too; @env:VAR or @file:path reads it from an environment variable or an owner-only file instead, keeping it off the command line and letting 'run restart' work (@@ for a literal leading @)\n"
    '      --db-admin-user string          PostgreSQL superuser --ensure-db creates the role and database with, when it has a password (e.g. every Windows install). Default postgres when --db-admin-password is given\n'
    '      --db-host string                Database host:port (IPv6: [::1]:5432; default 127.0.0.1:5432)\n'
    '      --db-name string                Database name (default derived from the project name)\n'
    "      --db-password string            Database password (default mendix); @env:VAR or @file:path reads it from an environment variable or an owner-only file instead, keeping it off the command line and letting 'run restart' work (@@ for a literal leading @)\n"
    "      --db-type string                Database type for a local run: postgresql (default) or hsqldb (the runtime's built-in file database \u2014 no server, no --db-host/--db-user/--db-password, data under <project>/deployment/data/database/hsqldb/)\n"
    '      --db-user string                Database user (default mendix)\n'
    "      --debug                         Enable the microflow debugger at boot and start a session, so 'mxcli debug break/paused/\u2026' works from another terminal (no breakpoints = no behaviour change)\n"
    '      --debug-pass string             Debugger password when --debug is set (default "mxdebug"); @env:VAR or @file:path reads it from an environment variable or an owner-only file instead, keeping it off the command line and letting \'run restart\' work (@@ for a literal leading @)\n'
    "      --detach                        Run in the background and return once the app is serving (or failed to boot); manage it with 'mxcli run status|wait|stop|restart'. Output goes to <projectDir>/.mxcli/run.log\n"
    '      --ensure-db                     Provision the local Postgres + app database if missing (fresh-session bootstrap)\n'
    '  -h, --help                          help for run\n'
    '      --hub string                    Expose the running app in a browser via your own mxcli tunnel-hub URL (e.g. https://hub.example.com). Implies --local; the app stays local and is reverse-tunnelled out\n'
    '      --hub-branch string             Branch for the hub subdomain + overview (default: the git branch)\n'
    '      --hub-prefix string             Optional subdomain prefix on the hub (org/solution/team/env): <prefix>-<project>-<branch>\n'
    '      --hub-project string            Project name for the hub subdomain + overview (default: the .mpr name)\n'
    '      --hub-secret string             Shared auth secret for --hub ("user:pass"), matching the hub\'s --secret; @env:VAR or @file:path reads it from an environment variable or an owner-only file instead, keeping it off the command line and letting \'run restart\' work (@@ for a literal leading @)\n'
    '      --hub-session string            Session id to group this preview under the hub overview (default: CLAUDE_CODE_REMOTE_SESSION_ID / MXCLI_HUB_SESSION)\n'
    '      --hub-solution string           Solution name to group this app under the hub overview (multi-app solutions)\n'
    '      --hub-worktree string           Worktree label to distinguish multiple worktrees of one branch\n'
    '      --listen-addr string            Address the app binds to (default 127.0.0.1, loopback only). Must be an IP address. Set 0.0.0.0 (or :: for IPv6 too) to reach the app from other machines on the network; the URLs it is reachable at are printed once it runs. If the app builds absolute URLs (SSO redirects, links in emails), pair it with a reachable root URL \u2014 an ApplicationRootUrl naming a real host in the model, or --runtime-setting ApplicationRootUrl=http://<host>:<port>/ \u2014 because the runtime does not derive one from this address (a warning says so). The M2EE admin API is unaffected and always stays on 127.0.0.1.\n'
    '      --local                         Run locally without Docker (warm serve + standalone runtime)\n'
    '      --metrics                       Register a Prometheus meter registry at boot; the runtime serves metrics at http://127.0.0.1:<admin-port>/prometheus\n'
    "      --mxbuild-path string           Path to the mxbuild to build with, overriding resolution (Studio Pro's bundled mxbuild on macOS/Windows, the cached CDN download on Linux)\n"
    '      --page-check                    Print a text verdict for each page (title, headings, error banners, row count, console errors) instead of reading a screenshot \u2014 far cheaper, and it reports console errors a PNG cannot show\n'
    '      --runtime-log string            Write the Mendix runtime log (server stack traces + microflow LOG output) to this file for debugging (default <projectDir>/.mxcli/runtime.log; "-" to disable)\n'
    '      --runtime-setting stringArray   Extra runtime setting Key=Value merged into the boot configuration (Value parsed as JSON when possible), e.g. --runtime-setting \'OpenTelemetry._RuntimeSpanFilters=["Loop","Gateway"]\'. Repeatable.\n'
    '      --screenshot                    Capture a Playwright screenshot after boot and each applied change\n'
    "      --screenshot-password string    Password for --screenshot-user; @env:VAR or @file:path reads it from an environment variable or an owner-only file instead, keeping it off the command line and letting 'run restart' work (@@ for a literal leading @)\n"
    '      --screenshot-path string        Screenshot output PNG (default <projectDir>/.mxcli/run-local.png)\n'
    '      --screenshot-url stringArray    Page to screenshot: a full URL or a path relative to the app root, e.g. /p/customers (default the app root). Repeat for a multi-page set.\n'
    '      --screenshot-user string        Log in with this user before screenshotting (for pages behind login)\n'
    '      --serve-port int                mxbuild --serve port (default 6543)\n'
    '      --setup                         Prepare prerequisites (cache MxBuild+runtime, ensure DB) and exit without booting \u2014 for a SessionStart hook\n'
    '      --start-timeout duration        Limit for the runtime start, after-startup microflow and schema update included, e.g. 30m (default $MXCLI_START_TIMEOUT, else 15m)\n'
    "      --test-endpoint                 Host mxcli's token-guarded test endpoint so 'mxcli test --attach' can run tests against this app without booting its own runtime (removed on exit)\n"
    '      --trace                         Enable OpenTelemetry tracing: attach the bundled agent (console exporter \u2192 the runtime log) and apply default span filters (unfiltered tracing is ~10x slower)\n'
    '      --trace-otlp string             Export traces to this OTLP collector endpoint (e.g. http://127.0.0.1:4318) instead of the console \u2014 needed for flame charts (the console exporter omits timestamps/parent IDs). Implies --trace\n'
    '      --trace-service string          OTEL_SERVICE_NAME under --trace (default: the .mpr name)\n'
    '      --watch                         Rebuild and hot-apply on every project change\n'
    '      --web-client-timeout duration   Limit for one web client bundle build, e.g. 10m (default $MXCLI_WEB_CLIENT_TIMEOUT, else 5m); on timeout the tail of deployment/log/web-client-build.log is printed\n'
    '\n'
    'Global Flags:\n'
    '      --engine string     Deprecated and ignored: there is one model engine. Kept so scripts pinning the old one keep running.\n'
    '      --json              Output in JSON format\n'
    '      --mcp string        Route model writes to a live Studio Pro MCP server (e.g. http://localhost:7782/mcp); reads come from -p\n'
    "      --mcp-check         After the command, run Studio Pro's project-wide error check (ped_check_errors, Studio Pro 11.15+) and print the report\n"
    '      --mcp-dial string   Override the TCP address dialed for --mcp (e.g. host.docker.internal:7782 from a devcontainer)\n'
    '      --mcp-run           After the command, start the app in Studio Pro (mendix_app handler, Studio Pro 11.16+) and print its URL\n'
    '      --mcp-trace         Print each MDL command with the PED tool calls it makes (implies --mcp-verbose; requires --mcp)\n'
    '      --mcp-verbose       Print each PED tool call the MCP backend makes (requires --mcp)\n'
    '  -p, --project string    Path to Mendix project (.mpr file)\n'
    '  -q, --quiet             No warning banner, and no connection or status messages (catalog build progress included)\n'
    '\n'
    'Use "mxcli run [command] --help" for more information about a command.'
)


class RuntimeRecipeTests(unittest.TestCase):
    def test_complete_explicit_runtime_controls_are_bound_without_dropping_checks(self) -> None:
        controls = {
            "app_port": 63672, "admin_port": 63673, "serve_port": 63674,
            "listen_addr": "127.0.0.1", "mxbuild_path": str(ROOT / "Fixture Tools" / "mxbuild.exe"),
            "runtime_log": str(ROOT / "fixture-runtime.log"),
            "runtime_settings": ["ScheduledEventExecution=NONE", "ApplicationRootUrl=http://127.0.0.1:63672/"],
            "app_url": "http://127.0.0.1:63672/",
        }
        fixture_request = request(RECORDED_RUN_HELP, requested_backend="hsqldb", runtime_overrides=controls)
        config = project_config(db_name="fixture_db", db_user_env_key="DB_USER", db_password_env_key="DB_PASSWORD", admin_username_env_key="ADMIN_USER", admin_password_env_key="ADMIN_PASSWORD", constant_overrides=[{"name": "Module.Secret", "env_key": "SECRET_KEY"}])
        result = resolve_runtime_recipe(fixture_request, config)
        self.assertEqual(result["status"], "RESOLVED", result["blockers"])
        self.assertEqual(result["recipe"]["arguments"], [
            "run", "--local", "--detach", "--db-type", "hsqldb", "-p", str(ROOT / "Project.mpr"), "--db-name", "fixture_db",
            "--app-port", "63672", "--admin-port", "63673", "--serve-port", "63674", "--listen-addr", "127.0.0.1",
            "--mxbuild-path", controls["mxbuild_path"], "--runtime-log", controls["runtime_log"],
            "--runtime-setting", controls["runtime_settings"][0], "--runtime-setting", controls["runtime_settings"][1],
            "--constant", "Module.Secret=${ENV:SECRET_KEY}",
        ])
        for key, value in controls.items():
            self.assertEqual(result["recipe"]["expected"][key], value)
        self.assertEqual(result["recipe"]["required_checks"], fixture_request["required_checks"])
        self.assertEqual(result["recipe"]["credential_references"], {key: config["local_runtime"][key] for key in ("db_user_env_key", "db_password_env_key", "admin_username_env_key", "admin_password_env_key")})
        self.assertEqual(result["recipe"]["secret_bindings"][0]["env_key"], "SECRET_KEY")
        self.assertEqual(result["capability_evidence"]["help_sha256"], "sha256:7a8369d5ceedf9ab8d008666b01a7ba741ae1702bb1073888b23cd8ca58a7b18")

    def test_unhandled_and_malformed_runtime_overrides_cannot_resolve(self) -> None:
        for overrides in (["--admin-port", "63673"], None, {"extra_args": ["--ensure-db"]}, {"runtime_setting": ["ScheduledEventExecution=NONE"]}):
            with self.subTest(overrides=overrides):
                result = resolve_runtime_recipe(request(RECORDED_RUN_HELP, runtime_overrides=overrides), project_config(db_name="fixture_db"))
                self.assertEqual(result["status"], "BLOCKED")
                self.assertIsNone(result["recipe"])
                self.assertIn(result["blockers"][0]["code"], {"RUNTIME_OVERRIDES_INVALID", "RUNTIME_OVERRIDE_UNSUPPORTED"})

    def test_explicit_runtime_control_values_and_settings_fail_closed(self) -> None:
        invalid = (
            {"admin_port": True}, {"admin_port": 0}, {"serve_port": 65536}, {"serve_port": "63674"},
            {"listen_addr": "localhost"}, {"mxbuild_path": ""}, {"runtime_log": None},
            {"runtime_settings": "ScheduledEventExecution=NONE"}, {"runtime_settings": [42]},
            {"runtime_settings": ["ScheduledEventExecution"]}, {"runtime_settings": ["=NONE"]},
            {"runtime_settings": ["ScheduledEventExecution="]},
            {"runtime_settings": ["ScheduledEventExecution=NONE", "ScheduledEventExecution=ALL"]},
        )
        for overrides in invalid:
            with self.subTest(overrides=overrides):
                result = resolve_runtime_recipe(request(RECORDED_RUN_HELP, runtime_overrides=overrides), project_config(db_name="fixture_db"))
                self.assertEqual(result["status"], "BLOCKED")
                self.assertIsNone(result["recipe"])
                self.assertTrue(result["blockers"][0]["code"].endswith("_INVALID"))

    def test_requested_runtime_controls_require_unambiguous_option_declarations(self) -> None:
        controls = {"admin_port": 63673, "serve_port": 63674, "listen_addr": "127.0.0.1", "mxbuild_path": str(ROOT / "mxbuild.exe"), "runtime_log": str(ROOT / "fixture.log"), "runtime_settings": ["ScheduledEventExecution=NONE"]}
        # BASE_HELP and the following additions are synthetic negative help.
        for key, value in controls.items():
            with self.subTest(missing_control=key):
                result = resolve_runtime_recipe(request(BASE_HELP, runtime_overrides={key: value}), project_config(db_name="fixture_db"))
                self.assertEqual(result["status"], "BLOCKED")
                self.assertIsNone(result["recipe"])
        for key, flag, kind in (("admin_port", "--admin-port", "int"), ("runtime_settings", "--runtime-setting", "stringArray")):
            declaration = f"  {flag} {kind} Explicit control\n"
            evidence = (
                "Examples:\n" + declaration,
                declaration.replace(flag, flag + "-extra"),
                declaration + declaration.replace("Explicit control", "Conflicting control"),
                declaration.replace(kind, "bool"),
            )
            for addition in evidence:
                with self.subTest(control=key, evidence=addition):
                    result = resolve_runtime_recipe(request(BASE_HELP + addition, runtime_overrides={key: controls[key]}), project_config(db_name="fixture_db"))
                    self.assertEqual(result["status"], "BLOCKED")
                    self.assertIsNone(result["recipe"])

    def test_same_declaration_project_aliases_compose_one_fixture_argument(self) -> None:
        # Only this synthetic recipe fixture establishes a local backend.
        # The project declaration is copied exactly from the recorded help.
        help_text = BASE_HELP.replace("  -p <project.mpr>", "  -p, --project string    Path to Mendix project (.mpr file)")
        fixture_request = request(help_text)
        result = resolve_runtime_recipe(fixture_request, project_config(db_name="fixture_db"))

        self.assertEqual(result["status"], "RESOLVED", result["blockers"])
        self.assertEqual(
            result["recipe"]["arguments"],
            ["run", "--local", "--detach", "--db-type", "hsqldb", "-p", str(ROOT / "Project.mpr"), "--dbname", "fixture_db"],
        )
        self.assertEqual(result["recipe"]["required_checks"], fixture_request["required_checks"])

    def test_unchanged_recorded_help_composes_complete_fixture_recipe(self) -> None:
        import hashlib
        from mxcli_runtime_recipe import OPTION_PATTERN, _project_flag

        self.assertEqual(
            hashlib.sha256(RECORDED_RUN_HELP.encode("utf-8")).hexdigest(),
            "7a8369d5ceedf9ab8d008666b01a7ba741ae1702bb1073888b23cd8ca58a7b18",
        )
        self.assertEqual(_project_flag(RECORDED_RUN_HELP, set(OPTION_PATTERN.findall(RECORDED_RUN_HELP))), ("-p", None))
        fixture_request = request(RECORDED_RUN_HELP, requested_backend="hsqldb")
        result = resolve_runtime_recipe(fixture_request, project_config(db_name="fixture_db"))
        self.assertEqual(result["status"], "RESOLVED", result["blockers"])
        self.assertEqual(
            result["recipe"]["arguments"],
            ["run", "--local", "--detach", "--db-type", "hsqldb", "-p", str(ROOT / "Project.mpr"), "--db-name", "fixture_db"],
        )
        self.assertEqual(result["recipe"]["required_checks"], fixture_request["required_checks"])
        self.assertEqual(result["recipe"]["database"]["name"], "fixture_db")

    def test_hsqldb_option_semantics_do_not_grant_postgresql_or_implicit_db_identity(self) -> None:
        result = resolve_runtime_recipe(request(RECORDED_RUN_HELP, requested_backend="postgresql"), project_config(db_name="fixture_db"))
        self.assertEqual(result["blockers"][0]["code"], "REQUESTED_BACKEND_UNAVAILABLE")
        self.assertIsNone(result["recipe"])
        result = resolve_runtime_recipe(request(RECORDED_RUN_HELP), project_config(db_name="fixture_db"))
        self.assertEqual(result["status"], "RESOLVED", result["blockers"])
        self.assertEqual(result["recipe"]["backend"], {"class": "LOCAL_ISOLATED", "type": "hsqldb", "source": "ONLY_ADVERTISED_LOCAL_BACKEND"})
        result = resolve_runtime_recipe(request(RECORDED_RUN_HELP, requested_backend="hsqldb"), project_config())
        self.assertEqual(result["blockers"][0]["code"], "DB_IDENTITY_UNRESOLVED")
        self.assertIsNone(result["recipe"])

    def test_backend_evidence_requires_a_supported_unambiguous_declaration(self) -> None:
        # Synthetic negative help, never substituted for RECORDED_RUN_HELP.
        stripped_help = BASE_HELP.replace("    --db-type <backend> Select the database backend\n", "").replace("    hsqldb Local embedded database backend\n", "")
        option = "      --db-type string  Database type for a local run: postgresql (default) or hsqldb (built-in file database, no server)\n"
        cases = (
            ("    hsqldb Local embedded database backend\n", "missing declaration"),
            ("Examples:\n" + option, "example declaration"),
            (option.replace("--db-type string", "--db-type-extra string"), "prefix"),
            (option.replace("--db-type string", "--dbtype string"), "unsupported spelling"),
            (option.replace(", no server", ""), "missing isolated evidence"),
            (option + "    hsqldb External database server\n", "contradictory backend evidence"),
            (option + option.replace("no server", "requires a server"), "contradictory declarations"),
            ("    --db-type <backend> Select backend\nExamples:\n    hsqldb Local embedded database backend\n", "example-only local evidence"),
            ("    --db-type <backend> Select backend\n    hsqldb Not local database backend\n", "negated local evidence"),
        )
        for evidence, label in cases:
            with self.subTest(case=label):
                result = resolve_runtime_recipe(request(stripped_help + evidence, requested_backend="hsqldb"), project_config(db_name="fixture_db"))
                self.assertEqual(result["status"], "BLOCKED")
                self.assertEqual(result["blockers"][0]["code"], "REQUESTED_BACKEND_UNAVAILABLE")
                self.assertIsNone(result["recipe"])

    def test_project_aliases_require_one_unambiguous_option_declaration(self) -> None:
        no_project = BASE_HELP.replace("-p <project.mpr>", "")
        declarations = (
            "  -p <project.mpr>\n  --project <other.mpr>\n",
            "  -p, --project string  Project path\n  --project string  Other path\n",
            "  -p, --profile string  Profile\n  --project string  Project path\n",
            "  -p <project.mpr>\nExamples:\n  mxcli run --project app.mpr\n",
            "Examples:\n  -p, --project string  Not an option declaration\n",
            "  Examples:\n  -p, --project string  Not an option declaration\n",
            "  --other string  Example: -p, --project app.mpr\n",
            "",
            "  --project-prefix string  Unsupported\n  -px string  Unsupported\n",
            "Examples:\n  mxcli run -p app.mpr\n",
        )
        for declaration in declarations:
            with self.subTest(declaration=declaration):
                result = resolve_runtime_recipe(request(no_project + declaration), project_config(db_name="fixture_db"))
                self.assertEqual(result["status"], "BLOCKED")
                self.assertEqual(result["blockers"][0]["code"], "PROJECT_ARGUMENT_UNAVAILABLE")
                self.assertIsNone(result["recipe"])

    def test_project_single_spelling_declarations_remain_supported(self) -> None:
        for flag in ("-p", "--project"):
            with self.subTest(flag=flag):
                result = resolve_runtime_recipe(request(BASE_HELP.replace("-p", flag)), project_config(db_name="fixture_db"))
                self.assertEqual(result["status"], "RESOLVED")
                self.assertIn(flag, result["recipe"]["arguments"])

    def test_other_option_aliases_remain_ambiguous(self) -> None:
        help_text = BASE_HELP.replace("  --dbname <name>", "  --db-name, --dbname string  Database")
        result = resolve_runtime_recipe(request(help_text), project_config(db_name="fixture_db"))
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["blockers"][0]["code"], "DB_IDENTITY_CONTROL_UNAVAILABLE")

    def test_recorded_help_preserves_c2_binary_root_and_authority_guards(self) -> None:
        cases = (
            ({"operating_mode_resolution": {}}, "OPERATING_MODE_UNOBSERVED"),
            ({"operating_mode_resolution": {"mode": "LIVE-SP-MCP", "tool_authority": {"mxcli_permitted": True}}}, "OPERATING_MODE_CONFLICT"),
            ({"operating_mode_resolution": {"mode": "CLOSED-AUTONOM", "tool_authority": {"mxcli_permitted": False}}}, "MXCLI_ROUTE_NOT_PERMITTED"),
            ({"binary": {}}, "MXCLI_BINARY_UNRESOLVED"),
            ({"project_mpr": str(ROOT.parent / "Outside.mpr")}, "PROJECT_MPR_OUTSIDE_ROOT"),
        )
        for updates, code in cases:
            with self.subTest(code=code):
                result = resolve_runtime_recipe(request(RECORDED_RUN_HELP, **updates), project_config(db_name="fixture_db"))
                self.assertEqual(result["blockers"][0]["code"], code)
                self.assertIsNone(result["recipe"])

    def test_composes_recipe_from_explicit_project_db_identity_and_help(self) -> None:
        result = resolve_runtime_recipe(request(BASE_HELP), project_config(db_type="hsqldb", db_name="default"))

        self.assertEqual(result["status"], "RESOLVED")
        self.assertEqual(result["recipe"]["database"], {"name": "default", "source": "PROJECT_DECLARED"})
        self.assertEqual(
            result["recipe"]["arguments"],
            ["run", "--local", "--detach", "--db-type", "hsqldb", "-p", str(ROOT / "Project.mpr"), "--dbname", "default"],
        )
        self.assertEqual(result["recipe"]["required_checks"]["authentication"], ["demo-user-switch"])

    def test_development_recipe_preserves_project_hsqldb_identity_and_detach(self) -> None:
        help_with_two_local_backends = BASE_HELP + "  --watch\n  postgresql Local database backend\n"
        config = project_config(db_type="hsqldb", db_name="default")

        result = resolve_runtime_recipe(
            request(help_with_two_local_backends, purpose="development", detach=True),
            config,
        )

        self.assertEqual(result["status"], "RESOLVED")
        recipe = result["recipe"]
        self.assertEqual(recipe["backend"], {"class": "LOCAL_ISOLATED", "type": "hsqldb", "source": "PROJECT_DECLARED"})
        self.assertEqual(recipe["database"], {"name": "default", "source": "PROJECT_DECLARED"})
        self.assertEqual(
            recipe["arguments"],
            ["run", "--local", "--watch", "--detach", "--db-type", "hsqldb", "-p", str(ROOT / "Project.mpr"), "--dbname", "default"],
        )

    def test_development_recipe_does_not_fall_back_from_declared_hsqldb(self) -> None:
        help_without_local_hsqldb = BASE_HELP.replace("hsqldb Local embedded database backend", "hsqldb file database backend") + "  --watch\n"
        help_without_local_hsqldb += "  postgresql Local database backend\n"

        result = resolve_runtime_recipe(
            request(help_without_local_hsqldb, purpose="development"),
            project_config(db_type="hsqldb"),
        )

        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["blockers"][0]["code"], "PROJECT_BACKEND_UNAVAILABLE")
        self.assertIsNone(result["recipe"])

    def test_development_request_cannot_override_project_hsqldb_with_postgresql(self) -> None:
        help_with_two_local_backends = BASE_HELP + "  --watch\n  postgresql Local database backend\n"

        result = resolve_runtime_recipe(
            request(help_with_two_local_backends, purpose="development", requested_backend="postgresql"),
            project_config(db_type="hsqldb", db_name="default"),
        )

        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["blockers"][0]["code"], "REQUESTED_BACKEND_CONFLICTS_WITH_PROJECT_RUNTIME")
        self.assertIsNone(result["recipe"])

    def test_detached_development_recipe_requires_advertised_detach_flag(self) -> None:
        help_without_detach = BASE_HELP.replace("--detach ", "").replace("  --detach\n", "") + "  --watch\n"

        result = resolve_runtime_recipe(
            request(help_without_detach, purpose="development", detach=True),
            project_config(db_type="hsqldb"),
        )

        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["blockers"][0]["code"], "DETACH_CONTROL_UNAVAILABLE")
        self.assertIsNone(result["recipe"])

    def test_uses_only_db_name_spelling_advertised_by_this_help(self) -> None:
        alternate_help = BASE_HELP.replace("--dbname <name>", "--db-name <name>").replace("--dbname <name>\n", "--db-name <name>\n")

        result = resolve_runtime_recipe(request(alternate_help), project_config(db_type="hsqldb", db_name="default"))

        self.assertEqual(result["status"], "RESOLVED")
        self.assertIn("--db-name", result["recipe"]["arguments"])
        self.assertNotIn("--dbname", result["recipe"]["arguments"])

    def test_missing_db_identity_option_fails_closed(self) -> None:
        help_without_db_name = BASE_HELP.replace("--dbname <name>", "").replace("  --dbname <name>\n", "")

        result = resolve_runtime_recipe(request(help_without_db_name), project_config(db_type="hsqldb"))

        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["blockers"][0]["code"], "DB_IDENTITY_CONTROL_UNAVAILABLE")
        self.assertIsNone(result["recipe"])

    def test_missing_db_identity_fails_closed_without_using_a_global_default(self) -> None:
        result = resolve_runtime_recipe(request(BASE_HELP), project_config(db_type="hsqldb"))

        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["blockers"][0]["code"], "DB_IDENTITY_UNRESOLVED")
        self.assertIsNone(result["recipe"])

    def test_conflicting_mcp_identity_blocks_mxcli_route(self) -> None:
        c2 = request(BASE_HELP)["operating_mode_resolution"]
        c2["operating_mode"]["mode"] = "AMBIGUOUS-SP-STATE"
        c2["operating_mode"]["tool_authority"]["mxcli_permitted"] = False

        result = resolve_runtime_recipe(request(BASE_HELP, operating_mode_resolution=c2), project_config(db_type="hsqldb"))

        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["blockers"][0]["code"], "MXCLI_ROUTE_NOT_PERMITTED")

    def test_profile_db_override_and_secret_references_are_non_secret(self) -> None:
        config = project_config(
            db_type="hsqldb",
            db_name="project_db",
            constant_overrides=[{"name": "Module.Secret", "env_key": "SECRET_KEY", "purpose": "fixture"}],
        )

        result = resolve_runtime_recipe(request(BASE_HELP), config)

        self.assertEqual(result["status"], "RESOLVED")
        self.assertEqual(result["recipe"]["database"], {"name": "project_db", "source": "PROJECT_DECLARED"})
        self.assertIn("Module.Secret=${ENV:SECRET_KEY}", result["recipe"]["arguments"])
        self.assertNotIn("secret-value", str(result))
        self.assertEqual(result["recipe"]["secret_bindings"][0]["env_key"], "SECRET_KEY")

    def test_db_type_metadata_does_not_override_a_single_supported_local_backend(self) -> None:
        result = resolve_runtime_recipe(request(BASE_HELP), project_config(db_type="postgresql", db_name="fixture_db"))

        self.assertEqual(result["status"], "RESOLVED")
        self.assertEqual(result["recipe"]["backend"]["type"], "hsqldb")
        self.assertEqual(result["recipe"]["project_runtime_metadata"]["declared_db_type"], "postgresql")

    def test_docker_verification_is_an_explicit_alternate_route(self) -> None:
        config = project_config(db_type="hsqldb")
        config["runtime"]["verification"] = "docker"

        result = resolve_runtime_recipe(request(BASE_HELP), config)

        self.assertEqual(result["status"], "ALTERNATE_ROUTE_REQUIRED")
        self.assertIsNone(result["recipe"])

    def test_unknown_project_verification_route_blocks_instead_of_defaulting_local(self) -> None:
        config = project_config(db_type="hsqldb")
        config["runtime"]["verification"] = "guess"

        result = resolve_runtime_recipe(request(BASE_HELP), config)

        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["blockers"][0]["code"], "PROJECT_VERIFICATION_ROUTE_INVALID")

    def test_malformed_local_runtime_config_blocks_instead_of_using_core_defaults(self) -> None:
        result = resolve_runtime_recipe(request(BASE_HELP), {"runtime": {"verification": "local_first"}, "local_runtime": []})

        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["blockers"][0]["code"], "PROJECT_LOCAL_RUNTIME_CONFIG_INVALID")

    def test_interactive_purpose_blocks_without_help_advertised_watch(self) -> None:
        result = resolve_runtime_recipe(
            request(BASE_HELP, purpose="implementation"),
            project_config(db_type="hsqldb"),
        )

        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["blockers"][0]["code"], "INTERACTIVE_WATCH_CONTROL_UNAVAILABLE")
        self.assertIsNone(result["recipe"])

    def test_unknown_purpose_blocks_instead_of_defaulting_to_autonomous(self) -> None:
        result = resolve_runtime_recipe(
            request(BASE_HELP, purpose="unattended_build"),
            project_config(db_type="hsqldb"),
        )

        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["blockers"][0]["code"], "RUNTIME_PURPOSE_INVALID")
        self.assertIsNone(result["recipe"])

    def test_multiple_local_backends_without_a_requirement_are_ambiguous(self) -> None:
        help_with_two_local = BASE_HELP + "postgresql Isolated local database backend\n"

        result = resolve_runtime_recipe(request(help_with_two_local), project_config())

        self.assertEqual(result["status"], "AMBIGUOUS")
        self.assertEqual(result["blockers"][0]["code"], "BACKEND_SELECTION_AMBIGUOUS")


if __name__ == "__main__":
    unittest.main()