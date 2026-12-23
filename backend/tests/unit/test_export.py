from app.services.export import safe_cell, to_csv


def test_formula_injection_is_neutralized_but_numbers_survive():
    for bad in ("=1+1", "+cmd|' /C calc'!A0", "-2+3", "@SUM(A1)", "\tx", "\rx", "=HYPERLINK(\"http://evil\")"):
        assert safe_cell(bad) == "'" + bad
    for ok in ("-5", "+7", "3.14", "-1e5", "plain", "", "a=b", "x-y", "0"):
        assert safe_cell(ok) == ok
    assert safe_cell(-5) == -5 and safe_cell(None) == "" and safe_cell(True) == "true" and safe_cell({"a": 1}) == '{"a": 1}'


def test_csv_has_bom_crlf_quoting_and_unicode():
    data = to_csv(["id", "=evil", "note"], [[1, "a,b", 'say "hi"\nnow'], [2, None, "héllo ☃"]])
    assert data.startswith(b"\xef\xbb\xbf")
    text = data.decode("utf-8-sig")
    assert text.split("\r\n")[0] == "id,'=evil,note"  # header cells are neutralized too
    assert '"a,b"' in text and '"say ""hi""\nnow"' in text and "héllo ☃" in text and "2,," in text
