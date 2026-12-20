import sys
import unittest
from unittest import mock

sys.path.insert(0, __import__("os").environ.get("YTM_DIR", str(__import__("pathlib").Path(__file__).resolve().parent.parent)))
import web  # noqa: E402


class TestProxyMultiParams(unittest.TestCase):
    def test_songid_repetido_llega_entero(self):
        resp = mock.Mock(status_code=200, headers={"content-type": "application/json"}, content=b"{}")
        with mock.patch.object(web.requests, "request", return_value=resp) as req:
            c = web.app.test_client()
            c.get("/rest/createPlaylist.view?name=x&songId=a&songId=b&songId=c")
        params = req.call_args.kwargs["params"]
        self.assertEqual([v for k, v in params if k == "songId"], ["a", "b", "c"])


if __name__ == "__main__":
    unittest.main()
