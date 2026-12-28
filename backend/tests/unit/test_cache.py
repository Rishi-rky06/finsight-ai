import os
import time

from finsight_mcp.documents.cache import Cache


def age(path, hours):
    t = time.time() - hours * 3600
    os.utime(path, (t, t))


def test_pdfs_older_than_24_hours_are_removed(tmp_path):
    c = Cache(tmp_path)
    old, new, text = c.put("pdf", "old", b"1"), c.put("pdf", "new", b"2"), c.put("text", "t", b"{}")
    age(old, 25)
    age(text, 25)
    assert c.get("pdf", "old") is None
    assert c.cleanup() == 1
    assert not old.exists() and new.exists() and text.exists()


def test_size_limit_removes_least_recently_used(tmp_path):
    c = Cache(tmp_path, max_bytes=250)
    paths = [c.put("pdf", str(i), b"x" * 100) for i in range(3)]
    for i, p in enumerate(paths):
        age(p, 3 - i)
    c.cleanup()
    assert [p.exists() for p in paths] == [False, True, True]
