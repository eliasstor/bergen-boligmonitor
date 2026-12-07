"""Kartlegging av adresser, postnummer og stedsnavn til Bergens 8 bydeler."""

from __future__ import annotations

import re

BERGEN_DISTRICTS: list[str] = [
    "Bergenhus",
    "Årstad",
    "Fana",
    "Fyllingsdalen",
    "Laksevåg",
    "Åsane",
    "Ytrebygda",
    "Arna",
]

# Postnummerområder (første 4 siffer) til Bergens bydeler
POSTAL_PREFIX_TO_DISTRICT: dict[str, str] = {
    "5003": "Bergenhus", "5004": "Bergenhus", "5005": "Bergenhus", "5006": "Bergenhus",
    "5007": "Bergenhus", "5008": "Bergenhus", "5009": "Bergenhus", "5010": "Bergenhus",
    "5011": "Bergenhus", "5012": "Bergenhus", "5013": "Bergenhus", "5014": "Bergenhus",
    "5015": "Bergenhus", "5016": "Bergenhus", "5017": "Bergenhus", "5018": "Bergenhus",
    "5019": "Bergenhus", "5020": "Bergenhus", "5031": "Bergenhus", "5032": "Bergenhus",
    "5033": "Bergenhus", "5034": "Bergenhus", "5035": "Bergenhus", "5036": "Bergenhus",
    "5037": "Bergenhus", "5038": "Bergenhus", "5039": "Bergenhus", "5040": "Bergenhus",
    "5041": "Bergenhus", "5042": "Bergenhus", "5043": "Bergenhus", "5044": "Bergenhus",
    "5045": "Bergenhus", "5046": "Bergenhus",
    "5052": "Årstad", "5053": "Årstad", "5054": "Årstad", "5055": "Årstad",
    "5056": "Årstad", "5057": "Årstad", "5058": "Årstad", "5059": "Årstad",
    "5063": "Årstad", "5067": "Årstad", "5068": "Årstad", "5072": "Årstad",
    "5073": "Årstad", "5081": "Årstad", "5082": "Årstad", "5083": "Årstad",
    "5084": "Årstad", "5088": "Årstad", "5089": "Årstad", "5093": "Årstad",
    "5094": "Årstad", "5096": "Årstad", "5097": "Årstad", "5098": "Årstad",
    "5099": "Årstad",
    "5101": "Åsane", "5104": "Åsane", "5105": "Åsane", "5106": "Åsane",
    "5107": "Åsane", "5108": "Åsane", "5109": "Åsane", "5111": "Åsane",
    "5112": "Åsane", "5113": "Åsane", "5114": "Åsane", "5115": "Åsane",
    "5116": "Åsane", "5117": "Åsane", "5118": "Åsane", "5119": "Åsane",
    "5120": "Åsane", "5121": "Åsane", "5122": "Åsane", "5123": "Åsane",
    "5124": "Åsane", "5131": "Åsane", "5132": "Åsane", "5133": "Åsane",
    "5134": "Åsane", "5135": "Åsane", "5136": "Åsane",
    "5141": "Fyllingsdalen", "5142": "Fyllingsdalen", "5143": "Fyllingsdalen",
    "5144": "Fyllingsdalen", "5145": "Fyllingsdalen", "5146": "Fyllingsdalen",
    "5147": "Fyllingsdalen", "5148": "Fyllingsdalen", "5151": "Fyllingsdalen",
    "5152": "Fyllingsdalen", "5153": "Fyllingsdalen", "5154": "Fyllingsdalen",
    "5155": "Fyllingsdalen",
    "5160": "Laksevåg", "5161": "Laksevåg", "5162": "Laksevåg", "5163": "Laksevåg",
    "5164": "Laksevåg", "5165": "Laksevåg", "5171": "Laksevåg", "5172": "Laksevåg",
    "5173": "Laksevåg", "5174": "Laksevåg", "5177": "Laksevåg", "5178": "Laksevåg",
    "5179": "Laksevåg", "5184": "Laksevåg",
    "5221": "Fana", "5222": "Fana", "5223": "Fana", "5224": "Fana",
    "5225": "Fana", "5226": "Fana", "5227": "Fana", "5229": "Fana",
    "5231": "Fana", "5232": "Fana", "5235": "Fana", "5236": "Fana",
    "5237": "Fana", "5238": "Fana", "5239": "Fana", "5243": "Fana",
    "5244": "Fana", "5251": "Ytrebygda", "5252": "Ytrebygda", "5253": "Ytrebygda",
    "5254": "Ytrebygda", "5255": "Ytrebygda", "5256": "Ytrebygda", "5257": "Ytrebygda",
    "5258": "Ytrebygda", "5259": "Ytrebygda",
    "5260": "Arna", "5261": "Arna", "5262": "Arna", "5263": "Arna",
    "5264": "Arna", "5265": "Arna", "5267": "Arna", "5268": "Arna", "5269": "Arna",
}

