"""验证 JEV 可独立绕过故障系统代理，不调用真实云端。"""
import io
import os
import unittest
from unittest.mock import patch

from agent.base.jev_client import JEVClient


class JEVTransportTest(unittest.TestCase):
    def request(self):
        return JEVClient(url="https://jev.example.test", model="decision-test").request(
            state={}, questions={}, api_key="test-only")

    def test_proxy_opt_out_uses_direct_opener(self):
        with patch.dict(os.environ, {"JEV_USE_PROXY": "false"}), \
                patch("urllib.request.urlopen", return_value=io.BytesIO(b'{"answers":{}}')) as default, \
                patch("urllib.request.build_opener") as build:
            build.return_value.open.return_value = io.BytesIO(b'{"answers":{}}')
            result, error = self.request()
        self.assertEqual(error, "")
        self.assertIsNotNone(result)
        build.assert_called_once()
        self.assertEqual(build.call_args.args[0].proxies, {})
        default.assert_not_called()

    def test_default_preserves_system_proxy_path(self):
        with patch.dict(os.environ, {"JEV_USE_PROXY": "true"}), \
                patch("urllib.request.urlopen", return_value=io.BytesIO(b'{"answers":{}}')) as default, \
                patch("urllib.request.build_opener") as build:
            result, error = self.request()
        self.assertIsNotNone(result)
        self.assertEqual(error, "")
        default.assert_called_once()
        build.assert_not_called()

    def test_direct_failure_does_not_retry_via_proxy(self):
        with patch.dict(os.environ, {"JEV_USE_PROXY": "false"}), \
                patch("urllib.request.urlopen", return_value=io.BytesIO(b'{"answers":{}}')) as default, \
                patch("urllib.request.build_opener") as build:
            build.return_value.open.side_effect = TimeoutError("direct timeout")
            result, error = self.request()
        self.assertIsNone(result)
        self.assertIn("direct timeout", error)
        self.assertEqual(build.return_value.open.call_count, 1)
        default.assert_not_called()
