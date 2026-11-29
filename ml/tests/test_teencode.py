from aspectra_ml.preprocess.teencode import TeencodeDictionary


def test_packaged_v1_has_43_entries():
    d = TeencodeDictionary.packaged("v1")
    assert d.version == "v1" and len(d.entries) == 43


def test_expand_matches_research_example():
    # Same example as docs/research/do_tham_so/teencode.py
    d = TeencodeDictionary.packaged("v1")
    assert d.expand("đt ms mua đc 5 ngày mà ko lên wf, pin k trâu như mk nghĩ, giá 500k") == (
        "điện thoại mới mua được 5 ngày mà không lên wifi, pin không trâu như mình nghĩ, giá 500k"
    )


def test_expand_whole_tokens_only_and_case_insensitive():
    d = TeencodeDictionary.packaged("v1")
    assert d.expand("Ko thích") == "không thích"
    assert d.expand("kho 4tr") == "kho 4tr"  # "kh" inside "kho" and "4tr" untouched
