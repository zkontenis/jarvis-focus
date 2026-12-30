import unittest, tempfile, os
from pathlib import Path
import app
from unittest.mock import patch, MagicMock
from types import SimpleNamespace
class TestAgent(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory(); self.old=app.DB; app.DB=Path(self.t.name)/"test.db"
    def tearDown(self): app.DB=self.old; self.t.cleanup()
    def test_scoring(self):
        x=app.assess("demo/repo",{"number":1,"title":"$100 Python bounty","body":"acceptance criteria","assignees":[]},["python"])
        self.assertEqual(x["funding"],"UNVERIFIED"); self.assertEqual(x["reward_mention"],"100"); self.assertTrue(x["scope_clear"])
    def test_assigned(self):
        a={"number":2,"title":"Python","body":"test case","assignees":[]}
        x=app.assess("a/b",a,["python"]); a["assignees"]=[{}]; y=app.assess("a/b",a,["python"])
        self.assertGreater(x["score"],y["score"])
    def test_demo(self):
        x=app.scan([],["python","javascript"],"demo")
        self.assertEqual(len(x),3); self.assertEqual(app.last()["mode"],"demo"); self.assertEqual(x[0]["score"],max(t["score"] for t in x))
    def test_repo_validation(self):
        with self.assertRaises(ValueError): app.fetch("https://example.invalid","../a/b")
    def test_private_repo_blocked(self):
        response=MagicMock()
        response.__enter__.return_value.read.return_value=b'{"private":true,"visibility":"private"}'
        with patch("app.urllib.request.build_opener") as opener:
            opener.return_value.open.return_value=response
            with self.assertRaisesRegex(RuntimeError,"Only public"):
                app.fetch("https://example.invalid","test/private")
            self.assertEqual(opener.return_value.open.call_count,1)
    def test_wrong_connector_upstream(self):
        output='{"match":"connected","connector":{"base_api_url":"https://example.invalid","gateway_base_url":"https://gateway.invalid"}}'
        with patch("app.subprocess.run",return_value=SimpleNamespace(stdout=output)):
            with self.assertRaisesRegex(RuntimeError,"Unexpected connector upstream"): app.connector()
    def test_discover_public_only(self):
        issue={"repository_url":"https://api.github.com/repos/example/public","number":8,"state":"open","title":"$50 bounty","body":"test case","author_association":"OWNER","comments":3}
        private=dict(issue,repository_url="https://api.github.com/repos/example/private",number=9)
        malicious=dict(issue,repository_url="https://example.invalid/repos/example/public",number=10)
        with patch("app.get_json",side_effect=lambda base,path: {"items":[issue,private,malicious]} if path.startswith("/search/") else {"private":path.endswith("/private"),"visibility":"private" if path.endswith("/private") else "public"}):
            result=app.discover("https://gateway.invalid",["python"],10)
        self.assertEqual(len(result),1)
        self.assertTrue(result[0]["sponsor_signal"])
        self.assertFalse(result[0]["payment_verified"])
        self.assertEqual(result[0]["funding"],"UNVERIFIED")
    def test_untrusted_repository_url(self):
        self.assertIsNone(app.search_repo({"repository_url":"https://api.github.com.evil.invalid/repos/a/b"}))
    def test_reward_currency_and_suffix(self):
        self.assertEqual(app.reward_amount("[Bounty $3k] Research",""),"3000")
        self.assertIsNone(app.reward_amount("[BOUNTY: 15 RTC] SDK tests","Price is $0.15"))
        self.assertIsNone(app.reward_amount("Fix issue","Example costs $150"))
        self.assertEqual(app.reward_amount("Fix issue","Reward: $120"),"120")
if __name__=="__main__": unittest.main()
