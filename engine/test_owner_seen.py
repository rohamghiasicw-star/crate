import hashlib, owners as O
from email.message import Message


class H:
    def __init__(self, peer, **hdr):
        self.client_address = (peer, 5555)
        self.headers = Message()
        for k, v in hdr.items():
            self.headers[k.replace("_", "-")] = v


def test_seen():
    c = "ao-k7p2x9qd"
    O.reload({"ADDIFY_OWNER_KEYS": "roham:" + hashlib.sha256(c.encode()).hexdigest()})
    O._seen_last.clear()
    rows = []
    log = lambda stage, secs, **kw: rows.append(dict(stage=stage, **kw))
    ua = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) Mobile/15E148 Addify/1.1"
    h = H("127.0.0.1", Cookie="x=1; addify_o=" + c, CF_Connecting_IP="71.12.3.4",
          Accept_Language="en-CA,en-US;q=0.9,en;q=0.8", User_Agent=ua)
    assert O.seen(h, log, now=1000) == "roham"
    assert rows == [dict(stage="owner_seen", owner="roham", ip8="71.0.0.0",
                         al="en-CA,en-US;q=0.9,en;q=0.8", ua=ua)]
    assert O.seen(h, log, now=1200) == "roham" and len(rows) == 1      # throttled
    assert O.seen(h, log, now=1300) == "roham" and len(rows) == 2      # 5 min later
    h2 = H("127.0.0.1", Cookie="addify_o=" + c, CF_Connecting_IP="99.1.2.3",
           Accept_Language="en-CA", User_Agent=ua)
    O.seen(h2, log, now=1301)
    assert len(rows) == 3 and rows[-1]["ip8"] == "99.0.0.0"            # roamed: new row at once
    for bad in (H("127.0.0.1", Cookie="addify_o=ao-00000000", CF_Connecting_IP="1.2.3.4"),
                H("127.0.0.1", CF_Connecting_IP="1.2.3.4")):
        assert O.seen(bad, log, now=5000) is None
    assert len(rows) == 3
    # a direct (non-loopback) peer cannot pick its own address
    O.seen(H("8.8.8.8", Cookie="addify_o=" + c, CF_Connecting_IP="71.1.1.1"), log, now=9000)
    assert rows[-1]["ip8"] == "8.0.0.0"
    assert O.mask_ip("2001:db8:aa::1") == "2001:db8::" and O.mask_ip("::ffff:5.6.7.8") == "5.0.0.0"
    assert O.mask_ip("junk") == "?"
    O.reload({})
    assert O.seen(h, log, now=99999) is None


if __name__ == "__main__":
    test_seen(); print("ok")
