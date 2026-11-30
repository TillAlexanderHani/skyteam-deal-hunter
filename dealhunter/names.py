"""French display names for cities and airlines."""
from __future__ import annotations

CITY_FR = {
    # home / Europe
    "LON": "Londres", "LHR": "Londres", "LGW": "Londres", "LCY": "Londres", "STN": "Londres", "LTN": "Londres",
    "SEN": "Londres", "PAR": "Paris", "CDG": "Paris", "ORY": "Paris", "AMS": "Amsterdam", "BRU": "Bruxelles",
    "DUS": "Düsseldorf", "NCE": "Nice", "MRS": "Marseille", "LYS": "Lyon", "TLS": "Toulouse", "BOD": "Bordeaux",
    "BIQ": "Biarritz", "MPL": "Montpellier", "NTE": "Nantes", "AJA": "Ajaccio", "BIA": "Bastia",
    "ROM": "Rome", "FCO": "Rome", "MIL": "Milan", "MXP": "Milan", "LIN": "Milan", "BGY": "Milan",
    "VCE": "Venise", "NAP": "Naples", "FLR": "Florence", "BLQ": "Bologne", "CTA": "Catane", "PMO": "Palerme",
    "CAG": "Cagliari", "TRN": "Turin", "VRN": "Vérone", "BRI": "Bari", "MAD": "Madrid", "BCN": "Barcelone",
    "AGP": "Malaga", "PMI": "Palma de Majorque", "VLC": "Valence", "SVQ": "Séville", "BIO": "Bilbao",
    "IBZ": "Ibiza", "TFS": "Tenerife", "ALC": "Alicante", "LIS": "Lisbonne", "OPO": "Porto", "FAO": "Faro",
    "ATH": "Athènes", "JTR": "Santorin", "JMK": "Mykonos", "HER": "Héraklion", "CFU": "Corfou",
    "PRG": "Prague", "BUD": "Budapest", "WAW": "Varsovie", "KRK": "Cracovie", "VIE": "Vienne",
    "CPH": "Copenhague", "OSL": "Oslo", "STO": "Stockholm", "ARN": "Stockholm", "HEL": "Helsinki",
    "BER": "Berlin", "MUC": "Munich", "FRA": "Francfort", "HAM": "Hambourg", "GVA": "Genève", "ZRH": "Zurich",
    "BSL": "Bâle", "DUB": "Dublin", "EDI": "Édimbourg", "KEF": "Reykjavik", "IST": "Istanbul",
    "SPU": "Split", "DBV": "Dubrovnik", "ZAG": "Zagreb", "LJU": "Ljubljana", "MLA": "Malte", "OTP": "Bucarest",
    "TIA": "Tirana", "RAK": "Marrakech", "CMN": "Casablanca", "TNG": "Tanger", "TUN": "Tunis", "ALG": "Alger",
    "TLV": "Tel Aviv", "BEY": "Beyrouth", "CAI": "Le Caire", "EVN": "Erevan", "TBS": "Tbilissi",
    # long-haul
    "NYC": "New York", "JFK": "New York", "EWR": "New York", "LGA": "New York", "BOS": "Boston",
    "WAS": "Washington", "IAD": "Washington", "ATL": "Atlanta", "MIA": "Miami", "MCO": "Orlando",
    "LAX": "Los Angeles", "SFO": "San Francisco", "SEA": "Seattle", "SAN": "San Diego", "LAS": "Las Vegas",
    "DFW": "Dallas", "IAH": "Houston", "ORD": "Chicago", "DTW": "Détroit", "MSP": "Minneapolis",
    "DEN": "Denver", "PHX": "Phoenix", "SLC": "Salt Lake City", "AUS": "Austin", "PDX": "Portland",
    "YUL": "Montréal", "YQB": "Québec", "YYZ": "Toronto", "YVR": "Vancouver", "YYC": "Calgary", "YHZ": "Halifax",
    "YOW": "Ottawa", "MEX": "Mexico", "CUN": "Cancún", "MTY": "Monterrey", "HAV": "La Havane",
    "PUJ": "Punta Cana", "PTP": "Pointe-à-Pitre", "FDF": "Fort-de-France", "SXM": "Saint-Martin",
    "CAY": "Cayenne", "NAS": "Nassau", "AUA": "Aruba", "CUR": "Curaçao", "BON": "Bonaire",
    "PTY": "Panama", "SJO": "San José (Costa Rica)", "LIR": "Liberia (Costa Rica)", "BOG": "Bogota",
    "CTG": "Carthagène", "UIO": "Quito", "GYE": "Guayaquil", "LIM": "Lima", "SCL": "Santiago du Chili",
    "EZE": "Buenos Aires", "SAO": "São Paulo", "GRU": "São Paulo", "GIG": "Rio de Janeiro", "FOR": "Fortaleza",
    "SSA": "Salvador de Bahia", "PPT": "Papeete (Tahiti)", "NOU": "Nouméa", "RUN": "La Réunion",
    "MRU": "Maurice", "SEZ": "Seychelles", "TNR": "Antananarivo", "NOS": "Nosy Be", "ZNZ": "Zanzibar",
    "JRO": "Kilimandjaro", "NBO": "Nairobi", "DAR": "Dar es Salaam", "EBB": "Entebbe", "KGL": "Kigali",
    "CPT": "Le Cap", "JNB": "Johannesburg", "LAD": "Luanda", "ACC": "Accra", "LOS": "Lagos", "ABV": "Abuja",
    "ABJ": "Abidjan", "DSS": "Dakar", "BKO": "Bamako", "COO": "Cotonou", "LFW": "Lomé", "DLA": "Douala",
    "NSI": "Yaoundé", "LBV": "Libreville", "FIH": "Kinshasa", "BZV": "Brazzaville", "NDJ": "N'Djaména",
    "DXB": "Dubaï", "AUH": "Abou Dhabi", "DOH": "Doha", "MCT": "Mascate", "RUH": "Riyad", "JED": "Djeddah",
    "BAH": "Bahreïn", "KWI": "Koweït", "DEL": "Delhi", "BOM": "Bombay", "BLR": "Bangalore", "MAA": "Chennai",
    "HYD": "Hyderabad", "MLE": "Malé (Maldives)", "CMB": "Colombo", "BKK": "Bangkok", "HKT": "Phuket",
    "SIN": "Singapour", "KUL": "Kuala Lumpur", "CGK": "Jakarta", "DPS": "Bali", "MNL": "Manille",
    "SGN": "Hô Chi Minh-Ville", "HAN": "Hanoï", "HKG": "Hong Kong", "TPE": "Taipei", "PEK": "Pékin",
    "PKX": "Pékin", "PVG": "Shanghai", "CAN": "Canton", "XMN": "Xiamen", "TYO": "Tokyo", "HND": "Tokyo",
    "NRT": "Tokyo", "KIX": "Osaka", "SEL": "Séoul", "ICN": "Séoul", "SYD": "Sydney", "MEL": "Melbourne",
    "PER": "Perth",
}

