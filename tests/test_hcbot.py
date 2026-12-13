# SPDX-License-Identifier: AGPL-3.0-or-later
import json
import shlex
import tempfile
import unittest
from pathlib import Path

from hcbot import __main__ as hcbot_main
from hcbot import accounts, chat, movelist, network_files, report, session, sound, trace, usage
from hcbot.display import DisplayError, VirtualDisplay, input_commands
from hcbot.launcher_api import ApiError, AwsMirror, game_arguments, is_forbidden_host
from hcbot.settings import RETAIL_PREFIX_PARTS, SettingsError, load_settings, settings_from

KEY = "testsessionkey"
TEMPLATE = (
    "-ChannelService", "https://login.example.test",
    "-LoginChannelOverride", "{session}",
    "-AuthBackend", "nw",
)


def settings_values(**changes):
    values = {
        "api_base": "https://login.example.test:8444",
        "game_exe": "/games/Bin64/BlightedNewWorld.exe",
        "proton": "/proton/proton",
        "steam_install": "/steam",
        "prefix_root": "/prefixes",
        "trace_root": "/trace",
        "trace_source": "/trace-source",
        "trace_script": "/scripts/trace.js",
        "width": 1280,
        "height": 720,
        "refresh": 60,
        "frame_rate_limit": 30,
        "vulkan_device": "1002:7550",
        "host_tcp_ports": [443, 8444],
        "host_udp_ports": [33435],
    }
    values.update(changes)
    return values


class LauncherApiTest(unittest.TestCase):
    def test_session_key_replaces_the_placeholder(self):
        arguments = game_arguments(TEMPLATE, KEY)
        self.assertEqual(arguments[3], KEY)
        self.assertNotIn("{session}", " ".join(arguments))

    def test_a_template_without_placeholder_is_refused(self):
        with self.assertRaises(ApiError):
            game_arguments(("-AuthBackend", "nw"), KEY)

    def test_an_amazon_value_is_refused(self):
        with self.assertRaises(ApiError):
            game_arguments(TEMPLATE + ("-AuthEndpoint", "https://sts.us-east-1.amazonaws.com"), KEY)

    def test_forbidden_hosts(self):
        self.assertTrue(is_forbidden_host("kinesis.us-east-1.amazonaws.com"))
        self.assertTrue(is_forbidden_host("d1hkbwzm1bktgo.cloudfront.net"))
        self.assertFalse(is_forbidden_host("login.local.blightedemu.com"))
        self.assertFalse(is_forbidden_host("notamazonaws.com"))


class NetworkFilesTest(unittest.TestCase):
    MIRROR = AwsMirror(hosts=("sts.us-east-1.amazonaws.com",), certificate_pem="PEM\n", ping_port=80)

    def test_hosts_file_puts_mirror_lines_before_the_system_file(self):
        text = network_files.hosts_text("127.0.0.1 localhost\n", ["127.0.0.1"], self.MIRROR.hosts)
        lines = text.splitlines()
        self.assertEqual(lines[1], "127.0.0.1 sts.us-east-1.amazonaws.com")
        self.assertEqual(lines[-1], "127.0.0.1 localhost")

    def test_trust_file_adds_the_certificate_on_a_new_line(self):
        self.assertEqual(network_files.trust_text("ROOTS", "PEM\n"), "ROOTS\nPEM\n")

    def test_a_mirror_may_only_take_amazon_names(self):
        bad = AwsMirror(hosts=("login.example.test",), certificate_pem="", ping_port=80)
        with self.assertRaises(network_files.MirrorError):
            network_files.checked_mirror_hosts(bad)
        with self.assertRaises(network_files.MirrorError):
            network_files.checked_mirror_hosts(AwsMirror(hosts=(), certificate_pem="", ping_port=80))

    def test_bwrap_binds_the_two_files_read_only(self):
        files = network_files.NetworkFiles(hosts=Path("/h"), trust=Path("/t"))
        arguments = network_files.bwrap_arguments(files)
        self.assertEqual(arguments[-1], "--")
        self.assertIn("/etc/hosts", arguments)
        self.assertEqual(arguments.count("--ro-bind"), 2)