# Stedsnavn og gatenavn / områder til bydel (spesifikke navn først; generisk 'sentrum' sjekkes til slutt)
KEYWORD_TO_DISTRICT: list[tuple[str, list[str]]] = [
    (
        "Arna",
        [
            "indre arna", "ytre arna", "arna", "espeland", "haukeland stasjon",
            "garnestangen", "garnes", "trellevik", "lone", "takvam", "songstad",
            "haugland", "unndal",
        ],
    ),
    (
        "Åsane",
        [
            "åsane", "asane", "eidsvåg", "eidsvag", "ulset", "nyborg", "tertnes",
            "morvik", "hylkje", "salhus", "mjølkeråen", "mjolkeraen", "flaktveit",
            "rolvsnes", "roland", "liavatnet", "toppe", "breistein", "jordal",
            "selvik", "erstad", "hordvik", "steinestø", "vollane", "myrdal",
        ],
    ),
    (
        "Ytrebygda",
        [
            "ytrebygda", "sandsli", "kokstad", "blomsterdalen", "flesland",
            "hjellestad", "milde", "søreide", "soreide", "sørås", "soras",
            "rødsdalen", "grimme", "steinsvik", "dolsvik",
            "sandsliåsen", "sandslivegen", "skage",
        ],
    ),
    (
        "Fana",
        [
            "fana", "nesttun", "paradis", "hop", "skjold", "rådal", "radal",
            "lagunen", "midttun", "ulfsmåls", "ulsmåg", "smørås", "smoras",
            "kaland", "kalandseidet", "stend", "titlestad", "nordås", "nordas",
            "kringlebotn", "sædalen", "sedalen", "birkelund", "dyngeland",
            "øyane", "fanahammeren", "krokeide", "osvegen",
        ],
    ),
    (
        "Fyllingsdalen",
        [
            "fyllingsdalen", "bønes", "bones", "oasen", "sælen", "saelen",
            "lyngbø", "varden", "krohnegården", "spelhaugen", "kanadaskogen",
            "lillehatten", "ormhaugen", "tjernet",
        ],
    ),
    (
        "Laksevåg",
        [
            "laksevåg", "laksevag", "loddefjord", "olsvik", "godvik", "mathopen",
            "haakonsvern", "kjøkkelvik", "kjokkelvik", "gravdal", "nygårdsvik",
            "alstad", "damsgård", "damsgard", "bjørndal", "hetlevik", "vadmyra",
            "alstadhaug", "lyderhorn", "melkeplassen",
        ],
    ),
    (
        "Årstad",
        [
            "årstad", "arstad", "danmarksplass", "minde", "landås", "landas",
            "solheim", "solheimsviken", "kronstad", "haukeland", "fridalen",
            "slettebakken", "fantoft", "gyldenpris", "damsgårdssundet",
            "damsgårdsveien", "michael krohns", "wergeland",
            "fjøsanger", "fjosanger", "natland", "nattland", "lappeleiren",
        ],
    ),
    (
        "Bergenhus",
        [
            "bergenhus", "bergen sentrum", "nordnes", "sandviken", "nygård", "nygard",
            "møhlenpris", "mohlenpris", "bryggen", "skuteviken", "kalfaret",
            "fjellsiden", "verftet", "vågen", "strandgaten", "skottegaten",
            "kong oscars", "marken", "klostergaten", "ladegården", "helleveien",
            "y. sandviken", "ytre sandviken", "hatleberget", "stølen", "engen",
            "byparken", "torgallmenningen", "nøstet", "nostet", "sydnes",
            "christies gate", "olav kyrres", "fosswinckels", "villaveien",
        ],
    ),
]


def _match_text(text: str) -> str | None:
    lower = text.lower()
    for match in re.findall(r"\b(5\d{3})\b", lower):
        if match in POSTAL_PREFIX_TO_DISTRICT:
            return POSTAL_PREFIX_TO_DISTRICT[match]
    for district, keywords in KEYWORD_TO_DISTRICT:
        for kw in keywords:
            if re.search(rf"(?<!\w){re.escape(kw)}(?!\w)", lower):
                return district
    if re.search(r"(?<!\w)sentrum(?!\w)", lower):
        return "Bergenhus"
    return None


def infer_district(address: str | None, title: str | None = None) -> str:
    """Utleder bydel i Bergen fra adresse (prioritert), postnummer og tittel."""
    if address:
        found = _match_text(address)
        if found:
            return found
    if title:
        found = _match_text(title)
        if found:
            return found
    return "Bergen (uspesifisert)"
