from app.ingest.dedup import build_content_hash, build_url_hash


def test_build_hashes():
    assert build_url_hash("https://example.com/a") == build_url_hash("https://example.com/a")
    assert build_content_hash("a  b\n c") == build_content_hash("a b c")