class SettingsTest(unittest.TestCase):
    def test_the_tracked_settings_load(self):
        settings = load_settings(local=Path("/nonexistent"))
        self.assertEqual(settings.game_exe.name, "BlightedNewWorld.exe")

    def test_unknown_and_missing_keys_are_refused(self):
        with self.assertRaises(SettingsError):
            settings_from(settings_values(extra=1))
        values = settings_values()
        del values["proton"]
        with self.assertRaises(SettingsError):
            settings_from(values)

    def test_the_tracked_config_and_the_local_example_load(self):
        config = Path(__file__).parent.parent / "config"
        settings = load_settings(config / "headless.toml", config / "headless.local.example.toml")
        self.assertEqual(settings.prefix_root, Path("/path/to/headless-prefixes"))

    def test_a_trace_root_with_a_space_is_refused(self):
        with self.assertRaises(SettingsError):
            settings_from(settings_values(trace_root="/a b"))

    def test_the_retail_prefix_is_refused(self):
        retail_root = "/library/" + "/".join(RETAIL_PREFIX_PARTS[:-1])
        settings = settings_from(settings_values(prefix_root=retail_root))
        with self.assertRaises(SettingsError):
            settings.prefix_for(RETAIL_PREFIX_PARTS[-1])


class AccountsTest(unittest.TestCase):
    def test_bot_names(self):
        self.assertEqual(accounts.check_bot_name("testbot1"), "testbot1")
        for bad in ("Hc", "a b", "../x", "x" * 30):
            with self.assertRaises(accounts.AccountError):
                accounts.check_bot_name(bad)

    def test_an_account_is_saved_private_and_loaded(self):
        with tempfile.TemporaryDirectory() as folder:
            account = accounts.new_account("hcbot99")
            path = accounts.save_account(Path(folder), account)
            self.assertEqual(path.stat().st_mode & 0o777, accounts.PRIVATE_FILE_MODE)
            self.assertEqual(accounts.load_account(Path(folder)), account)
            with self.assertRaises(FileExistsError):
                accounts.save_account(Path(folder), account)


def trace_sources(root: Path) -> tuple[Path, Path]:
    """A fake gadget source folder and movement script under `root`."""
    source = root / "source"
    source.mkdir()
    for library in (trace.GADGET_LIBRARY, trace.PRELOAD_LIBRARY):
        (source / library).write_bytes(b"lib")
    script = root / "trace.js"
    script.write_text("//")
    return source, script


