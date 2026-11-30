import json
import unittest

from model_gateway import ModelGatewayError, OpenAICompatibleModelGateway, _validate_base_url


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self, limit):
        return self.payload[:limit]


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.request, self.timeout = response, error, None, None
    def open(self, request, timeout):
        self.request, self.timeout = request, timeout
        if self.error:
            raise self.error
        return self.response


def api_response(content):
    return json.dumps({"choices": [{"message": {"content": content}}]}).encode()


class ModelGatewayTests(unittest.TestCase):
    def test_posts_structured_plan_request(self):
        opener = FakeOpener(FakeResponse(api_response('{"goal":"read","steps":[]}')))
        gateway = OpenAICompatibleModelGateway(
            base_url="https://example.invalid/v1/", model="test-model",
            opener=opener, environ={"FLYBRAIN_MODEL_API_KEY": "test-secret"},
        )
        result = gateway.propose_plan("Read this page")
        self.assertEqual(result["goal"], "read")
        self.assertEqual(opener.request.full_url, "https://example.invalid/v1/chat/completions")
        self.assertEqual(opener.request.get_header("Authorization"), "Bearer test-secret")
        self.assertEqual(opener.timeout, 45)
        self.assertIn("response_format", json.loads(opener.request.data))

    def test_missing_key_is_supported_for_local_gateway(self):
        opener = FakeOpener(FakeResponse(api_response('{"goal":"x","steps":[]}')))
        gateway = OpenAICompatibleModelGateway(
            base_url="http://127.0.0.1:11434/v1", model="local",
            opener=opener, environ={},
        )
        gateway.propose_plan("x")
        self.assertIsNone(opener.request.get_header("Authorization"))

    def test_rejects_remote_plain_http(self):
        with self.assertRaises(ValueError):
            _validate_base_url("http://model.example/v1")

    def test_rejects_credentials_and_query_in_base_url(self):
        for value in ("https://user:pass@example.com/v1", "https://example.com/v1?key=x"):
            with self.assertRaises(ValueError):
                _validate_base_url(value)

    def test_rejects_non_loopback_http(self):
        with self.assertRaises(ValueError):
            _validate_base_url("http://192.0.2.1:11434/v1")

    def test_rejects_invalid_model_and_goal(self):
        opener = FakeOpener(FakeResponse(api_response('{"goal":"x","steps":[]}')))
        with self.assertRaises(ValueError):
            OpenAICompatibleModelGateway(base_url="https://example.com/v1", model="", opener=opener)
        gateway = OpenAICompatibleModelGateway(base_url="https://example.com/v1", model="m", opener=opener)
        with self.assertRaises(ValueError):
            gateway.propose_plan(" ")

    def test_rejects_invalid_json_response(self):
        opener = FakeOpener(FakeResponse(b"not-json"))
        gateway = OpenAICompatibleModelGateway(base_url="https://example.com/v1", model="m", opener=opener)
        with self.assertRaises(ModelGatewayError):
            gateway.propose_plan("x")

    def test_bounds_response_size(self):
        opener = FakeOpener(FakeResponse(b" " * (1_048_577)))
        gateway = OpenAICompatibleModelGateway(base_url="https://example.com/v1", model="m", opener=opener)
        with self.assertRaises(ModelGatewayError):
            gateway.propose_plan("x")

    def test_sanitizes_transport_errors(self):
        opener = FakeOpener(error=TimeoutError("contains-secret"))
        gateway = OpenAICompatibleModelGateway(base_url="https://example.com/v1", model="m", opener=opener)
        with self.assertRaisesRegex(ModelGatewayError, "failed or timed out") as caught:
            gateway.propose_plan("x")
        self.assertNotIn("contains-secret", str(caught.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
