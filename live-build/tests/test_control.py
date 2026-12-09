"""Full-control tools (clouddesk_control.py): gate, validation, files, shell, input, safety folder, panel banner, registration. The X programs are stubbed; the shell and files are real."""
import json, os, stat, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_control as ct, clouddesk_admin_core as core, clouddesk_admin_tools as tools, clouddesk_autonomy as au

class T(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.state = self.d / "state"
        p = [mock.patch.object(core, "STATE", self.state), mock.patch.object(au, "is_on", lambda *a, **k: True), mock.patch.object(ct.shutil, "which", lambda n: None if n in ("notify-send", "logger") else "/usr/bin/" + n), mock.patch.object(ct, "_vscreen_up", lambda: None)]
        for x in p: x.start(); self.addCleanup(x.stop)
        ct._last_notice[0] = 0
    def test_window_list_says_no_windows_on_an_empty_desktop(self):
        with mock.patch.object(ct, "_x", return_value=json.dumps({"exit": 1})): self.assertEqual(ct.window_list(), "no windows")
        with mock.patch.object(ct, "_x", return_value=json.dumps({"exit": 1, "stderr": "Cannot open display"})): self.assertIn("Cannot open display", ct.window_list())
        with mock.patch.object(ct, "_x", return_value="0x01 0 host Terminal"): self.assertIn("Terminal", ct.window_list())
    def test_package_command_without_internet_gets_a_hint_and_other_commands_do_not(self):
        off = {"exit": 100, "stderr": "Temporary failure resolving 'deb.debian.org'"}
        with mock.patch.object(ct.core, "run", return_value=dict(off)): o = json.loads(ct.shell_run("apt-get update"))
        self.assertIn("No internet", o["hint"]); self.assertEqual(o["exit"], 100)
        with mock.patch.object(ct.core, "run", return_value=dict(off)): self.assertNotIn("hint", json.loads(ct.shell_run("echo Temporary failure resolving")))
        with mock.patch.object(ct.core, "run", return_value={"exit": 0, "stdout": "ok"}): self.assertNotIn("hint", json.loads(ct.shell_run("apt list")))
    def test_all_tools_registered_and_remote_reachable(self):
        for n in ct.CONTROL_TOOLS: self.assertIn(n, tools.TOOLS); self.assertNotIn(n, tools.LOCAL_ONLY)
        self.assertEqual(set(ct.CONTROL_TOOLS), set(ct.TOOLS))
    def test_gate_closed_when_autonomy_off_for_every_tool(self):
        args = {"real_screen": ("on",), "shell_run": ("echo hi",), "fs_list": (str(self.d),), "fs_read": (str(self.d / "x"),), "fs_read_b64": (str(self.d / "x"),), "fs_write": (str(self.d / "x"), "a"),
                "screen_size": (), "screen_capture": (), "mouse_move": (1, 1), "mouse_click": (1, 1), "key_press": ("ctrl+l",), "type_text": ("a",), "window_list": (),
                "window_focus": ("a",), "app_launch": ("true",), "open_url": ("https://example.org/",)}
        self.assertEqual(set(args), set(ct.CONTROL_TOOLS))
        with mock.patch.object(au, "is_on", lambda *a, **k: False), mock.patch.object(core, "run", side_effect=AssertionError("ran")), mock.patch("subprocess.Popen", side_effect=AssertionError("ran")):
            for n, a in args.items(): self.assertIn("control is off", ct.TOOLS[n](*a), n)
        self.assertFalse((self.d / "x").exists())
    def test_shell_runs_real_command_and_audits_it_in_full(self):
        o = json.loads(ct.shell_run("echo hello; echo err >&2; exit 3"))
        self.assertEqual((o["exit"], o["stdout"].strip(), o["stderr"].strip()), (3, "hello", "err"))
        self.assertIn("echo hello", (self.state / "admin-audit.log").read_text())
    def test_shell_timeout_kills_and_bad_input_refused(self):
        o = json.loads(ct.shell_run("sleep 30", timeout=1)); self.assertIn("timeout", o["error"])
        for bad in ("", "  ", "x" * 8001, "a\x00b"): self.assertEqual(ct.shell_run(bad), "Error: bad command")
        for bad in (0, 601, True, "5"): self.assertEqual(ct.shell_run("true", timeout=bad), "Error: timeout must be 1-600")
    def test_shell_cwd_and_env(self):
        o = json.loads(ct.shell_run("pwd; echo $DISPLAY", cwd=str(self.d))); self.assertEqual(o["stdout"].split(), [str(self.d.resolve()), ":99"])
        self.assertIn("folder", ct.shell_run("true", cwd=str(self.d / "nope")) if False else ct.shell_run("true", cwd=str(Path(__file__))))
    def test_files_roundtrip_anywhere_and_binary_chunks(self):
        f = self.d / "sub" / "a.txt"
        self.assertTrue(ct.fs_write(str(f), "salut é").startswith("ok")); self.assertTrue(ct.fs_write(str(f), "!", append=True).startswith("ok"))
        self.assertEqual(ct.fs_read(str(f)), "salut é!")
        names = [e["name"] for e in json.loads(ct.fs_list(str(self.d)))]; self.assertIn("sub", names)
        b = self.d / "b.bin"; b.write_bytes(bytes(range(256)) * 400)
        got = b""; off = 0
        while True:
            j = json.loads(ct.fs_read_b64(str(b), off, 40000)); got += __import__("base64").b64decode(j["b64"]); off += j["n"]
            if j["done"]: break
        self.assertEqual(got, b.read_bytes())
    def test_safety_folder_closed_to_file_tools_including_symlink(self):
        self.state.mkdir(); (self.state / "secret").write_text("x"); link = self.d / "ln"; link.symlink_to(self.state)
        for p in (self.state, self.state / "secret", link / "secret"):
            for fn, a in ((ct.fs_read, (str(p),)), (ct.fs_list, (str(p),)), (ct.fs_write, (str(p), "y")), (ct.fs_read_b64, (str(p),))): self.assertIn("safety folder", fn(*a))
        self.assertEqual((self.state / "secret").read_text(), "x")
    def test_path_and_size_validation(self):
        for p in ("", "relative/x", "a\x00b", 5): self.assertIn("Error", ct.fs_read(p))
        self.assertIn("Error", ct.fs_write(str(self.d / "big"), "x" * 200_001)); self.assertFalse((self.d / "big").exists())
        self.assertIn("Error", ct.fs_read(str(self.d), 0)); self.assertIn("Error", ct.fs_read(str(self.d), 24001)); self.assertIn("Error", ct.fs_read_b64(str(self.d / "x"), -1, 10)); self.assertIn("Error", ct.fs_read_b64(str(self.d / "x"), 0, 40001))
    def test_input_tools_build_exact_argv_without_a_shell(self):
        seen = []
        with mock.patch.object(core, "run", lambda argv, timeout=120, env=None, cwd=None, protect=False: seen.append((argv, env["DISPLAY"])) or {"exit": 0, "stdout": "ok"}):
            ct.mouse_click(10, 20, 3, 2); ct.mouse_move(5, 6); ct.key_press("ctrl+l"); ct.type_text("a; rm -rf ~ $(x)"); ct.window_focus("Firefox")
        self.assertEqual([a for a, _ in seen], [["/usr/bin/xdotool", "mousemove", "10", "20", "click", "--repeat", "2", "3"], ["/usr/bin/xdotool", "mousemove", "5", "6"],
            ["/usr/bin/xdotool", "key", "--", "ctrl+l"], ["/usr/bin/xdotool", "type", "--delay", "20", "--", "a; rm -rf ~ $(x)"], ["/usr/bin/wmctrl", "-a", "Firefox"]])
        self.assertTrue(all(d == ":99" for _, d in seen))
    def test_input_validation_rejects_bad_values_before_anything_runs(self):
        with mock.patch.object(core, "run", side_effect=AssertionError("ran")):
            for r in (ct.mouse_move(-1, 0), ct.mouse_move(1, 10001), ct.mouse_move(True, 1), ct.mouse_click(1, 1, 9), ct.mouse_click(1, 1, 1, 4), ct.key_press("a b"), ct.key_press("--clearmodifiers x"),
                      ct.key_press(""), ct.type_text(""), ct.type_text("x" * 2001), ct.window_focus(""), ct.screen_capture(0), ct.screen_capture(50, 5), ct.open_url("file:///etc/passwd"),
                      ct.open_url("javascript:alert(1)"), ct.open_url("https://a b"), ct.app_launch(""), ct.app_launch("'unclosed")): self.assertTrue(r.startswith("Error"), r)
    def test_missing_program_is_a_clear_error(self):
        with mock.patch.object(ct.shutil, "which", lambda n: None): self.assertIn("not installed", ct.mouse_move(1, 1)); self.assertIn("not installed", ct.screen_capture())
    def test_screen_capture_inline_when_small_and_path_when_large(self):
        shots = self.d / "shots"
        def fake(argv, timeout=120, env=None, cwd=None, protect=False):
            full = Path(argv[-1]); t = full.with_name(full.stem + "-thumb.jpg"); t.write_bytes(b"J" * self.size); return {"exit": 0, "stdout": ""}
        with mock.patch.object(core, "run", fake), mock.patch.object(ct, "SHOTS", shots):
            self.size = 1000; a = json.loads(ct.screen_capture()); self.assertIn("b64", a)
            self.size = 50000; b = json.loads(ct.screen_capture()); self.assertNotIn("b64", b); self.assertEqual(b["bytes"], 50000)
    def test_app_launch_is_detached_without_shell_and_open_url_quotes(self):
        with mock.patch("subprocess.Popen") as pp:
            pp.return_value.pid = 7; self.assertEqual(json.loads(ct.app_launch("firefox-esr --new-tab https://example.org/a?b=1&c=2"))["pid"], 7)
            ct.open_url("https://example.org/x?q=1&r=$(id)")
        argv = pp.call_args_list[0][0][0]; self.assertEqual(argv, ["/usr/bin/firefox-esr", "--new-tab", "https://example.org/a?b=1&c=2"]); self.assertFalse(pp.call_args_list[0][1].get("shell"))
        self.assertEqual(pp.call_args_list[1][0][0][-1], "https://example.org/x?q=1&r=$(id)")
    def test_notice_shown_once_per_burst(self):
        n = []
        with mock.patch.object(ct.shutil, "which", lambda x: None if x == "logger" else "/usr/bin/" + x), mock.patch.object(core, "run", lambda argv, timeout=120, env=None, cwd=None, protect=False: n.append(argv[0]) or {"exit": 0, "stdout": "ok"}):
            ct.mouse_move(1, 1); ct.mouse_move(2, 2)
        self.assertEqual(n.count("notify-send"), 1)
    def test_panel_banner_present_and_matches_every_control_tool(self):
        import re
        html = (Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk/index.html").read_text(encoding="utf-8")
        m = re.search(r"const CTLRE=/\^\((.*?)\)/;", html); self.assertTrue(m); rx = re.compile("^(" + m.group(1) + ")")
        for n in ct.CONTROL_TOOLS: self.assertTrue(rx.match(n), n)
        self.assertIn("CONTRÔLE L’ORDINATEUR", html)
    def test_packages_for_input_and_capture_are_in_every_profile(self):
        for prof in ("lean", "slim", "standard"):
            names = (Path(__file__).resolve().parents[1] / "profiles" / f"{prof}.list.chroot").read_text().split(); [self.assertIn(x, names) for x in ("xdotool", "scrot", "xvfb", "xprintidle")]
    def test_default_is_the_virtual_screen_and_real_screen_needs_a_grant(self):
        seen = []
        with mock.patch.object(core, "run", lambda argv, timeout=120, env=None, cwd=None, protect=False: seen.append((argv[0], env["DISPLAY"])) or {"exit": 0, "stdout": "ok"}):
            ct.mouse_move(1, 1); self.assertIn("not granted", ct.mouse_move(1, 1, display="main")); self.assertIn("not granted", ct.shell_run("true", display="main"))
            self.assertIn("display must be", ct.mouse_move(1, 1, display=":0"))
        self.assertTrue(all(d == ":99" for _, d in seen))
    def test_real_screen_grant_is_timed_audited_and_releasable(self):
        with mock.patch.object(core, "run", lambda argv, timeout=120, env=None, cwd=None, protect=False: {"exit": 0, "stdout": "x:5 y:6 screen:0 window:1\n"}):
            self.assertTrue(json.loads(ct.real_screen("on"))["ok"]); self.assertTrue(ct._real_active())
            self.assertEqual(ct.mouse_move(5, 6, display="main"), "x:5 y:6 screen:0 window:1")
            self.assertIn("released", ct.real_screen("off")); self.assertFalse(ct._real_active())
        self.assertIn("real_screen_end", (self.state / "admin-audit.log").read_text())
        self.assertIn("Error", ct.real_screen("maybe"))
        ct.real_screen("on")
        real = ct.time.time
        with mock.patch.object(ct.time, "time", lambda: real() + ct.REAL_SECONDS + 5): self.assertFalse(ct._real_active())
    def test_real_screen_yields_when_person_moves_the_mouse(self):
        loc = ["x:5 y:6 screen:0 window:1"]
        def run(argv, timeout=120, env=None, cwd=None, protect=False):
            if argv[0] == "xprintidle": return {"exit": 0, "stdout": "60000"}
            if argv[-1] == "getmouselocation": return {"exit": 0, "stdout": loc[0]}
            return {"exit": 0, "stdout": "ok"}
        with mock.patch.object(core, "run", run):
            ct.real_screen("on"); ct.mouse_move(5, 6, display="main"); ct._last_act["t"] -= 5
            loc[0] = "x:400 y:300 screen:0 window:1"
            r = ct.mouse_click(1, 1, display="main")
        self.assertIn("touched", r); self.assertFalse(ct._real_active())
    def test_real_screen_yields_when_person_types(self):
        def run(argv, timeout=120, env=None, cwd=None, protect=False):
            if argv[0] == "xprintidle": return {"exit": 0, "stdout": "300"}
            if argv[-1] == "getmouselocation": return {"exit": 0, "stdout": "x:5 y:6 screen:0 window:1"}
            return {"exit": 0, "stdout": "ok"}
        with mock.patch.object(core, "run", run):
            ct.real_screen("on"); ct.mouse_move(5, 6, display="main"); ct._last_act["t"] -= 5
            r = ct.key_press("a", display="main")
        self.assertIn("touched", r); self.assertFalse(ct._real_active())
    def test_real_screen_continues_when_person_is_idle(self):
        def run(argv, timeout=120, env=None, cwd=None, protect=False):
            if argv[0] == "xprintidle": return {"exit": 0, "stdout": "9000"}
            if argv[-1] == "getmouselocation": return {"exit": 0, "stdout": "x:5 y:6 screen:0 window:1"}
            return {"exit": 0, "stdout": "ok"}
        with mock.patch.object(core, "run", run):
            ct.real_screen("on"); ct.mouse_move(5, 6, display="main"); ct._last_act["t"] -= 5
            self.assertEqual(ct.key_press("a", display="main"), "ok"); self.assertTrue(ct._real_active())
    def test_virtual_screen_start_is_checked_and_never_needs_the_real_one(self):
        with mock.patch.object(ct, "_vscreen_up", lambda: "Error: Xvfb is not installed on this image"):
            self.assertIn("Xvfb", ct.mouse_move(1, 1)); self.assertIn("Xvfb", ct.shell_run("true"))
    def test_agent_browser_uses_own_profile_and_no_remote(self):
        with mock.patch("subprocess.Popen") as pp:
            pp.return_value.pid = 1; ct.open_url("https://example.org/")
        a = pp.call_args[0][0]; self.assertIn("--no-remote", a); self.assertIn("agent-browser-profile", " ".join(a)); self.assertEqual(pp.call_args[1]["env"]["DISPLAY"], ":99")
    def test_package_commands_are_protected_from_stop_and_get_a_long_timeout(self):
        seen = []
        with mock.patch.object(core, "run", lambda argv, timeout=120, env=None, cwd=None, protect=False: seen.append((timeout, protect)) or {"exit": 0, "stdout": ""}):
            ct.shell_run("sudo -n apt-get -y upgrade", timeout=5); ct.shell_run("echo apt-get-not-a-word-here is-not-it; ls /tmp/x-apt", timeout=5); ct.shell_run("pip install x", timeout=5)
        self.assertEqual(seen, [(1800, True), (5, False), (1800, True)])
    def test_results_stay_far_below_the_relay_limit(self):
        o = json.loads(ct.shell_run("head -c 100000 /dev/zero | tr '\\0' 'a'; head -c 100000 /dev/zero | tr '\\0' 'b' >&2")); self.assertLess(len(json.dumps(o)), 30_000); self.assertIn("cut", o["stdout"])
        f = self.d / "big.txt"; f.write_text('"\n' * 50_000); r = ct.fs_read(str(f)); self.assertLessEqual(len(json.dumps(r)), 60_000)
        b = self.d / "b.bin"; b.write_bytes(os.urandom(100_000)); self.assertLess(len(ct.fs_read_b64(str(b), 0, 40000)), 60_000)
    def test_a_tool_that_raises_answers_with_an_error_instead_of_killing_the_result(self):
        import clouddesk_link as L
        def boom(**k): raise PermissionError("denied")
        with mock.patch.dict(tools.TOOLS, {"fs_read": boom}):
            out = L.Link.call_tool(None, "fs_read", {"path": "/x"})
        self.assertEqual(out, "Error: tool failed (PermissionError)")
        with mock.patch.dict(tools.TOOLS, {"fs_read": ct.fs_read}): self.assertTrue(L.Link.call_tool(None, "fs_read", {"nope": 1}).startswith("Error: bad arguments"))
if __name__ == "__main__": unittest.main()