AIRLINES = {
    "AF": "Air France", "KL": "KLM", "DL": "Delta", "KE": "Korean Air", "AM": "Aeroméxico",
    "AR": "Aerolíneas Argentinas", "CI": "China Airlines", "MU": "China Eastern", "GA": "Garuda",
    "KQ": "Kenya Airways", "ME": "MEA", "SK": "SAS", "SV": "Saudia", "RO": "Tarom", "VN": "Vietnam Airlines",
    "VS": "Virgin Atlantic", "UX": "Air Europa", "MF": "Xiamen Air", "EY": "Etihad", "TO": "Transavia",
    "HV": "Transavia", "A5": "HOP!", "WF": "Widerøe", "FR": "Ryanair", "U2": "easyJet", "W6": "Wizz Air",
    "BA": "British Airways", "LH": "Lufthansa", "TP": "TAP", "IB": "Iberia", "VY": "Vueling", "LS": "Jet2",
    "BT": "airBaltic", "AZ": "ITA Airways", "TK": "Turkish Airlines", "QR": "Qatar Airways", "EK": "Emirates",
}

SKYTEAM = {"AF", "KL", "DL", "KE", "AM", "AR", "CI", "MU", "GA", "KQ", "ME", "SK", "SV", "RO", "VN", "VS", "UX", "MF"}

MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
JOURS = ["lun", "mar", "mer", "jeu", "ven", "sam", "dim"]


def city(code: str, fallback: str | None = None) -> str:
    return CITY_FR.get(code) or fallback or code


def airline(code: str) -> str:
    return AIRLINES.get(code, code)


def airlines(codes) -> str:
    seen = []
    for c in codes:
        name = airline(c)
        if name not in seen:
            seen.append(name)
    return " / ".join(seen)


def day(d) -> str:
    """'ven 12 déc.'"""
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}"


def date_list(dates, limit: int = 8) -> str:
    """[2026-11-27, 2026-12-02, 2026-12-03] -> '27 nov. · 2, 3 déc.'"""
    dates = sorted(set(dates))
    shown, extra = dates[:limit], len(dates) - limit
    parts, cur_month, cur_days = [], None, []
    for d in shown:
        if (d.year, d.month) != cur_month:
            if cur_days:
                parts.append(f"{', '.join(cur_days)} {MOIS[cur_month[1] - 1]}")
            cur_month, cur_days = (d.year, d.month), []
        cur_days.append(str(d.day))
    if cur_days:
        parts.append(f"{', '.join(cur_days)} {MOIS[cur_month[1] - 1]}")
    out = " · ".join(parts)
    return out + (f" (+{extra})" if extra > 0 else "")


def n(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


def a(city_name: str) -> str:
    """'à Paris', 'à Amsterdam' — for 'jusqu'à'."""
    return f"à {city_name}"


SKYTEAM_NAMES = {"Air France", "KLM", "Delta", "Delta Air Lines", "Korean Air", "Aeromexico", "Aeroméxico",
                 "Air Europa", "SAS", "Kenya Airways", "Saudia", "Tarom", "Vietnam Airlines", "Virgin Atlantic",
                 "China Airlines", "China Eastern", "Middle East Airlines", "Garuda Indonesia", "Xiamen Air",
                 "Aerolineas Argentinas", "Aerolíneas Argentinas", "HOP!"}


def carrier_badge(airline_names: list[str]) -> tuple[str, str]:
    """('skyteam'|'lowcost', label) from airline names returned by Skiplagged."""
    names_ = [a.strip() for x in airline_names for a in x.replace("&", ",").split(",") if a.strip()]
    if names_ and all(a in SKYTEAM_NAMES for a in names_):
        main = "Air France · KLM" if all(a in ("Air France", "KLM", "HOP!") for a in names_) else "Alliance SkyTeam"
        return "skyteam", f"{main} · compte pour Flying Blue"
    if any("Transavia" in a for a in names_):
        return "lowcost", "Transavia · low-cost du groupe Air France-KLM"
    label = ", ".join(dict.fromkeys(names_)) or "compagnie à bas prix"
    return "lowcost", f"{label} · low-cost, sans miles"


AIRLINE_CODES = {"easyJet": "U2", "Ryanair": "FR", "Volotea": "V7", "Vueling": "VY", "Transavia": "TO",
                 "Transavia France": "TO", "Air France": "AF", "KLM": "KL", "HOP!": "AF", "Iberia": "IB",
                 "TAP Air Portugal": "TP", "TAP": "TP", "Wizz Air": "W6", "Aer Lingus": "EI", "Air Europa": "UX",
                 "British Airways": "BA", "Lufthansa": "LH", "Binter": "NT", "Brussels Airlines": "SN",
                 "Air Arabia Maroc": "3O", "Royal Air Maroc": "AT"}


def airline_codes(airline_names: list[str]) -> list[str]:
    out = []
    for x in airline_names:
        for a in x.replace("&", ",").split(","):
            c = AIRLINE_CODES.get(a.strip())
            if c and c not in out:
                out.append(c)
    return out


def airline_label(airline_names: list[str]) -> str:
    """'easyJet', 'Air France / KLM'… (unique names, in order)."""
    out = []
    for x in airline_names:
        for a in x.replace("&", ",").split(","):
            a = a.strip()
            if a and a not in out:
                out.append(a)
    return " / ".join(out)
