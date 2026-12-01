# https://ordr.issou.best/docs/#/other/3
def config(discordID: int, replayURL: str | None, verificationKey: str,
           skin: str) -> dict[str, str]:
    """Render settings for o!rdr. Pass replayURL=None when the replay file
    is uploaded as ``replayFile`` instead."""
    data = {
        "verificationKey": verificationKey,
        "discordUserId": f"{discordID}",
        "skin": skin,
        "resolution": "1280x720",
        "visibility": "PUBLIC",
        "useSkinCursor": "true",
        "useSkinColors": "true",
        "useSkinHitsounds": "true",
        "showDanserLogo": "false",
        "showScoreboard": "false",
        "showHitCounter": "true",
        "introBGDim": "85",
        "inGameBGDim": "85",
        "breakBGDim": "85",
        "usePreset": "true",
    }
    if replayURL:
        data["replayURL"] = replayURL
    return data
