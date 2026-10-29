"""Quick edits to a few config.yaml fields. Values are replaced in place in the
text instead of parsing and re-dumping the YAML, so comments and layout survive.
"""

import re


def _patch_scalar(text, key, value, quoted):
    rendered = ('"%s"' % str(value).replace('"', '\\"')) if quoted else (
        "true" if value is True else "false" if value is False else str(value)
    )
    pattern = re.compile(r'^(\s*%s:\s*)(?:"[^"]*"|\'[^\']*\'|[^\s#]+)' % re.escape(key), re.MULTILINE)
    new_text, n = pattern.subn(lambda m: m.group(1) + rendered, text, count=1)
    if n == 0:
        raise RuntimeError("Key '%s' not found in config.yaml" % key)
    return new_text


def save_quick_config(path, ssid, password, browser_type, incognito, prefer_lan_default):
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    text = _patch_scalar(text, "ssid", ssid, quoted=True)
    text = _patch_scalar(text, "password", password, quoted=True)
    text = _patch_scalar(text, "type", browser_type, quoted=True)
    text = _patch_scalar(text, "incognito", incognito, quoted=False)
    text = _patch_scalar(text, "prefer_lan_default", prefer_lan_default, quoted=False)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