class TraceTest(unittest.TestCase):
    def test_each_bot_gets_its_own_gadget_folder_and_config(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            source, script = trace_sources(root)
            setup = trace.prepare_trace(source, root / "bot", script, root / "logs" / "t.log")
            config = json.loads((root / "bot" / trace.GADGET_CONFIG).read_text())
            scripts = Path(config["interaction"]["path"])
            self.assertEqual(config["interaction"]["type"], "script-directory")
            self.assertTrue(setup.preload.exists())
            expected = {
                trace.MOVEMENT_SCRIPT_NAME: (script, setup.log),
                trace.CLIENT_SCRIPT_NAME: (trace.CLIENT_SCRIPT, setup.client_log),
            }
            for name, (target, log) in expected.items():
                self.assertEqual((scripts / f"{name}.js").resolve(), target.resolve())
                script_config = json.loads((scripts / f"{name}.config").read_text())
                self.assertEqual(script_config["parameters"]["log"], str(log))
            self.assertEqual(setup.client_log, root / "logs" / "t.client.log")

    def test_a_second_prepare_replaces_the_links(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            source, script = trace_sources(root)
            trace.prepare_trace(source, root / "bot", script, root / "logs" / "a.log")
            setup = trace.prepare_trace(source, root / "bot", script, root / "logs" / "b.log")
            config = json.loads((root / "bot" / trace.SCRIPTS_FOLDER / "client.config").read_text())
            self.assertEqual(config["parameters"]["log"], str(setup.client_log))


class SessionTest(unittest.TestCase):
    def test_the_start_script_hides_the_desktop_and_passes_the_game_variables(self):
        settings = settings_from(settings_values())
        environment = session.game_environment(settings, "testbot1", Path("/trace/pre.so"))
        self.assertEqual(environment["STEAM_COMPAT_DATA_PATH"], "/prefixes/testbot1")
        self.assertEqual(environment[session.FRAME_RATE_VARIABLE], "30")
        guard = session.sound_guard_command("testbot1")
        script = session.start_script(
            settings, Path("/run dir"), ["bwrap", "game"], environment, guard
        )
        lines = script.splitlines()
        self.assertEqual(lines[1], "unset DISPLAY WAYLAND_DISPLAY GAMESCOPE_WAYLAND_DISPLAY")
        self.assertEqual(shlex.split(lines[2]), [*guard, ">>", "/run dir/gamescope.log", "2>&1", "&"])
        self.assertEqual(guard[-2:], ["sound-guard", "testbot1"])
        command = shlex.split(lines[3])
        self.assertEqual(command[:3], ["exec", "gamescope", "--backend"])
        self.assertEqual(command[3], "headless")
        self.assertIn("LD_PRELOAD=/trace/pre.so", command)
        self.assertIn("-u WAYLAND_DISPLAY", command[command.index("-c") + 1])
        self.assertEqual(command[-5:], ["bwrap", "game", ">", "/run dir/gamescope.log", "2>&1"])

    def test_the_game_runs_in_the_bot_s_private_network(self):
        settings = settings_from(settings_values())
        files = network_files.NetworkFiles(hosts=Path("/h"), trust=Path("/t"))
        command = session.game_command(settings, files, ["-arg"])
        helper = command.index("private-net")
        self.assertEqual(command[helper + 1], "--")
        self.assertEqual(command[helper + 2:], [
            *network_files.bwrap_arguments(files), "/proton/proton", "run",
            "/games/Bin64/BlightedNewWorld.exe", "-arg",
        ])

    def test_the_private_net_command_hands_bwrap_its_arguments_as_given(self):
        settings = settings_from(settings_values())
        files = network_files.NetworkFiles(hosts=Path("/h"), trust=Path("/t"))
        command = session.game_command(settings, files, ["-arg"])
        given = command[command.index("private-net") + 1:]
        parsed = hcbot_main.parser().parse_args(["private-net", *given])
        self.assertEqual(hcbot_main.private_net_arguments(parsed), given[1:])

    def test_no_preload_without_trace(self):
        settings = settings_from(settings_values())
        self.assertNotIn("LD_PRELOAD", session.game_environment(settings, "testbot1", None))


class RecordingDisplay(VirtualDisplay):
    def __init__(self):
        super().__init__(x_display=":9", wayland_display="gamescope-9")
        object.__setattr__(self, "calls", [])

    def _run(self, *arguments):
        self.calls.append(arguments)
        return ""


class DisplayTest(unittest.TestCase):
    def test_a_held_key_is_pressed_then_released(self):
        display = RecordingDisplay()
        pressed, released = display.hold("w", 0)
        self.assertEqual(display.calls, [("xdotool", "keydown", "w"), ("xdotool", "keyup", "w")])
        self.assertLessEqual(pressed, released)

    def test_a_held_button_is_pressed_then_released(self):
        display = RecordingDisplay()
        display.hold("mouse1", 0)
        self.assertEqual(
            display.calls, [("xdotool", "mousedown", "1"), ("xdotool", "mouseup", "1")]
        )

    def test_bad_inputs_are_refused(self):
        for bad in ("mousex", "", "two words"):
            with self.assertRaises(DisplayError):
                input_commands(bad)

    def test_a_click_moves_waits_and_holds_the_button(self):
        display = RecordingDisplay()
        display.click(10, 20, 3)
        call = display.calls[0]
        self.assertEqual(call[:4], ("xdotool", "mousemove", "10", "20"))
        down = call.index("mousedown")
        self.assertEqual(call[down : down + 3], ("mousedown", "3", "sleep"))
        self.assertEqual(call[-2:], ("mouseup", "3"))

    def test_a_relative_mouse_move_takes_negative_numbers(self):
        display = RecordingDisplay()
        display.move_mouse_relative(-400, 0)
        self.assertEqual(display.calls, [("xdotool", "mousemove_relative", "--", "-400", "0")])

    def test_a_click_hovers_with_a_second_move_before_the_press(self):
        # The game UI took the first click on a new button as a hover only (Observed
        # 2026-12-09, notes/findings/2026-12-09-screen-reading.md).
        display = RecordingDisplay()
        display.click(10, 20)
        call = display.calls[0]
        moves = [index for index, word in enumerate(call) if word == "mousemove"]
        self.assertGreaterEqual(len(moves), 3)
        self.assertLess(moves[-1], call.index("mousedown"))
        self.assertEqual(call[moves[-1] : moves[-1] + 3], ("mousemove", "10", "20"))

    def test_a_quick_click_moves_waits_and_clicks_once(self):
        # A held press on a bag item showed only its tooltip; a quick click opened its Actions
        # menu (Observed live 2026-12-10).
        display = RecordingDisplay()
        display.quick_click(10, 20, 1)
        call = display.calls[0]
        self.assertEqual(call[:4], ("xdotool", "mousemove", "10", "20"))
        self.assertEqual(call[-2:], ("click", "1"))
        self.assertNotIn("mousedown", call)


class UsageTest(unittest.TestCase):
    def test_flat_keyed_lines(self):
        self.assertEqual(usage.parse_flat_keyed("anon 10\nfile 20\nbad x"), {"anon": 10, "file": 20})

    def test_only_vram_regions_count(self):
        text = "drm/0000:03:00.0/vram 100\ndrm/0000:00:02.0/vram 5\ndrm/0000:03:00.0/gtt 999"
        self.assertEqual(usage.parse_dmem(text), 105)

    def test_processes_of_child_cgroups_count(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            (root / "child").mkdir()
            (root / "cgroup.procs").write_text("")
            (root / "child" / "cgroup.procs").write_text("1\n2\n")
            self.assertEqual(sorted(usage.cgroup_pids(root)), [1, 2])


if __name__ == "__main__":
    unittest.main()


class SoundTest(unittest.TestCase):
    def test_only_the_units_playing_streams_are_muted(self):
        with tempfile.TemporaryDirectory() as root:
            proc = Path(root)
            cgroups = {
                "10": "0::/user.slice/app.slice/hcbot-testbot1.service/falcond-dmem-1\n",
                "11": "0::/user.slice/app.slice/hcbot-testbot11.service\n",
                "12": "0::/user.slice/app.slice/app-steam.scope\n",
            }
            for pid, cgroup in cgroups.items():
                (proc / pid).mkdir()
                (proc / pid / sound.CGROUP_FILE).write_text(cgroup)

            def stream(index, pid, mute=False):
                return {"index": index, "mute": mute, "properties": {sound.PROCESS_ID_PROPERTY: pid}}

            sink_inputs = [
                stream(1, "10"),
                stream(2, "10", mute=True),
                stream(3, "11"),
                stream(4, "12"),
                stream(5, "99"),
                {"index": 6, "mute": False, "properties": {}},
            ]
            self.assertEqual(sound.streams_to_mute(sink_inputs, "hcbot-testbot1", proc), [1])


def move_list_values(**changes):
    values = {
        "name": "test list",
        "settle_s": 0,
        "setup": ["!god on"],
        "step": [
            {
                "name": "jump while running",
                "after_s": 0,
                "actions": [
                    {"input": "w", "at_s": 0, "hold_s": 0.02},
                    {"input": "space", "at_s": 0.01, "hold_s": 0},
                ],
            },
        ],
    }
    values.update(changes)
    return values


class MoveListTest(unittest.TestCase):
    def test_a_list_is_read(self):
        move_list = movelist.parse_move_list(move_list_values(), "test")
        self.assertEqual(move_list.setup, ("!god on",))
        self.assertEqual(move_list.steps[0].actions[1].input, "space")

    def test_bad_lists_are_refused(self):
        step = move_list_values()["step"][0]
        bad_lists = [
            move_list_values(extra=1),
            move_list_values(settle_s=-1),
            move_list_values(setup=[""]),
            move_list_values(step=[step, step]),
            move_list_values(step=[{**step, "actions": []}]),
            move_list_values(step=[{**step, "actions": [{"input": "mousex", "at_s": 0, "hold_s": 0}]}]),
        ]
        for values in bad_lists:
            with self.assertRaises(movelist.MoveListError):
                movelist.parse_move_list(values, "test")

    def test_the_timeline_releases_before_a_press_at_the_same_time(self):
        step = movelist.Step(
            name="twice",
            after_s=0,
            actions=(movelist.Action("mouse1", 0, 0.5), movelist.Action("mouse1", 0.5, 0.1)),
        )
        self.assertEqual(
            movelist.timeline(step),
            [(0, "press", "mouse1"), (0.5, "release", "mouse1"), (0.5, "press", "mouse1"),
             (0.6, "release", "mouse1")],
        )

    def test_a_list_is_played_in_order_with_chat_first(self):
        display = RecordingDisplay()
        records = []
        movelist.play(display, movelist.parse_move_list(move_list_values(), "test"), records.append)
        words = [call[1:] for call in display.calls]
        self.assertEqual(words[0], ("key", chat.CHAT_KEY))
        self.assertEqual(words[1][-1], "!god on")
        self.assertEqual(
            words[3:],
            [("keydown", "w"), ("keydown", "space"), ("keyup", "space"), ("keyup", "w")],
        )
        self.assertEqual([record["kind"] for record in records], ["setup", "step"])
        step = records[1]
        self.assertLessEqual(step["start_unix"], step["inputs"][0]["unix"])
        self.assertLessEqual(step["inputs"][-1]["unix"], step["end_unix"])

    def test_the_tracked_move_lists_are_valid(self):
        lists = sorted((Path(__file__).parent.parent / "movelists").glob("*.toml"))
        self.assertTrue(lists)
        for path in lists:
            movelist.load_move_list(path)


RETAIL_LIMITS_LINE = (
    "7 LIMITS utc_ms=500 settings=0x1 threshold=0.0100 idle_vertical=0.5000 idle_horizontal=0.3000"
    " per_missed_state=0.4000 max_missed_states=5 full=1.0000 failed_before_snap=4"
    " physical_fraction=0.5000"
)


def client_lines(*texts):
    return [line for line in map(report.parse_client_line, texts) if line is not None]


class ReportTest(unittest.TestCase):
    def test_lines_are_parsed_and_others_left_out(self):
        lines = client_lines(
            RETAIL_LIMITS_LINE,
            "7 PULL utc_ms=1500 counter=4 kind=apply offset=0.3,0.4,0 gap=0.6,0.8,0 blend=0.2",
            "7 delaytrace waiting",
        )
        self.assertEqual([line.kind for line in lines], ["LIMITS", "PULL"])
        self.assertEqual(report.vector_length(lines[1].values["gap"]), 1.0)
        self.assertTrue(report.limits_are_retail(lines))

    def test_limits_other_than_retail_and_missing_limits(self):
        loose = RETAIL_LIMITS_LINE.replace("threshold=0.0100", "threshold=0.5000")
        self.assertFalse(report.limits_are_retail(client_lines(loose)))
        self.assertIsNone(report.limits_are_retail([]))

    def test_a_step_counts_its_own_pulls_and_take_overs(self):
        lines = client_lines(
            "7 TAKEOVER utc_ms=900 counter=1 takeovers=3 snap_fails=0",
            "7 PULL utc_ms=1500 counter=4 kind=apply offset=0.3,0.4,0 gap=0.6,0.8,0 blend=0.2",
            "7 TAKEOVER utc_ms=1600 counter=5 takeovers=5 snap_fails=1",
            "7 PULL utc_ms=2500 counter=9 kind=apply offset=9,9,9 gap=9,9,9 blend=0",
        )
        step = report.step_report({"name": "a", "start_unix": 1.0, "end_unix": 2.0}, lines)
        self.assertEqual((step.pulls, step.takeovers, step.snap_fails), (1, 2, 1))
        self.assertAlmostEqual(step.largest_pull_m, 0.5)
        self.assertTrue(step.has_difference)
        quiet = report.step_report({"name": "b", "start_unix": 3.0, "end_unix": 4.0}, lines)
        self.assertFalse(quiet.has_difference)

    def test_move_list_report_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            client_log = Path(folder) / "client.log"
            client_log.write_text("7 PULL utc_ms=1500 counter=4 kind=apply offset=0.3,0.4,0 "
                                  "gap=0.6,0.8,0 blend=0.2\n")
            run_file = Path(folder) / "run.jsonl"
            head = {"kind": "run", "bot": "hcbot99", "list": "movement",
                    "started_utc": "20261209T000000Z", "client_log": str(client_log)}
            step = {"kind": "step", "name": "a", "start_unix": 1.0, "end_unix": 2.0, "inputs": []}
            run_file.write_text(json.dumps(head) + "\n" + json.dumps(step) + "\n")
            text = report.report(run_file)
        self.assertIn("# Move-list run: movement (20261209T000000Z)", text)
        self.assertIn("| a | 1 | 0.500 | 1.000 | 0 | 0 | difference |", text)

    def test_the_report_names_the_limits_and_each_step(self):
        head = {"list": "movement", "started_utc": "20261209T000000Z", "bot": "hcbot99"}
        step = report.StepReport("jump", 2, 0.1, 0.2, 1, 0)
        text = report.render(head, [step], True)
        self.assertIn("retail (Observed", text)
        self.assertIn("| jump | 2 | 0.100 | 0.200 | 1 | 0 | difference |", text)
        self.assertIn("lead, never proof", text)
