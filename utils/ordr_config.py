# https://ordr.issou.best/docs/#/other/3    
def config(discordID: int, replayURL: str, verificationKey: str, skin: str):
    data = {
        "replayURL": replayURL,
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
        "usePreset": "true"  
    }
    return data