from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def load_cache(cache_dir: Path) -> dict[int, dict]:
    records = {}
    cache_dir.mkdir(parents=True, exist_ok=True)
    for path in cache_dir.glob("*.json"):
        try:
            item=json.loads(path.read_text())
            records[int(item["appid"])]=item
        except (ValueError, KeyError, json.JSONDecodeError):
            continue
    return records


def _plain(value: str) -> str:
    value=re.sub(r"[®™©]", "", html.unescape(value))
    value=re.sub(r"[’']", "", value)
    value=unicodedata.normalize("NFKD",value).encode("ascii","ignore").decode()
    tokens=re.findall(r"[a-z0-9]+",value.lower())
    roman={"ii":"2","iii":"3","iv":"4","vi":"6"}
    return " ".join(roman.get(token,token) for token in tokens)


def _slug(value: str) -> str:
    return "-".join(_plain(value).split())


def _request(url: str) -> tuple[int, str]:
    request=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0 hamSteam planning-only metadata enrichment"})
    with urllib.request.urlopen(request,timeout=25) as response:
        return response.status,response.read().decode("utf-8","replace")


def _metacritic(appid: int, data: dict) -> tuple[dict | None, dict]:
    query=data.get("name",""); url=f"https://www.metacritic.com/game/{_slug(query)}/critic-reviews/?platform=pc"
    attempt={"source":"metacritic","query":query,"url":url}
    try:
        status,body=_request(url); attempt["http_status"]=status
    except (urllib.error.URLError,TimeoutError) as error:
        attempt.update({"http_status":getattr(error,"code",None),"error":str(error)})
        return None,attempt
    # The critic subpage H1 is merely "PC Critic Reviews"; the canonical game
    # title is carried in the document title.
    title_match=re.search(r'<title>\s*(.*?)\s+critic reviews\s+-\s+Metacritic\s*</title>',body,re.I|re.S)
    score_match=re.search(r'aria-label="Metascore\s+(\d{1,3})\s+out of 100"',body,re.I)
    matched=html.unescape(re.sub(r"<[^>]+>","",title_match.group(1))).strip() if title_match else ""
    attempt["matched_title"]=matched
    if not score_match or not matched:
        attempt["error"]="PC critic aggregate or matched title absent"
        return None,attempt
    expected_plain=_plain(query); matched_plain=_plain(matched)
    if expected_plain != matched_plain:
        attempt["error"]="title/edition mismatch"
        return None,attempt
    score=int(score_match.group(1))
    if not 0 <= score <= 100:
        attempt["error"]="critic score outside 0-100"
        return None,attempt
    release=(data.get("release_date") or {}).get("date","")
    years=re.findall(r"\b(19\d\d|20\d\d)\b",release)
    reason="exact normalized title and PC critic page"
    result={"appid":appid,"retrieved_at":_now(),"query":query,"matched_external_title":matched,
            "platform":"PC","release_year":int(years[-1]) if years else None,"score":score,
            "source":"metacritic","confidence":"HIGH","url_or_identifier":url,"match_reason":reason,
            "attempts":[attempt]}
    return result,attempt


def _opencritic(appid: int, data: dict) -> tuple[dict | None, dict]:
    query=data.get("name",""); key=os.environ.get("OPENCRITIC_API_KEY")
    attempt={"source":"opencritic","query":query}
    if not key:
        attempt["error"]="OPENCRITIC_API_KEY not configured"
        return None,attempt
    url="https://api.opencritic.com/api/game/search?"+urllib.parse.urlencode({"criteria":query})
    attempt["url"]=url
    request=urllib.request.Request(url,headers={"User-Agent":"hamSteam planning-only metadata enrichment",
                                               "X-RapidAPI-Key":key,"X-RapidAPI-Host":"opencritic-api.p.rapidapi.com"})
    try:
        with urllib.request.urlopen(request,timeout=25) as response:
            attempt["http_status"]=response.status; payload=json.load(response)
    except (urllib.error.URLError,TimeoutError,json.JSONDecodeError) as error:
        attempt.update({"http_status":getattr(error,"code",None),"error":str(error)})
        return None,attempt
    candidates=payload if isinstance(payload,list) else payload.get("results",[])
    exact=[x for x in candidates if _plain(str(x.get("name",x.get("title",""))))==_plain(query)]
    if len(exact)!=1:
        attempt["error"]="OpenCritic search did not return one exact title/edition match"
        return None,attempt
    item=exact[0]; score=item.get("topCriticScore",item.get("topCriticAverage"))
    if not isinstance(score,(int,float)) or not 0 <= score <= 100:
        attempt["error"]="Top Critic Average absent"
        return None,attempt
    matched=str(item.get("name",item.get("title"))); identifier=item.get("id",item.get("gameId"))
    result={"appid":appid,"retrieved_at":_now(),"query":query,"matched_external_title":matched,
            "platform":"multi-platform","release_year":None,"score":round(float(score),2),
            "source":"opencritic","confidence":"HIGH","url_or_identifier":str(identifier),
            "match_reason":"one exact normalized title/edition match; Top Critic Average",
            "attempts":[attempt]}
    return result,attempt


def _fresh(item: dict, max_age_days: int) -> bool:
    try: stamp=dt.datetime.fromisoformat(item["retrieved_at"])
    except (KeyError,ValueError): return False
    return dt.datetime.now(dt.timezone.utc)-stamp < dt.timedelta(days=max_age_days)


def fetch(appids: list[int], store: dict[int,dict], cache_dir: Path, existing: dict[int,dict],
          delay_seconds: float, max_age_days: int) -> dict[int,dict]:
    cache_dir.mkdir(parents=True,exist_ok=True)

    def needs_fetch(appid: int) -> bool:
        cached=existing.get(appid)
        return not (cached and (cached.get("score") is not None or _fresh(cached,max_age_days)))

    pending=[appid for appid in appids if needs_fetch(appid)]
    total=len(pending)
    for index,appid in enumerate(pending,1):
        data=(store.get(appid) or {}).get("data") or {}
        if not data.get("name"):
            print(f"[{index}/{total}] Skipping AppID {appid} (no Steam Store metadata cached yet)",flush=True)
            continue
        print(f"[{index}/{total}] Fetching critic score for {data['name']} ({appid})...",flush=True)
        attempts=[]; result,attempt=_metacritic(appid,data); attempts.append(attempt)
        if result is None:
            result,attempt=_opencritic(appid,data); attempts.append(attempt)
        if result is not None:
            result["attempts"]=attempts
            existing[appid]=result
            (cache_dir/f"{appid}.json").write_text(json.dumps(result,indent=2,sort_keys=True))
        elif appid not in existing or existing[appid].get("score") is None:
            failure={"appid":appid,"retrieved_at":_now(),"query":data["name"],"score":None,
                     "source":"none","confidence":"MISSING","attempts":attempts}
            existing[appid]=failure
            (cache_dir/f"{appid}.json").write_text(json.dumps(failure,indent=2,sort_keys=True))
        time.sleep(delay_seconds)
    return existing
