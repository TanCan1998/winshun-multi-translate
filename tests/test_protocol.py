# -*- coding: utf-8 -*-
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLUGIN_DIR = os.path.join(ROOT, "plugin")


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        self.proc = subprocess.Popen(
            [sys.executable, os.path.join(PLUGIN_DIR, "main.py")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", cwd=PLUGIN_DIR, env=env,
        )

    def tearDown(self):
        if self.proc.poll() is None:
            self.proc.kill()
        try:
            self.proc.wait(timeout=5)
        except Exception:
            pass
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            try:
                stream.close()
            except Exception:
                pass

    def send(self, obj):
        self.proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def recv(self):
        line = self.proc.stdout.readline()
        if not line:
            self.proc.kill()
            try:
                stderr = self.proc.stderr.read()
            except Exception:
                stderr = ""
            self.fail("plugin closed stdout unexpectedly; stderr=" + stderr)
        return json.loads(line)

    def test_resident_round_trip_offline(self):
        self.send({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": "1", "winshun": "0.97.0", "pluginDir": PLUGIN_DIR,
                "dataDir": os.path.join(PLUGIN_DIR, "data"), "locale": "zh", "theme": "light",
                "appearance": {}, "capabilities": {},
                "settings": {"source": "auto", "target": "auto", "englishDefs": True},
            },
        })
        init = self.recv()
        self.assertEqual(init["id"], 1)
        self.assertEqual(init["result"]["protocolVersion"], "1")

        self.send({"jsonrpc": "2.0", "id": 2, "method": "query", "params": {
            "queryId": 1, "command": "tr", "trigger": "keyword", "keyword": "tf", "text": "", "raw": "tf ", "limit": 200}})
        ans = self.recv()
        self.assertEqual(ans["id"], 2)
        items = ans["result"]["items"]
        self.assertGreaterEqual(len(items), 3)
        self.assertTrue(all(item.get("valid") is False for item in items))
        self.assertTrue(any("翻译" in item["title"] for item in items))

        self.send({"jsonrpc": "2.0", "id": 3, "method": "query", "params": {
            "queryId": 2, "command": "dict", "trigger": "keyword", "keyword": "dict", "text": "", "raw": "dict ", "limit": 200}})
        ans = self.recv()
        self.assertEqual(ans["id"], 3)
        items = ans["result"]["items"]
        self.assertTrue(any("词典" in item["title"] for item in items))

        self.send({"jsonrpc": "2.0", "id": 4, "method": "query", "params": {
            "queryId": 3, "command": "tr", "trigger": "keyword", "keyword": "tf", "text": ":xx hello", "raw": "tf :xx hello", "limit": 200}})
        ans = self.recv()
        self.assertEqual(ans["id"], 4)
        self.assertIn("不认识", ans["result"]["items"][0]["title"])

        self.send({"jsonrpc": "2.0", "id": 5, "method": "query", "params": {
            "queryId": 4, "command": "dict", "trigger": "keyword", "keyword": "dict", "text": "a" * 81, "raw": "dict " + "a" * 81, "limit": 200}})
        ans = self.recv()
        self.assertEqual(ans["id"], 5)
        self.assertIn("单词或短语", ans["result"]["items"][0]["title"])

        # 设置变更通知没有回答，后面紧跟的查询仍按顺序处理
        self.send({"jsonrpc": "2.0", "method": "settingsChanged", "params": {
            "settings": {"source": "microsoft", "target": "ja", "englishDefs": False}}})
        self.send({"jsonrpc": "2.0", "id": 6, "method": "query", "params": {
            "queryId": 5, "command": "tr", "trigger": "keyword", "keyword": "tf", "text": "", "raw": "tf ", "limit": 200}})
        ans = self.recv()
        self.assertEqual(ans["id"], 6)
        self.assertTrue(ans["result"]["items"])

        self.send({"jsonrpc": "2.0", "id": 7, "method": "shutdown", "params": {}})
        bye = self.recv()
        self.assertEqual(bye["id"], 7)
        self.assertEqual(bye["result"], {})
        self.assertEqual(self.proc.wait(timeout=5), 0)


if __name__ == "__main__":
    unittest.main()
