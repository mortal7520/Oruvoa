"""Surface integration tests: CLI, HTTP (:5292 + Host-403), 12-tool MCP, hooks & golden evals."""

from __future__ import annotations

import http.client
import json
import threading
import unittest

from evals.run_evals import run_all_evals
from writehub.surfaces.hooks import build_hud, run_hook
from writehub.surfaces.http_server import create_http_server
from writehub.surfaces.mcp_server import handle_jsonrpc_request
from writehub.cli import main as cli_main

STUDIO_TITLE = "<title>Oruvoa Studio</title>"


class TestSurfacesAndEvals(unittest.TestCase):
    def test_mcp_12_tools_and_resources(self) -> None:
        init = handle_jsonrpc_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        from writehub import __version__
        self.assertEqual(init["result"]["serverInfo"]["version"], __version__)
        tools = handle_jsonrpc_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
        self.assertEqual(len(tools), 12)
        res = handle_jsonrpc_request({"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": "ui://writehub/studio.html"}})
        studio = res["result"]["contents"][0]["text"]
        self.assertIn("WriteHub", studio)
        self.assertIn(STUDIO_TITLE, studio)
        call = handle_jsonrpc_request({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "wh_admin", "arguments": {"action": "profiles"}}})
        self.assertEqual(len(call["result"]["structuredContent"]["profiles"]), 12)

    def test_http_endpoints_and_host_rebind_guard(self) -> None:
        srv = create_http_server("127.0.0.1", 0, with_store=False)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
            try:
                conn.request("GET", "/health")
                r = conn.getresponse()
                data = json.loads(r.read().decode("utf-8"))
                self.assertEqual(r.status, 200)
                from writehub import __version__
                self.assertTrue(data["ok"] and data["service"] == "writehub" and data["version"] == __version__)

                conn.request("GET", "/llms.txt")
                self.assertEqual(conn.getresponse().status, 200)
                conn.request("GET", "/")
                homepage = conn.getresponse()
                self.assertEqual(homepage.status, 200)
                self.assertIn(STUDIO_TITLE.encode(), homepage.read())

                body = json.dumps({"text": "值得注意的是，系统延时降至 12ms。", "domain_id": "tech_security_report", "use_oss": False})
                conn.request("POST", "/api/lint", body=body, headers={"Content-Type": "application/json"})
                lr = json.loads(conn.getresponse().read().decode("utf-8"))
                self.assertGreaterEqual(lr["review_count"], 1)
                self.assertTrue(lr["passed"])  # soft/hard separation: review_required does not hard-fail

                body_block = json.dumps({"text": "全网最低价，史上第一！", "domain_id": "ecommerce_listing", "use_oss": False})
                conn.request("POST", "/api/lint", body=body_block, headers={"Content-Type": "application/json"})
                lrb = json.loads(conn.getresponse().read().decode("utf-8"))
                self.assertFalse(lrb["passed"])

                conn.putrequest("GET", "/api/health", skip_host=True)
                conn.putheader("Host", "attacker.invalid:5292")
                conn.endheaders()
                r_host = conn.getresponse()
                r_host.read()
                self.assertEqual(r_host.status, 403)

                # CSRF guards: cross-origin Origin, Sec-Fetch-Site, and text/plain POST must be rejected.
                for hdrs, want in (
                    ({"Content-Type": "text/plain"}, 415),
                    ({"Content-Type": "application/json", "Origin": "https://evil.example"}, 403),
                    ({"Content-Type": "application/json", "Sec-Fetch-Site": "cross-site"}, 403),
                ):
                    c2 = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
                    try:
                        c2.request("POST", "/api/lint", body='{"text":"x"}', headers=hdrs)
                        r2 = c2.getresponse()
                        r2.read()
                        self.assertEqual(r2.status, want)
                    finally:
                        c2.close()
            finally:
                conn.close()
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(timeout=2.0)

    def test_hooks_hud_cli_and_golden_evals(self) -> None:
        from writehub import __version__
        self.assertIn(f"WriteHub v{__version__}", build_hud())
        self.assertTrue(run_hook("session-start")["ok"])
        self.assertEqual(cli_main(["module", "verify"]), 0)
        ev = run_all_evals(strict=True)
        self.assertTrue(ev["passed"], ev)


if __name__ == "__main__":
    unittest.main()
