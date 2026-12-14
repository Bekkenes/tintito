# Unit tests for the Omalauncher terminal client: python3 -m unittest discover -s test -p '*_test.py'
import importlib.util
import pathlib
import unittest

path = pathlib.Path(__file__).resolve().parent.parent / "oma" / "tintito-tui.py"
spec = importlib.util.spec_from_file_location("tintito_tui", path)
tui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tui)

ESC = "\x1b"
UP = b"\x1b[A"
DOWN = b"\x1b[B"


class LineEditorTest(unittest.TestCase):
    def setUp(self):
        self.ed = tui.LineEditor()

    def test_typing_is_echoed_locally_and_not_sent(self):
        screen, sent, quit = self.ed.feed(b"loo", False)
        self.assertEqual(screen, ESC + "7loo")
        self.assertEqual(sent, b"")
        self.assertFalse(quit)

    def test_backspace_edits_before_sending(self):
        self.ed.feed(b"loo", False)
        screen, _, _ = self.ed.feed(b"\x7f", False)
        self.assertEqual(screen, ESC + "8" + ESC + "[J" + ESC + "7lo")
        _, sent, _ = self.ed.feed(b"\x08k\r", False)
        self.assertEqual(sent, b"lk\r\n")

    def test_enter_sends_whole_line_and_keeps_it_on_screen(self):
        self.ed.feed(b"look", False)
        screen, sent, _ = self.ed.feed(b"\r\n", False)
        self.assertEqual(sent, b"look\r\n")
        self.assertTrue(screen.endswith("look\r\n"))

    def test_cr_lf_and_lone_lf_are_one_enter_each(self):
        _, sent, _ = self.ed.feed(b"a\r\nb\nc\r", False)
        self.assertEqual(sent, b"a\r\nb\r\nc\r\n")

    def test_empty_enter_still_sends_newline(self):
        _, sent, _ = self.ed.feed(b"\r", False)
        self.assertEqual(sent, b"\r\n")

    def test_hidden_input_is_not_drawn_or_remembered(self):
        screen, _, _ = self.ed.feed(b"hunter2", True)
        self.assertEqual(screen, "")
        screen, sent, _ = self.ed.feed(b"\r", True)
        self.assertEqual(sent, b"hunter2\r\n")
        self.assertNotIn("hunter2", screen)
        self.assertEqual(self.ed.history, [])

    def test_history_up_and_down_restores_draft(self):
        self.ed.feed(b"north\rsouth\r", False)
        self.ed.feed(b"dra", False)
        self.ed.feed(UP, False)
        self.assertEqual(self.ed.buf, "south")
        self.ed.feed(UP + UP, False)
        self.assertEqual(self.ed.buf, "north")
        self.ed.feed(DOWN + DOWN, False)
        self.assertEqual(self.ed.buf, "dra")

    def test_escape_sequence_split_across_reads(self):
        self.ed.feed(b"x\r", False)
        self.ed.feed(b"\x1b", False)
        self.ed.feed(b"[", False)
        self.ed.feed(b"A", False)
        self.assertEqual(self.ed.buf, "x")

    def test_ctrl_u_and_ctrl_w(self):
        self.ed.feed(b"cast fireball", False)
        self.ed.feed(b"\x17", False)
        self.assertEqual(self.ed.buf, "cast ")
        self.ed.feed(b"\x15", False)
        self.assertEqual(self.ed.buf, "")

    def test_utf8_split_across_reads(self):
        self.ed.feed("sø".encode()[:2], False)
        self.ed.feed("sø".encode()[2:] + b"r\r", False)
        self.assertEqual(self.ed.history, ["sør"])

    def test_iac_in_input_is_doubled(self):
        self.assertEqual(tui.escape_iac(b"a\xffb"), b"a\xff\xffb")

    def test_ctrl_bracket_quits(self):
        self.ed.feed(b"abc", False)
        screen, _, quit = self.ed.feed(b"\x1d", False)
        self.assertTrue(quit)
        self.assertEqual(screen, ESC + "8" + ESC + "[J")

    def test_slash_quit_disconnects_without_sending(self):
        _, sent, quit = self.ed.feed(b"look\r/quit\r", False)
        self.assertTrue(quit)
        self.assertEqual(sent, b"look\r\n")

    def test_slash_quit_is_sent_while_hidden(self):
        _, sent, quit = self.ed.feed(b"/quit\r", True)
        self.assertFalse(quit)
        self.assertEqual(sent, b"/quit\r\n")

    def test_mud_output_moves_the_input_line(self):
        self.ed.feed(b"say hi", False)
        out = self.ed.around(b"Bob arrives.\r\n> ", False)
        self.assertEqual(out, b"\x1b8\x1b[JBob arrives.\r\n> \x1b7say hi")


class SplitTailTest(unittest.TestCase):
    def test_complete_chunk_passes_through(self):
        self.assertEqual(tui.split_tail(b"hi \x1b[31mred\x1b[0m"), (b"hi \x1b[31mred\x1b[0m", b""))

    def test_unfinished_csi_is_held(self):
        self.assertEqual(tui.split_tail(b"hi \x1b[3"), (b"hi ", b"\x1b[3"))
        self.assertEqual(tui.split_tail(b"hi \x1b"), (b"hi ", b"\x1b"))

    def test_unfinished_osc_is_held(self):
        self.assertEqual(tui.split_tail(b"x\x1b]0;tit"), (b"x", b"\x1b]0;tit"))

    def test_unfinished_utf8_is_held(self):
        data = "så".encode()
        self.assertEqual(tui.split_tail(data[:-1]), (b"s", data[1:-1]))
        self.assertEqual(tui.split_tail(data), (data, b""))


class TelnetEchoTest(unittest.TestCase):
    def test_will_echo_marks_input_hidden(self):
        class Sock:
            def sendall(self, data):
                pass
        t = tui.Telnet(Sock())
        t.feed(bytes([tui.IAC, tui.WILL, tui.ECHO]))
        self.assertTrue(t.remote.get(tui.ECHO))
        t.feed(bytes([tui.IAC, tui.WONT, tui.ECHO]))
        self.assertFalse(t.remote.get(tui.ECHO))


if __name__ == "__main__":
    unittest.main()
