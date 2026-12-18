import pytest

from app.services.mirror import Mirror, is_safe_key


@pytest.mark.parametrize("key", ["../x", "/etc/passwd", "a/../../x", "a\\b", "dir/", "", "c:/x"])
def test_rejects_unsafe_keys(key):
    assert not is_safe_key(key)


def test_write_read_remove(tmp_path):
    mirror = Mirror(tmp_path)
    mirror.write("css/a.css", b"body{}")
    assert mirror.read_text("css/a.css") == "body{}"
    mirror.remove("css/a.css")
    assert not mirror.exists("css/a.css")
    with pytest.raises(ValueError):
        mirror.write("../escape", b"x")
