"""Registry provider adapters behind one interface (search / lookup / profile / capabilities / health).

Every adapter returns `model.record(...)` dicts. Filters a source cannot apply are listed in `capabilities` and are
refused (ValueError) rather than silently ignored. No adapter estimates financials, infers listing status, or stores
personal data about directors or individual owners.
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from api.pe.registry import http, model
from api.pe.registry.base import TTLCache, now_iso

_cache = TTLCache(max_items=800)
SEARCH_TTL, PROFILE_TTL = 3600, 6 * 3600


class Provider:
    id = name = docs = licence = ""
    jurisdictions: List[str] = []
    region = ""
    rate = 1.0
    search_filters: List[str] = []           # name, number, location, industry, status, form, incorporated, employees
    capabilities: Dict[str, Any] = {}
    max_page = 25
    max_offset = 1000
    limitations = ""
    # How far this source can VERIFY private status (separate from whether it can FIND companies)
    private_status = "none"
    parent_evidence = "none"

    def configured(self) -> bool:
        return True

    def setup(self) -> Optional[str]:
        return None

    def check(self, filters: Dict[str, Any]) -> None:
        # status / form defaults are applied where supported and reported as unapplied otherwise (service layer)
        used = {k for k, v in filters.items() if v not in (None, "", [], False) and k not in ("country", "include", "status", "form")}
        alias = {"incorporated_from": "incorporated", "incorporated_to": "incorporated", "employees_min": "employees",
                 "employees_max": "employees"}
        bad = sorted({alias.get(k, k) for k in used} - set(self.search_filters))
        if bad:
            raise ValueError(f"{self.name} cannot filter by: {', '.join(bad)}.")

    def search(self, filters: Dict[str, Any], start: int, size: int) -> Dict[str, Any]:
        raise NotImplementedError

    def profile(self, number: str) -> Dict[str, Any]:
        raise NotImplementedError

    def describe(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "jurisdictions": self.jurisdictions, "region": self.region,
                "docs": self.docs, "licence": self.licence, "configured": self.configured(), "setup": self.setup(),
                "search": self.capabilities.get("search", False), "lookup": self.capabilities.get("lookup", True),
                "filters": self.search_filters, "financials": self.capabilities.get("financials", "none"),
                "ownership": self.capabilities.get("ownership", "none"), "employees": self.capabilities.get("employees", "none"),
                "page_size_max": self.max_page, "offset_max": self.max_offset, "limitations": self.limitations,
                "private_status": self.private_status, "parent_evidence": self.parent_evidence}

    def page(self, items, total, start, size, retrieved, cap=None, query=None):
        capped = cap is not None and total >= cap
        return {"provider": self.id, "items": items, "total": total, "total_is_capped": capped,
                "total_label": (f"at least {total:,} (provider caps counts at {cap:,})" if capped else f"{total:,} in this source"),
                "start": start, "size": size, "has_more": start + len(items) < min(total, self.max_offset + size),
                "retrieved_at": retrieved, "query": query or {}}


def _norm_status(active: bool, ceased: bool = False, insolvent: bool = False) -> str:
    return "insolvency_or_liquidation" if insolvent else "ceased" if ceased else "active" if active else "unknown"


# ── GLEIF (worldwide LEI holders) ───────────────────────────────────────────────────────────────────────────────────
PUBLIC_FORM_WORDS = ("aktiengesellschaft", "société anonyme", "societe anonyme", "public limited", "naamloze vennootschap",
                     "allmennaksjeselskap", "julkinen osakeyhtiö", "spółka akcyjna", "akciová společnost", "sociedad anónima",
                     "società per azioni", "publikt aktiebolag", "aktieselskab", "public company")
PRIVATE_FORM_WORDS = ("mit beschränkter haftung", "société à responsabilité limitée", "societe a responsabilite limitee",
                      "société par actions simplifiée", "besloten vennootschap", "spółka z ograniczoną odpowiedzialnością",
                      "společnost s ručením omezeným", "anpartsselskab", "private limited", "private company limited",
                      "proprietary limited", "limitada", "sociedad de responsabilidad limitada", "società a responsabilità limitata",
                      "unternehmergesellschaft", "private unlimited", "osakeyhtiö", "aksjeselskap", "privat aktiebolag")


def elf_class(names: List[str]) -> str:
    low = [n.casefold() for n in names if n]
    if any(w in n for n in low for w in PUBLIC_FORM_WORDS):
        return "public_form"
    if any(w in n for n in low for w in PRIVATE_FORM_WORDS):
        return "private"
    if any(w in n for n in low for w in ("fund", "fonds", "investment company with variable", "sondervermögen")):
        return "fund"
    if any(w in n for n in low for w in ("partnership", "kommanditgesellschaft", "société en commandite")):
        return "partnership"
    return "unknown"


class Gleif(Provider):
    private_status = 'ISO 20275 legal form, classified only where the form name is unambiguously private or public; many forms (e.g. 株式会社, AB, SA in some countries) stay unknown'
    parent_evidence = 'accounting-consolidation parents in the profile (direct / ultimate), or the reported exception'
    id, name = "gleif", "GLEIF — Global LEI Index"
    docs = "https://www.gleif.org/en/lei-data/gleif-api"
    licence = "CC0 1.0 (GLEIF LEI data terms of use)"
    jurisdictions = ["*"]
    region = "Worldwide (LEI holders only)"
    rate = 1.0
    max_page, max_offset = 50, 2000
    search_filters = ["name", "number", "status", "form"]
    capabilities = {"search": True, "lookup": True, "ownership": "accounting-consolidation parents (direct / ultimate)",
                    "financials": "none", "employees": "none"}
    limitations = ("Only entities that hold an LEI (larger companies, regulated entities, funds, issuers). Legal form "
                   "is classified from the ISO 20275 form name where unambiguous; otherwise unknown.")
    BASE = "https://api.gleif.org/api/v1"

    def _elf(self, code: Optional[str]) -> Dict[str, Any]:
        if not code or code in ("8888", "9999"):
            return {"names": [], "class": "unknown"}

        def fetch():
            j = http.request(self.id, "GET", f"{self.BASE}/entity-legal-forms/{code}", rate=self.rate, not_found_ok=True)
            names = [n.get("localName") for n in ((j or {}).get("data", {}).get("attributes", {}).get("names") or [])]
            names += [n.get("transliteratedName") for n in ((j or {}).get("data", {}).get("attributes", {}).get("names") or [])]
            return {"names": [n for n in names if n], "class": elf_class(names)}
        return _cache.get_or(f"elf:{code}", 30 * 86400, fetch)

    def _rec(self, d: Dict[str, Any], retrieved: str, parent=None) -> Dict[str, Any]:
        a, e = d["attributes"], d["attributes"]["entity"]
        lei = d["id"]
        lf = e.get("legalForm") or {}
        elf = self._elf(lf.get("id"))
        form_label = lf.get("other") or (elf["names"][0] if elf["names"] else lf.get("id") or "unknown")
        form_class = elf_class([lf.get("other") or ""]) if lf.get("other") else elf["class"]
        status = _norm_status(e.get("status") == "ACTIVE", ceased=e.get("status") == "INACTIVE")
        url = f"https://search.gleif.org/#/record/{lei}"
        juris = (e.get("jurisdiction") or (e.get("legalAddress") or {}).get("country") or "XX")[:2]
        cls = model.classify(form_class, form_label, status, retrieved, self.name, url, "entity.legalForm", parent=parent,
                             status_field="entity.status")
        def addr(x, kind):
            if not x:
                return None
            return model.address(list(x.get("addressLines") or []), city=x.get("city"), postal_code=x.get("postalCode"),
                                 region=x.get("region"), country=x.get("country"), kind=kind)
        other = e.get("otherNames") or []
        return model.record(
            provider=self.id, provider_name=self.name, jurisdiction=juris, registry="gleif", authority="GLEIF (LEI)",
            number=lei, legal_name=(e.get("legalName") or {}).get("name") or lei, retrieved_at=retrieved, source_url=url,
            licence=self.licence, classification=cls, status=status,
            incorporated_on=(e.get("creationDate") or "")[:10] or None,
            names={"trading": [{"value": n.get("name"), "language": n.get("language")} for n in other if n.get("type") == "TRADING_OR_OPERATING_NAME"],
                   "former": [{"value": n.get("name"), "language": n.get("language")} for n in other if n.get("type") == "PREVIOUS_LEGAL_NAME"],
                   "transliterated": [{"value": n.get("name"), "language": n.get("language")} for n in e.get("transliteratedOtherNames") or []]},
            identifiers={"lei": lei, "local_registration_number": e.get("registeredAs"),
                         "local_registration_authority": (e.get("registeredAt") or {}).get("id")},
            addresses={"registered_office": addr(e.get("legalAddress"), "registered_office"),
                       "headquarters": addr(e.get("headquartersAddress"), "headquarters")},
            source_fields={"legalForm": lf, "elf_names": elf["names"][:3], "registration_status": (a.get("registration") or {}).get("status"),
                           "entity_category": e.get("category")})

    def search(self, filters, start=0, size=20):
        self.check(filters)
        size = max(1, min(self.max_page, size))
        params: Dict[str, Any] = {"page[size]": size, "page[number]": start // size + 1}
        if filters.get("number"):
            params["filter[lei]"] = filters["number"].strip().upper()
        elif filters.get("name"):
            params["filter[fulltext]"] = filters["name"].strip()[:160]
        else:
            raise ValueError("GLEIF search needs a name or an LEI.")
        if filters.get("country") and filters["country"] != "*":
            params["filter[entity.legalAddress.country]"] = filters["country"].upper()
        if (filters.get("status") or "active") == "active":
            params["filter[entity.status]"] = "ACTIVE"
        key = "gleif:" + json.dumps(params, sort_keys=True, ensure_ascii=False)

        def fetch():
            j = http.request(self.id, "GET", f"{self.BASE}/lei-records", rate=self.rate, params=params)
            retrieved = now_iso()
            items = [self._rec(d, retrieved) for d in j.get("data") or []]
            total = int(((j.get("meta") or {}).get("pagination") or {}).get("total") or 0)
            return self.page(items, total, start, size, retrieved, query={k: v for k, v in params.items() if not k.startswith("page")})
        return _cache.get_or(key, SEARCH_TTL, fetch)

    def profile(self, number):
        lei = number.strip().upper()

        def fetch():
            j = http.request(self.id, "GET", f"{self.BASE}/lei-records/{lei}", rate=self.rate)
            retrieved = now_iso()
            parents = {}
            for rel in ("direct-parent", "ultimate-parent"):
                p = http.request(self.id, "GET", f"{self.BASE}/lei-records/{lei}/{rel}", rate=self.rate, not_found_ok=True)
                if p and p.get("data"):
                    pe = p["data"]["attributes"]["entity"]
                    parents[rel] = {"lei": p["data"]["id"], "name": (pe.get("legalName") or {}).get("name"),
                                    "country": (pe.get("legalAddress") or {}).get("country")}
                else:
                    ex = http.request(self.id, "GET", f"{self.BASE}/lei-records/{lei}/{rel}-reporting-exception",
                                      rate=self.rate, not_found_ok=True)
                    reason = (((ex or {}).get("data") or {}).get("attributes") or {}).get("reason")
                    parents[rel] = {"exception": reason} if reason else None
            has = any(v and v.get("lei") for v in parents.values())
            parent = model.ev("has_parent" if has else "no_parent_reported",
                              ("Accounting-consolidation parent reported: " + ", ".join(f"{k} {v['name']} ({v['lei']})" for k, v in parents.items() if v and v.get("lei")))
                              if has else "No parent reported" + (f" (exception: {', '.join(sorted({v['exception'] for v in parents.values() if v and v.get('exception')}))})"
                                                                   if any(v and v.get("exception") for v in parents.values()) else ""),
                              self.name, "relationships", retrieved, f"https://search.gleif.org/#/record/{lei}",
                              parents=parents, listing_note="Parent listing status is not recorded by GLEIF")
            rec = self._rec(j["data"], retrieved, parent=parent)
            rec["ownership"] = {"parents": parents, "note": "GLEIF Level 2: accounting-consolidation parents only (not "
                                "shareholdings); reporting exceptions are as filed."}
            return rec
        return _cache.get_or(f"gleif:profile:{lei}", PROFILE_TTL, fetch)


# ── France ─────────────────────────────────────────────────────────────────────────────────────────────────────────
FR_EMPLOYEE_BANDS = {"NN": "not an employer / not stated", "00": "0", "01": "1–2", "02": "3–5", "03": "6–9", "11": "10–19",
                     "12": "20–49", "21": "50–99", "22": "100–199", "31": "200–249", "32": "250–499", "41": "500–999",
                     "42": "1,000–1,999", "51": "2,000–4,999", "52": "5,000–9,999", "53": "10,000+"}


def fr_form(code: str, individual: bool) -> str:
    c = str(code or "")
    if individual or c == "1000":
        return "person"
    if c.startswith(("54", "57")):
        return "private"                    # SARL / EURL / SAS / SASU families
    if c.startswith(("55", "56")):
        return "public_form"                # SA (société anonyme): a public form, not necessarily listed
    if c.startswith(("92", "93")):
        return "nonprofit"
    if c.startswith(("52", "53")):
        return "partnership"
    return "other"


class France(Provider):
    private_status = 'INSEE legal category code (SARL/SAS families = private; SA = public form)'
    parent_evidence = 'none'
    id, name = "fr_recherche", "Recherche d'entreprises (Sirene + RNE), France"
    docs = "https://www.data.gouv.fr/dataservices/api-recherche-dentreprises"
    licence = "French open government data (Etalab / Licence Ouverte)"
    jurisdictions, region = ["FR"], "Europe"
    rate = 3.0
    max_page, max_offset = 25, 10000
    search_filters = ["name", "number", "location", "industry", "status", "form", "employees"]
    capabilities = {"search": True, "lookup": True, "financials": "revenue and net income where filed accounts are public",
                    "employees": "INSEE employee band (with year)", "ownership": "none"}
    limitations = ("Counts above 10,000 are capped. Financial figures appear only where accounts were filed and "
                   "published; consolidation scope is not stated. Directors are not retrieved.")
    BASE = "https://recherche-entreprises.api.gouv.fr/search"

    def _rec(self, c, retrieved):
        siren = c["siren"]
        s = c.get("siege") or {}
        form = fr_form(c.get("nature_juridique"), (c.get("complements") or {}).get("est_entrepreneur_individuel"))
        status = _norm_status(c.get("etat_administratif") == "A", ceased=c.get("etat_administratif") == "C")
        url = f"https://annuaire-entreprises.data.gouv.fr/entreprise/{siren}"
        cls = model.classify(form, f"catégorie juridique {c.get('nature_juridique')}", status, retrieved, self.name, url,
                             "nature_juridique", status_field="etat_administratif")
        fin = []
        for year, v in sorted((c.get("finances") or {}).items()):
            for metric, key in (("revenue", "ca"), ("net_income", "resultat_net")):
                if (v or {}).get(key) is not None:
                    fin.append(model.financial(metric=metric, value=float(v[key]), currency="EUR", period=f"FY {year}",
                                               source=self.name, document=url, retrieved_at=retrieved,
                                               extraction="provider-structured field from published annual accounts",
                                               scope="not stated (company accounts)", basis="not stated by the source"))
        band = c.get("tranche_effectif_salarie")
        naf = c.get("activite_principale")
        return model.record(
            provider=self.id, provider_name=self.name, jurisdiction="FR", registry="fr_sirene", authority="INSEE Sirene / INPI RNE",
            number=siren, legal_name=c.get("nom_raison_sociale") or c.get("nom_complet") or siren, retrieved_at=retrieved,
            source_url=url, licence=self.licence, classification=cls, status=status, incorporated_on=c.get("date_creation"),
            ceased_on=c.get("date_fermeture"), names={"trading": [{"value": c["sigle"]}] if c.get("sigle") else []},
            identifiers={"siren": siren, "vat": c.get("tva", {}).get("tva_intra") if isinstance(c.get("tva"), dict) else None},
            addresses={"headquarters": model.address([s.get("adresse") or ""], city=s.get("libelle_commune"),
                                                     postal_code=s.get("code_postal"), region=s.get("region"), country="FR",
                                                     kind="headquarters")},
            industries=[model.industry("NAF rév.2", naf)],
            employees=None if not band else {"band": FR_EMPLOYEE_BANDS.get(band, band), "as_of": c.get("annee_tranche_effectif_salarie"),
                                             "source": self.name, "basis": "INSEE salaried-employee band"},
            financials=fin,
            source_fields={k: c.get(k) for k in ("nature_juridique", "categorie_entreprise", "etat_administratif", "nombre_etablissements_ouverts")})

    def search(self, filters, start=0, size=20):
        self.check(filters)
        size = max(1, min(self.max_page, size))
        params: Dict[str, Any] = {"per_page": size, "page": start // size + 1}
        q = (filters.get("number") or filters.get("name") or "").strip()
        if not q and not filters.get("industry"):
            raise ValueError("Give a name, SIREN or NAF code.")
        if q:
            params["q"] = q[:160]
        if filters.get("industry"):
            params["activite_principale"] = filters["industry"]
        if filters.get("location"):
            loc = filters["location"].strip()
            params["code_postal" if len(loc) == 5 and loc.isdigit() else "departement"] = loc
        if (filters.get("status") or "active") == "active":
            params["etat_administratif"] = "A"
        if (filters.get("form") or "private") == "private":
            params["nature_juridique"] = "5499,5710,5410,5485,5785"   # SARL, SAS and liberal-profession variants accepted by the API
        if filters.get("employees_min") is not None:
            params["tranche_effectif_salarie"] = ",".join(k for k, lo in (("01", 1), ("02", 3), ("03", 6), ("11", 10), ("12", 20),
                                                                           ("21", 50), ("22", 100), ("31", 200), ("32", 250),
                                                                           ("41", 500), ("42", 1000), ("51", 2000), ("52", 5000),
                                                                           ("53", 10000)) if lo >= int(filters["employees_min"]))
        key = "fr:" + json.dumps(params, sort_keys=True, ensure_ascii=False)

        def fetch():
            j = http.request(self.id, "GET", self.BASE, rate=self.rate, params=params)
            retrieved = now_iso()
            items = [self._rec(c, retrieved) for c in j.get("results") or [] if c.get("siren")]
            return self.page(items, int(j.get("total_results") or 0), start, size, retrieved, cap=10000, query=params)
        return _cache.get_or(key, SEARCH_TTL, fetch)

    def profile(self, number):
        siren = "".join(ch for ch in number if ch.isdigit())
        if len(siren) != 9:
            raise ValueError("A SIREN has 9 digits.")

        def fetch():
            j = http.request(self.id, "GET", self.BASE, rate=self.rate, params={"q": siren, "per_page": 5})
            hit = next((c for c in j.get("results") or [] if c.get("siren") == siren), None)
            if not hit:
                raise LookupError("SIREN not found.")
            return self._rec(hit, now_iso())
        return _cache.get_or(f"fr:profile:{siren}", PROFILE_TTL, fetch)


# ── Norway ─────────────────────────────────────────────────────────────────────────────────────────────────────────
NO_FORMS = {"AS": "private", "ASA": "public_form", "ENK": "person", "NUF": "branch", "ANS": "partnership", "DA": "partnership",
            "KS": "partnership", "SA": "nonprofit", "STI": "nonprofit", "FLI": "nonprofit"}


class Norway(Provider):
    private_status = 'organisation form code (AS = private; ASA = public form)'
    parent_evidence = 'group-membership flag only — parent vs subsidiary role not stated'
    id, name = "no_brreg", "Brønnøysund Register Centre — Enhetsregisteret, Norway"
    docs = "https://data.brreg.no/enhetsregisteret/api/dokumentasjon/en/index.html"
    licence = "NLOD 2.0"
    jurisdictions, region = ["NO"], "Europe"
    rate = 4.0
    max_page, max_offset = 100, 9900
    search_filters = ["name", "number", "location", "industry", "form", "incorporated", "employees"]
    capabilities = {"search": True, "lookup": True, "employees": "registered employee count (NAV Aa-register) with date",
                    "ownership": "group-membership flag only", "financials": "none (accounts register not integrated)"}
    limitations = ("Queries are capped at 10,000 entities. Location filter = 4-digit municipality number. Status is "
                   "shown per company but cannot be filtered. Sole proprietorships (ENK) are people and are excluded by default.")
    BASE = "https://data.brreg.no/enhetsregisteret/api/enheter"

    def _rec(self, c, retrieved):
        orgnr = c["organisasjonsnummer"]
        form = (c.get("organisasjonsform") or {}).get("kode")
        status = _norm_status(True, ceased=bool(c.get("slettedato")), insolvent=bool(c.get("konkurs") or c.get("underAvvikling")
                                                                                      or c.get("underTvangsavviklingEllerTvangsopplosning")))
        url = f"https://virksomhet.brreg.no/en/oppslag/enheter/{orgnr}"
        parent = model.ev("group_member", "Registered as part of a corporate group (konsern) — parent or subsidiary not stated",
                          self.name, "erIKonsern", retrieved, url) if c.get("erIKonsern") else \
            model.ev("not_in_group", "Not registered as part of a corporate group", self.name, "erIKonsern", retrieved, url)
        cls = model.classify(NO_FORMS.get(form, "other"), f"{form} — {(c.get('organisasjonsform') or {}).get('beskrivelse')}",
                             status, retrieved, self.name, url, "organisasjonsform", parent=parent, status_field="konkurs/underAvvikling")
        fa = c.get("forretningsadresse") or c.get("postadresse") or {}
        nk = c.get("naeringskode1") or {}
        return model.record(
            provider=self.id, provider_name=self.name, jurisdiction="NO", registry="no_brreg", authority="Brønnøysundregistrene",
            number=orgnr, legal_name=c.get("navn") or orgnr, retrieved_at=retrieved, source_url=url, licence=self.licence,
            classification=cls, status=status, incorporated_on=c.get("stiftelsesdato"), ceased_on=c.get("slettedato"),
            names={"former": [{"value": h.get("navn"), "until": h.get("tilDato")} for h in c.get("historiskeNavn") or []]},
            addresses={"registered_office": None,
                       "operating": [model.address(fa.get("adresse") or [], city=fa.get("poststed"), postal_code=fa.get("postnummer"),
                                                   region=fa.get("kommune"), country=fa.get("landkode"), kind="business")]},
            industries=[model.industry("SN2007", nk.get("kode"), nk.get("beskrivelse"))],
            employees=None if not c.get("harRegistrertAntallAnsatte") else {
                "count": c.get("antallAnsatte"), "as_of": c.get("registreringsdatoAntallAnsatteNAVAaregisteret"),
                "source": self.name, "basis": "employees registered in the NAV Aa-register"},
            website={"value": c["hjemmeside"], "verified": False, "label": "Website as registered (not verified)"} if c.get("hjemmeside") else None,
            source_fields={"sisteInnsendteAarsregnskap": c.get("sisteInnsendteAarsregnskap"), "kapital": c.get("kapital"),
                           "institusjonellSektorkode": c.get("institusjonellSektorkode")})

    def search(self, filters, start=0, size=20):
        self.check(filters)
        size = max(1, min(self.max_page, size))
        if filters.get("number"):
            return self._as_page(self.profile(filters["number"]), size)
        params: Dict[str, Any] = {"size": size, "page": start // size}
        if filters.get("name"):
            params["navn"] = filters["name"].strip()[:180]
        if filters.get("industry"):
            params["naeringskode"] = filters["industry"]
        if filters.get("location"):
            if not str(filters["location"]).isdigit() or len(filters["location"]) != 4:
                raise ValueError("Norway location filter is a 4-digit municipality number (kommunenummer).")
            params["kommunenummer"] = filters["location"]
        form = filters.get("form") or "private"
        params["organisasjonsform"] = "AS" if form == "private" else form if form != "any" else None
        if params["organisasjonsform"] is None:
            params.pop("organisasjonsform")
        if filters.get("incorporated_from"):
            params["fraStiftelsesdato"] = filters["incorporated_from"]
        if filters.get("incorporated_to"):
            params["tilStiftelsesdato"] = filters["incorporated_to"]
        if filters.get("employees_min") is not None:
            params["fraAntallAnsatte"] = max(5, int(filters["employees_min"])) if int(filters["employees_min"]) > 1 else int(filters["employees_min"])
        if filters.get("employees_max") is not None:
            params["tilAntallAnsatte"] = int(filters["employees_max"])
        if not any(k in params for k in ("navn", "naeringskode", "kommunenummer", "fraStiftelsesdato", "tilStiftelsesdato")):
            raise ValueError("Give a name, industry code, municipality or foundation date.")
        key = "no:" + json.dumps(params, sort_keys=True, ensure_ascii=False)

        def fetch():
            j = http.request(self.id, "GET", self.BASE, rate=self.rate, params=params)
            retrieved = now_iso()
            items = [self._rec(c, retrieved) for c in (j.get("_embedded") or {}).get("enheter") or []]
            return self.page(items, int((j.get("page") or {}).get("totalElements") or 0), start, size, retrieved, cap=10000, query=params)
        return _cache.get_or(key, SEARCH_TTL, fetch)

    def _as_page(self, rec, size):
        return self.page([rec], 1, 0, size, rec["source"]["retrieved_at"], query={"number": rec["identity"]["number"]})

    def profile(self, number):
        orgnr = "".join(ch for ch in number if ch.isdigit())
        if len(orgnr) != 9:
            raise ValueError("A Norwegian organisation number has 9 digits.")
        return _cache.get_or(f"no:profile:{orgnr}", PROFILE_TTL,
                             lambda: self._rec(http.request(self.id, "GET", f"{self.BASE}/{orgnr}", rate=self.rate), now_iso()))


# ── Finland ────────────────────────────────────────────────────────────────────────────────────────────────────────
def fi_form(desc: str) -> str:
    d = (desc or "").casefold()
    if "public limited" in d:
        return "public_form"
    if "limited company" in d or d == "osakeyhtiö":
        return "private"
    if "partnership" in d:
        return "partnership"
    if "association" in d or "foundation" in d:
        return "nonprofit"
    if "private trader" in d or "sole" in d:
        return "person"
    return "other"


class Finland(Provider):
    private_status = 'company form (OY = private limited; OYJ = public limited)'
    parent_evidence = 'none'
    id, name = "fi_prh", "PRH — Finnish Trade Register / YTJ open data"
    docs = "https://avoindata.prh.fi/en/ytj/swagger-ui"
    licence = "PRH open data (CC BY 4.0)"
    jurisdictions, region = ["FI"], "Europe"
    rate = 2.0
    max_page, max_offset = 100, 10000
    search_filters = ["name", "number", "location", "industry", "form", "incorporated"]
    capabilities = {"search": True, "lookup": True, "financials": "none", "employees": "none", "ownership": "none"}
    limitations = "Fixed page size of 100 from the source. Legal-form filter uses PRH codes (OY = private limited, OYJ = public)."
    BASE = "https://avoindata.prh.fi/opendata-ytj-api/v3/companies"

    @staticmethod
    def _current(items, key="endDate"):
        return [x for x in items or [] if not x.get(key)]

    def _rec(self, c, retrieved):
        bid = (c.get("businessId") or {}).get("value")
        names = c.get("names") or []
        cur = next((n for n in names if not n.get("endDate") and n.get("type") == "1"), None) or (names[0] if names else {})
        allf = c.get("companyForms") or []
        forms = self._current(allf) or sorted(allf, key=lambda f: f.get("endDate") or "", reverse=True)[:1]   # latest form
        en = next((d["description"] for f in forms for d in f.get("descriptions") or [] if d.get("languageCode") == "3"), "")
        sit = c.get("companySituations") or []
        status = _norm_status(c.get("status") == "2" and not c.get("endDate"), ceased=bool(c.get("endDate")), insolvent=bool(sit))
        url = f"https://tietopalvelu.ytj.fi/yritys/{bid}"
        cls = model.classify(fi_form(en), en or "unknown", status, retrieved, self.name, url, "companyForms",
                             status_field="status/companySituations")
        mbl = c.get("mainBusinessLine") or {}
        addr = next((a for a in c.get("addresses") or [] if a.get("type") == 1), (c.get("addresses") or [None])[0])
        return model.record(
            provider=self.id, provider_name=self.name, jurisdiction="FI", registry="fi_prh", authority="Finnish Patent and Registration Office",
            number=bid, legal_name=cur.get("name") or bid, retrieved_at=retrieved, source_url=url, licence=self.licence,
            classification=cls, status=status, incorporated_on=c.get("registrationDate"), ceased_on=c.get("endDate"),
            names={"former": [{"value": n.get("name"), "until": n.get("endDate")} for n in names if n.get("endDate")],
                   "trading": [{"value": n.get("name")} for n in names if not n.get("endDate") and n.get("type") in ("2", "3")]},
            identifiers={"business_id": bid},
            addresses={"registered_office": None if not addr else model.address(
                [addr.get("street"), addr.get("buildingNumber")], city=((addr.get("postOffices") or [{}])[0]).get("city"),
                postal_code=addr.get("postCode"), country="FI", kind="business")},
            industries=[model.industry("TOL 2008", mbl.get("type"), next((d["description"] for d in mbl.get("descriptions") or [] if d.get("languageCode") == "3"), None))],
            source_fields={"status": c.get("status"), "tradeRegisterStatus": c.get("tradeRegisterStatus"), "companySituations": sit})

    def search(self, filters, start=0, size=100):
        self.check(filters)
        params: Dict[str, Any] = {"page": start // 100 + 1}
        if filters.get("number"):
            params["businessId"] = filters["number"].strip()
        if filters.get("name"):
            params["name"] = filters["name"].strip()[:160]
        if filters.get("location"):
            params["location"] = filters["location"].strip()
        if filters.get("industry"):
            params["mainBusinessLine"] = filters["industry"]
        form = filters.get("form") or "private"
        if form == "private":
            params["companyForm"] = "OY"                  # osakeyhtiö (private limited); OYJ = public limited
        elif form != "any":
            params["companyForm"] = form
        if filters.get("incorporated_from"):
            params["registrationDateStart"] = filters["incorporated_from"]
        if filters.get("incorporated_to"):
            params["registrationDateEnd"] = filters["incorporated_to"]
        if not any(k in params for k in ("businessId", "name", "location", "mainBusinessLine")):
            raise ValueError("Give a name, Business ID, location or business line.")
        key = "fi:" + json.dumps(params, sort_keys=True, ensure_ascii=False)

        def fetch():
            j = http.request(self.id, "GET", self.BASE, rate=self.rate, params=params)
            retrieved = now_iso()
            items = [self._rec(c, retrieved) for c in j.get("companies") or [] if (c.get("businessId") or {}).get("value")]
            return self.page(items, int(j.get("totalResults") or 0), (params["page"] - 1) * 100, 100, retrieved, query=params)
        return _cache.get_or(key, SEARCH_TTL, fetch)

    def profile(self, number):
        def fetch():
            j = http.request(self.id, "GET", self.BASE, rate=self.rate, params={"businessId": number.strip()})
            cs = j.get("companies") or []
            if not cs:
                raise LookupError("Business ID not found.")
            return self._rec(cs[0], now_iso())
        return _cache.get_or(f"fi:profile:{number.strip()}", PROFILE_TTL, fetch)


# ── Ireland ────────────────────────────────────────────────────────────────────────────────────────────────────────
IE_PRIVATE_TYPES = ["LTD - Private Company Limited by Shares", "Private", "Private limited by shares",
                    "Single member private company limited by shares", "Private, limited by shares, licence to omit ltd",
                    "DAC - Designated Activity Company (limited by shares)",
                    "DAC-Designated Activity Company (limited by shares) (Licenced Company)"]


def ie_form(t: str) -> str:
    t = (t or "").casefold()
    if "guarantee" in t or t.startswith("clg"):
        return "nonprofit"
    if any(w in t for w in ("ucit", "investment company", "icav", "variable capital")):
        return "fund"
    if "external" in t or "foreign" in t:
        return "branch"
    if "public" in t or t.startswith("plc") or t.startswith("puc"):
        return "public_form"
    if "unlimited" in t:
        return "other"
    if "private" in t or "designated activity" in t or t.startswith("ltd"):
        return "private"
    return "unknown"


class Ireland(Provider):
    private_status = 'CRO company type (LTD / DAC = private; PLC = public)'
    parent_evidence = 'none'
    id, name = "ie_cro", "Companies Registration Office — CRO Open Data, Ireland"
    docs = "https://opendata.cro.ie/dataset/companies"
    licence = "CC BY 4.0"
    jurisdictions, region = ["IE"], "Europe"
    rate = 2.0
    max_page, max_offset = 100, 5000
    search_filters = ["name", "number", "status", "form"]
    capabilities = {"search": True, "lookup": True, "financials": "none (financial-statements dataset not integrated)",
                    "employees": "none", "ownership": "none"}
    limitations = "Full-text search over the open dataset (name and address). Dataset refresh cadence is set by CRO."
    BASE = "https://opendata.cro.ie/api/3/action/datastore_search"
    RESOURCE = "3fef41bc-b8f4-4b10-8434-ce51c29b1bba"

    def _rec(self, c, retrieved):
        num = str(c["company_num"])
        st = (c.get("company_status") or "").strip()            # the dataset stores "Normal " with a trailing space
        status = _norm_status(st == "Normal", ceased=st.startswith(("Dissolved", "Ceased", "Struck", "Deleted")),
                              insolvent=any(w in (c.get("company_status") or "") for w in ("Liquidation", "Receiver", "Examiner")))
        url = "https://core.cro.ie/"
        cls = model.classify(ie_form(c.get("company_type")), c.get("company_type") or "unknown", status, retrieved, self.name,
                             url, "company_type", status_field="company_status")
        return model.record(
            provider=self.id, provider_name=self.name, jurisdiction="IE", registry="ie_cro", authority="Companies Registration Office",
            number=num, legal_name=c.get("company_name") or num, retrieved_at=retrieved, source_url=url, licence=self.licence,
            classification=cls, status=status, incorporated_on=(c.get("company_reg_date") or "")[:10] or None,
            ceased_on=(c.get("comp_dissolved_date") or "")[:10] or None,
            addresses={"registered_office": model.address([c.get(f"company_address_{i}") for i in range(1, 5)],
                                                          postal_code=c.get("eircode"), country="IE")},
            industries=[model.industry("NACE", c.get("nace_v2_code"))],
            source_fields={k: c.get(k) for k in ("company_status", "company_type", "last_ar_date", "last_accounts_date")})

    def search(self, filters, start=0, size=25):
        self.check(filters)
        size = max(1, min(self.max_page, size))
        flt: Dict[str, Any] = {}
        params: Dict[str, Any] = {"resource_id": self.RESOURCE, "limit": size, "offset": start}
        if filters.get("number"):
            flt["company_num"] = int("".join(ch for ch in filters["number"] if ch.isdigit()) or 0)
        elif filters.get("name"):
            params["q"] = filters["name"].strip()[:160]
        else:
            raise ValueError("Give a name or company number.")
        if (filters.get("status") or "active") == "active":
            flt["company_status"] = ["Normal ", "Normal"]
        if (filters.get("form") or "private") == "private":
            flt["company_type"] = IE_PRIVATE_TYPES
        if flt:
            params["filters"] = json.dumps(flt)
        key = "ie:" + json.dumps(params, sort_keys=True, ensure_ascii=False)

        def fetch():
            j = http.request(self.id, "GET", self.BASE, rate=self.rate, params=params)
            r = j.get("result") or {}
            retrieved = now_iso()
            return self.page([self._rec(c, retrieved) for c in r.get("records") or []], int(r.get("total") or 0), start, size,
                             retrieved, query={k: v for k, v in params.items() if k != "resource_id"})
        return _cache.get_or(key, SEARCH_TTL, fetch)

    def profile(self, number):
        res = self.search({"number": number, "status": "any", "form": "any"}, 0, 1)
        if not res["items"]:
            raise LookupError("Company number not found in the CRO open dataset.")
        return res["items"][0]


# ── Czech Republic ─────────────────────────────────────────────────────────────────────────────────────────────────
CZ_FORMS = {"112": "private", "121": "public_form", "101": "person", "111": "partnership", "113": "partnership",
            "205": "other", "706": "nonprofit", "117": "nonprofit"}


class Czechia(Provider):
    private_status = 'legal form code (112 s.r.o. = private; 121 a.s. = public form)'
    parent_evidence = 'none'
    id, name = "cz_ares", "ARES — Administrative Register of Economic Subjects, Czech Republic"
    docs = "https://ares.gov.cz/stranky/vyvojar-info"
    licence = "Czech public administration open data"
    jurisdictions, region = ["CZ"], "Europe"
    rate = 2.0
    max_page, max_offset = 100, 1000
    search_filters = ["name", "number", "industry", "form"]
    capabilities = {"search": True, "lookup": True, "financials": "none", "employees": "none", "ownership": "none"}
    limitations = "Search results are capped at 1,000. Legal form 112 = s.r.o. (private limited)."
    BASE = "https://ares.gov.cz/ekonomicke-subjekty-v-be/rest/ekonomicke-subjekty"

    def _rec(self, c, retrieved):
        ico = c["ico"]
        reg = c.get("seznamRegistraci") or {}
        status = _norm_status(reg.get("stavZdrojeVr") == "AKTIVNI" or reg.get("stavZdrojeRes") == "AKTIVNI", ceased=bool(c.get("datumZaniku")))
        url = f"https://ares.gov.cz/ekonomicke-subjekty?ico={ico}"
        cls = model.classify(CZ_FORMS.get(str(c.get("pravniForma")), "other"), f"právní forma {c.get('pravniForma')}", status,
                             retrieved, self.name, url, "pravniForma", status_field="seznamRegistraci/datumZaniku")
        s = c.get("sidlo") or {}
        return model.record(
            provider=self.id, provider_name=self.name, jurisdiction="CZ", registry="cz_ares", authority="Ministry of Finance (ARES)",
            number=ico, legal_name=c.get("obchodniJmeno") or ico, retrieved_at=retrieved, source_url=url, licence=self.licence,
            classification=cls, status=status, incorporated_on=c.get("datumVzniku"), ceased_on=c.get("datumZaniku"),
            identifiers={"ico": ico, "dic": c.get("dic")},
            addresses={"registered_office": model.address([s.get("textovaAdresa")], city=s.get("nazevObce"),
                                                          postal_code=str(s.get("psc") or "") or None, region=s.get("nazevKraje"),
                                                          country=s.get("kodStatu"))},
            industries=[model.industry("CZ-NACE", x) for x in (c.get("czNace") or [])[:5]],
            source_fields={"pravniForma": c.get("pravniForma"), "registrations": reg})

    def search(self, filters, start=0, size=25):
        self.check(filters)
        size = max(1, min(self.max_page, size))
        body: Dict[str, Any] = {"pocet": size, "start": start}
        if filters.get("number"):
            body["ico"] = ["".join(ch for ch in filters["number"] if ch.isdigit()).zfill(8)]
        elif filters.get("name"):
            body["obchodniJmeno"] = filters["name"].strip()[:160]
        else:
            raise ValueError("Give a name or IČO.")
        if filters.get("industry"):
            body["czNace"] = [filters["industry"]]
        form = filters.get("form") or "private"
        if form == "private":
            body["pravniForma"] = ["112"]
        elif form != "any":
            body["pravniForma"] = [form]
        key = "cz:" + json.dumps(body, sort_keys=True, ensure_ascii=False)

        def fetch():
            j = http.request(self.id, "POST", f"{self.BASE}/vyhledat", rate=self.rate, json_body=body, read=True)
            retrieved = now_iso()
            return self.page([self._rec(c, retrieved) for c in j.get("ekonomickeSubjekty") or []], int(j.get("pocetCelkem") or 0),
                             start, size, retrieved, cap=1000, query=body)
        return _cache.get_or(key, SEARCH_TTL, fetch)

    def profile(self, number):
        ico = "".join(ch for ch in number if ch.isdigit()).zfill(8)
        return _cache.get_or(f"cz:profile:{ico}", PROFILE_TTL,
                             lambda: self._rec(http.request(self.id, "GET", f"{self.BASE}/{ico}", rate=self.rate), now_iso()))


# ── Singapore ──────────────────────────────────────────────────────────────────────────────────────────────────────
SG_FORMS = {"Sole Proprietor": "person", "Partnership": "partnership", "Limited Partnership": "partnership",
            "Limited Liability Partnership": "partnership", "Foreign Company": "branch", "Local Company": "unknown"}


class Singapore(Provider):
    private_status = 'none — "Local Company" covers private and public companies'
    parent_evidence = 'none'
    id, name = "sg_uen", "data.gov.sg — Entities with a UEN (ACRA and other agencies), Singapore"
    docs = "https://data.gov.sg/"
    licence = "Singapore Open Data Licence 1.0 (attribution required)"
    jurisdictions, region = ["SG"], "Asia-Pacific"
    rate = 0.35
    max_page, max_offset = 50, 5000
    search_filters = ["name", "number", "status", "form"]
    capabilities = {"search": True, "lookup": True, "financials": "none", "employees": "none", "ownership": "none"}
    limitations = ("No industry or incorporation-date filters in this dataset. 'Local Company' covers both private (Pte. Ltd.) "
                   "and public companies, so the legal form stays unclassified. No-key rate limit is low (about 4 requests / 10 s).")
    BASE = "https://data.gov.sg/api/action/datastore_search"
    RESOURCE = "d_3f960c10fed6145404ca7b821f263b87"

    def _rec(self, c, retrieved):
        uen = c["uen"]
        etype = c.get("entity_type_desc") or ""
        status = _norm_status(c.get("uen_status_desc") == "Registered", ceased=c.get("uen_status_desc") == "Deregistered")
        url = "https://data.gov.sg/"
        label = etype + (" — name suffix 'Pte. Ltd.' is consistent with a private company, but this source does not "
                         "classify the form" if "PTE" in (c.get("entity_name") or "").upper() and etype == "Local Company" else "")
        cls = model.classify(SG_FORMS.get(etype, "other"), label, status, retrieved, self.name, url, "entity_type_desc",
                             status_field="uen_status_desc")
        return model.record(
            provider=self.id, provider_name=self.name, jurisdiction="SG", registry="sg_uen",
            authority=c.get("issuance_agency_desc") or "ACRA", number=uen, legal_name=c.get("entity_name") or uen,
            retrieved_at=retrieved, source_url=url, licence=self.licence, classification=cls, status=status,
            incorporated_on=c.get("uen_issue_date"), identifiers={"uen": uen},
            addresses={"registered_office": model.address([c.get("reg_street_name")], postal_code=c.get("reg_postal_code"), country="SG")},
            source_fields={k: c.get(k) for k in ("entity_type_desc", "uen_status_desc", "issuance_agency_desc")})

    def search(self, filters, start=0, size=25):
        self.check(filters)
        size = max(1, min(self.max_page, size))
        params: Dict[str, Any] = {"resource_id": self.RESOURCE, "limit": size, "offset": start}
        flt: Dict[str, Any] = {}
        if filters.get("number"):
            flt["uen"] = filters["number"].strip().upper()
        elif filters.get("name"):
            params["q"] = filters["name"].strip()[:160]
        else:
            raise ValueError("Give a name or UEN.")
        if (filters.get("status") or "active") == "active":
            flt["uen_status_desc"] = "Registered"
        form = filters.get("form") or "private"
        if form in ("private", "company"):
            flt["entity_type_desc"] = "Local Company"
        if flt:
            params["filters"] = json.dumps(flt)
        key = "sg:" + json.dumps(params, sort_keys=True, ensure_ascii=False)

        def fetch():
            j = http.request(self.id, "GET", self.BASE, rate=self.rate, params=params)
            r = j.get("result") or {}
            retrieved = now_iso()
            recs = r.get("records") or []
            total = int(r.get("total") or (recs[0].get("_full_count") if recs else 0) or 0)
            return self.page([self._rec(c, retrieved) for c in recs], total, start, size, retrieved,
                             query={k: v for k, v in params.items() if k != "resource_id"})
        return _cache.get_or(key, SEARCH_TTL, fetch)

    def profile(self, number):
        res = self.search({"number": number, "status": "any", "form": "any"}, 0, 1)
        if not res["items"]:
            raise LookupError("UEN not found.")
        return res["items"][0]


# ── Canada (federal, lookup only) ──────────────────────────────────────────────────────────────────────────────────
class CanadaFederal(Provider):
    private_status = 'none — the federal record does not distinguish private from public'
    parent_evidence = 'none'
    id, name = "ca_federal", "Corporations Canada — federal corporations (lookup only)"
    docs = "https://ised-isde.canada.ca/site/corporations-canada/en"
    licence = "Open Government Licence – Canada"
    jurisdictions, region = ["CA"], "Americas"
    rate = 2.0
    search_filters = ["number"]
    capabilities = {"search": False, "lookup": True, "financials": "none", "employees": "none", "ownership": "none"}
    limitations = ("Lookup by federal corporation number only — no name search is available from this source. "
                   "Provincially incorporated companies are not covered.")
    BASE = "https://ised-isde.canada.ca/cc/lgcy/api/corporations"

    def _rec(self, c, retrieved):
        cid = str(c["corporationId"])
        names = [n.get("CorporationName") or {} for n in c.get("corporationNames") or []]
        cur = next((n for n in names if n.get("current")), names[0] if names else {})
        st = (c.get("status") or "").casefold()
        status = _norm_status(st == "active", ceased=st.startswith(("dissolved", "inactive")))
        url = f"https://ised-isde.canada.ca/cc/lgcy/fdrlCrpDtls.html?corpId={cid}"
        cls = model.classify("unknown", c.get("act") or "unknown act", status, retrieved, self.name, url, "act", status_field="status")
        return model.record(
            provider=self.id, provider_name=self.name, jurisdiction="CA", registry="ca_federal", authority="Corporations Canada (ISED)",
            number=cid, legal_name=cur.get("name") or cid, retrieved_at=retrieved, source_url=url, licence=self.licence,
            classification=cls, status=status,
            names={"former": [{"value": n.get("name"), "from": n.get("effectiveDate")} for n in names if not n.get("current")]},
            source_fields={"act": c.get("act"), "status": c.get("status")})

    def search(self, filters, start=0, size=1):
        if not filters.get("number"):
            raise ValueError("Corporations Canada supports lookup by corporation number only; name search is not available.")
        rec = self.profile(filters["number"])
        return self.page([rec], 1, 0, 1, rec["source"]["retrieved_at"], query={"number": rec["identity"]["number"]})

    def profile(self, number):
        cid = "".join(ch for ch in number if ch.isdigit())
        if not cid:
            raise ValueError("A federal corporation number is numeric.")

        def fetch():
            j = http.request(self.id, "GET", f"{self.BASE}/{cid}.json", rate=self.rate, params={"lang": "eng"})
            if not isinstance(j, list) or not j or not isinstance(j[0], dict):
                raise LookupError("Corporation number not found.")
            return self._rec(j[0], now_iso())
        return _cache.get_or(f"ca:profile:{cid}", PROFILE_TTL, fetch)


# ── United Kingdom (Companies House; key required) ─────────────────────────────────────────────────────────────────
class UnitedKingdom(Provider):
    private_status = 'Companies House company type (ltd = private; plc = public form)'
    parent_evidence = 'persons with significant control in the profile (corporate controller = parent evidence)'
    id, name = "gb_companies_house", "Companies House, United Kingdom"
    docs = "https://developer-specs.company-information.service.gov.uk/"
    licence = "Open Government Licence v3.0"
    jurisdictions, region = ["GB"], "Europe"
    max_page, max_offset = 100, 5000
    search_filters = ["name", "number", "location", "industry", "status", "form", "incorporated"]
    capabilities = {"search": True, "lookup": True, "financials": "accounts filed as documents (not extracted)",
                    "ownership": "persons with significant control (corporate controllers named; individuals not stored)",
                    "employees": "none"}
    limitations = "Needs a free API key. Rate limit 600 requests / 5 minutes."

    def configured(self):
        from api.pe.registry.companies_house import api_key
        return api_key() is not None

    def setup(self):
        from api.pe.registry.companies_house import ADAPTER
        return None if self.configured() else ADAPTER.setup()["how"]

    @staticmethod
    def _from_ch(s: Dict[str, Any], retrieved: str, profile: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        from api.pe.registry import companies_house as ch
        c = s["classification"]
        form = c["legal_type"]["value"]
        fclass = "private" if form in ch.PRIVATE_FORMS else "public_form" if form == "plc" else "partnership" if form in ("llp", "limited-partnership") else "other"
        pv = c["parent_ownership"]["value"]
        parent = None if pv == "unknown" else model.ev("has_parent" if pv == "corporate_controller" else "no_parent_reported",
                                                      c["parent_ownership"]["label"], ch.SOURCE, "persons-with-significant-control", retrieved,
                                                      c["parent_ownership"].get("url"), controllers=c["parent_ownership"].get("controllers"))
        cls = model.classify(fclass, c["legal_type"]["label"], s["status"] if s["status"] in ("active",) else
                             ("ceased" if s["status"] == "dissolved" else "insolvency_or_liquidation" if s["status"] in ("liquidation", "administration", "receivership", "insolvency-proceedings") else "unknown"),
                             retrieved, ch.SOURCE, s["source_url"], "company_type", parent=parent, status_field="company_status")
        rec = model.record(provider="gb_companies_house", provider_name="Companies House, United Kingdom", jurisdiction="GB",
                           registry="companies_house", authority="Companies House", number=s["number"], legal_name=s["name"],
                           retrieved_at=retrieved, source_url=s["source_url"], licence="Open Government Licence v3.0",
                           classification=cls, status=cls["operating_status"]["value"], incorporated_on=s.get("incorporated_on"),
                           ceased_on=s.get("ceased_on"),
                           addresses={"registered_office": model.address(s["registered_office"]["lines"], city=s["registered_office"].get("locality"), country="GB")},
                           industries=[model.industry("UK SIC 2007", x) for x in s.get("sic_codes") or []],
                           source_fields={"company_type": form, "company_status": s["status"]})
        if profile:
            rec["filings"] = profile.get("filings")
            rec["accounts"] = profile.get("accounts")
            rec["charges"] = profile.get("charges")
            ctrl = profile.get("control") or {}
            rec["ownership"] = {"controllers": [{"kind": x.get("kind"), "name": x.get("name") if "corporate" in (x.get("kind") or "") or "legal-person" in (x.get("kind") or "") else "(individual — name not stored)",
                                                 "natures_of_control": x.get("natures_of_control"), "notified_on": x.get("notified_on"), "ceased_on": x.get("ceased_on")}
                                                for x in ctrl.get("items") or []], "note": ctrl.get("note")}
        return rec

    def search(self, filters, start=0, size=20):
        from api.pe.registry import companies_house as ch
        self.check(filters)
        f = {"name": filters.get("name"), "number": filters.get("number"), "location": filters.get("location"),
             "sic": [filters["industry"]] if filters.get("industry") else [],
             "status": ["active"] if (filters.get("status") or "active") == "active" else list(ch.COMPANY_STATUSES),
             "types": ch.DEFAULT_TYPES if (filters.get("form") or "private") == "private" else [filters["form"]] if filters.get("form") not in (None, "any") else list(ch.COMPANY_TYPES),
             "incorporated_from": filters.get("incorporated_from"), "incorporated_to": filters.get("incorporated_to")}
        res = ch.ADAPTER.search(f, start, size)
        return self.page([self._from_ch(s, res["retrieved_at"]) for s in res["items"]], res["total"], start, size, res["retrieved_at"],
                         cap=None, query=res.get("query"))

    def profile(self, number):
        from api.pe.registry import companies_house as ch
        p = ch.ADAPTER.profile(number)
        return self._from_ch(p["summary"], p["retrieved_at"], p)


PROVIDERS: Dict[str, Provider] = {p.id: p for p in (Gleif(), UnitedKingdom(), Ireland(), France(), Norway(), Finland(), Czechia(),
                                                    Singapore(), CanadaFederal())}


def for_country(cc: str) -> List[Provider]:
    """National providers for a country first, then GLEIF (worldwide LEI holders)."""
    cc = cc.upper()
    national = [p for p in PROVIDERS.values() if cc in p.jurisdictions]
    return national + [PROVIDERS["gleif"]]
