import os
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_workspace as ws

class WorkspaceBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)/"CloudDeskWorkspace"
    def tearDown(self): self.tmp.cleanup()
    def test_create_and_read_utf8_text(self):
        message=ws.write_workspace_file("demo/src/main.py","print('bonjour')\n",self.root)
        self.assertIn("No program was executed",message)
        self.assertEqual(ws.read_workspace_file("demo/src/main.py",self.root),"print('bonjour')\n")
    def test_reject_absolute_and_parent_paths(self):
        for path in ("/etc/passwd","../outside","demo/../../x","a//b"):
            with self.subTest(path=path),self.assertRaises(ws.WorkspaceError): ws.safe_workspace_path(path,self.root)
    def test_reject_hidden_and_environment_files(self):
        for path in (".env","demo/.ssh/key",".git/config"):
            with self.subTest(path=path),self.assertRaises(ws.WorkspaceError): ws.safe_workspace_path(path,self.root)
    def test_reject_symlink_escape(self):
        self.root.mkdir(parents=True)
        outside=Path(self.tmp.name)/"outside"
        outside.mkdir()
        (self.root/"out").symlink_to(outside,target_is_directory=True)
        with self.assertRaises(ws.WorkspaceError): ws.safe_workspace_path("out/secret.txt",self.root)
    def test_listing_skips_hidden_and_symlinks(self):
        ws.write_workspace_file("ok.txt","safe",self.root)
        (self.root/".secret").write_text("private")
        outside=Path(self.tmp.name)/"outside.txt"
        outside.write_text("private")
        (self.root/"link.txt").symlink_to(outside)
        paths=[x["path"] for x in ws.list_workspace(self.root)]
        self.assertIn("ok.txt",paths)
        self.assertNotIn(".secret",paths)
        self.assertNotIn("link.txt",paths)
    def test_read_rejects_hardlinks_and_binary(self):
        ws.write_workspace_file("one.txt","one",self.root)
        os.link(self.root/"one.txt",self.root/"two.txt")
        with self.assertRaises(ws.WorkspaceError): ws.read_workspace_file("two.txt",self.root)
        ws.write_workspace_file("binary.txt","\u0000\ufffd",self.root)
        # NUL bytes are valid UTF-8, but content remains text; invalid UTF-8 is rejected.
        (self.root/"bad.txt").write_bytes(b"\xff")
        with self.assertRaises(ws.WorkspaceError): ws.read_workspace_file("bad.txt",self.root)
    def test_enforce_size_limit(self):
        with self.assertRaises(ws.WorkspaceError): ws.write_workspace_file("big.txt","x"*(ws.MAX_TEXT_BYTES+1),self.root)
    def test_mcp_server_is_stdio_only_and_no_shell(self):
        source=(Path(__file__).resolve().parents[1]/"config/includes.chroot/usr/local/lib/clouddesk/clouddesk_mcp_stdio.py").read_text()
        self.assertIn("mcp.run()",source)
        self.assertNotIn('transport="streamable-http"',source)
        self.assertNotIn("subprocess",source)
        self.assertIn("workspace_write_file",source)

if __name__=="__main__": unittest.main()
