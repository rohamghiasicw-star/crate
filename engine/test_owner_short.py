import hashlib, owners as O
def test_short_codes():
    c="ao-k7p2x9qd"; O.reload({"ADDIFY_OWNER_KEYS":"roham:"+hashlib.sha256(c.encode()).hexdigest()})
    assert O.name_of(c)=="roham" and O.name_of("Ao-K7P2x9qd")=="roham" and O.name_of(" ao-k7p2x9qd ")=="roham"
    assert O.looks_like_code("Ao-k7p2x9qd") and not O.looks_like_code("ao-short") and not O.looks_like_code("ao-k7p2x9qdx")
    assert O.name_of("ao-00000000") is None
    assert "addify_o=ao-k7p2x9qd;" in O.set_cookie("Ao-K7P2X9QD")
    long_="addify-owner-"+"A"*40; O.reload({"ADDIFY_OWNER_KEYS":"k:"+hashlib.sha256(long_.encode()).hexdigest()})
    assert O.name_of(long_)=="k" and O.name_of(long_.lower()) is None
if __name__=="__main__": test_short_codes(); print("ok")
