from feedsense import traceability as tr


def test_code_roundtrip_and_tamper():
    bid = tr.new_batch_id()
    code = tr.make_code(bid, "s1")
    assert tr.parse_code(code, "s1") == bid
    assert tr.parse_code(code, "other-secret") is None
    assert tr.parse_code(code[:-1] + ("a" if code[-1] != "a" else "b"), "s1") is None
    assert tr.parse_code("garbage", "s1") is None and tr.parse_code(bid + ".", "s1") is None


def test_ids_are_unique():
    assert len({tr.new_batch_id() for _ in range(500)}) == 500


def test_qr_formats():
    assert tr.qr_bytes("http://x/v/abc", "png")[:4] == b"\x89PNG"
    assert b"<svg" in tr.qr_bytes("http://x/v/abc", "svg")
