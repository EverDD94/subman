from subman import phono


def test_seasons_keep_other_bots_as_alternatives():
    b = [{"text": "SEASON 4 (1080p x265)", "url": "https://telegram.dog/IrisFileStore60Bot?start=AAA"},
         {"text": "SEASON 4 (720p x265)", "url": "https://telegram.dog/IrisFileStore510Bot?start=BBB"},
         {"text": "SEASON 4 (480p)", "url": "https://telegram.dog/IrisFileStore510Bot?start=CCC"}]
    s = phono.seasons(b)[4]
    assert s["bot"] == "IrisFileStore60Bot"
    assert s["alts"] == [("IrisFileStore510Bot", "BBB")]
