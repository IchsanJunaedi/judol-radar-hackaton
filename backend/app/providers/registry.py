"""Registry modular provider game judol & fingerprint teknisnya."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderProfile:
    slug: str
    display_name: str
    aliases: tuple[str, ...]
    search_queries: tuple[str, ...]
    asset_domains: tuple[str, ...]
    url_patterns: tuple[str, ...]
    game_titles: tuple[str, ...]


PROVIDER_REGISTRY: tuple[ProviderProfile, ...] = (
    ProviderProfile(
        slug="pragmatic_play",
        display_name="Pragmatic Play",
        aliases=("pragmatic", "pp", "pragmaticplay"),
        search_queries=(
            'inurl:register "Pragmatic Play" "bonus"',
            'inurl:daftar "Gates of Olympus"',
            '"Pragmatic Play" "bonus rollingan" daftar',
            '"Gates of Olympus" slot login',
            '"Sweet Bonanza" pragmatic daftar',
        ),
        asset_domains=(
            "pragmaticplay.net",
            "pragmaticplay.com",
            "ppgames.net",
            "prerelease-env.biz",
        ),
        url_patterns=(
            "/gs2c/",
            "gs2c/html5Game",
            "symbol=vs20olympgate",
            "symbol=vs20fruitsw",
            "pragmaticplay",
        ),
        game_titles=(
            "gates of olympus",
            "starlight princess",
            "sweet bonanza",
            "sugar rush",
            "wild west gold",
        ),
    ),
    ProviderProfile(
        slug="pg_soft",
        display_name="PG Soft",
        aliases=("pgsoft", "pg", "pocket games soft"),
        search_queries=(
            'inurl:register "PG Soft" "bonus"',
            'inurl:login "Mahjong Ways"',
            '"PG Soft" "Mahjong Ways" daftar',
            '"Mahjong Ways 2" slot login',
            '"Lucky Neko" pgsoft slot',
        ),
        asset_domains=(
            "pgsoft-games.com",
            "pg-api.com",
            "pgsoft.com",
            "pgr-games.com",
        ),
        url_patterns=(
            "/pgsoft/",
            "pgsoft-games",
            "mahjong-ways",
            "game-api/pg",
        ),
        game_titles=(
            "mahjong ways",
            "mahjong ways 2",
            "lucky neko",
            "wild bandito",
            "treasures of aztec",
        ),
    ),
    ProviderProfile(
        slug="habanero",
        display_name="Habanero",
        aliases=("habanero systems", "habanero slot"),
        search_queries=(
            '"Habanero" "Koi Gate" slot daftar',
            '"Hot Hot Fruit" habanero login',
            '"link alternatif" habanero slot',
        ),
        asset_domains=(
            "habanerosystems.com",
            "habanero88.com",
            "insvr.com",
        ),
        url_patterns=(
            "/habanero/",
            "habanerosystems",
            "sgkoigate",
        ),
        game_titles=(
            "koi gate",
            "hot hot fruit",
            "fa cai shen",
            "lantern luck",
        ),
    ),
    ProviderProfile(
        slug="playtech",
        display_name="Playtech",
        aliases=("pt", "playtech slot"),
        search_queries=(
            '"Playtech" "Age of the Gods" slot daftar',
            '"Playtech" casino online login',
            'inurl:daftar playtech slot',
        ),
        asset_domains=(
            "playtech.com",
            "ptgames.net",
            "virtuefusion.com",
        ),
        url_patterns=(
            "/playtech/",
            "playtech",
            "pt-casino",
        ),
        game_titles=(
            "age of the gods",
            "buffalo blitz",
            "great blue",
            "archers",
        ),
    ),
    ProviderProfile(
        slug="microgaming",
        display_name="Microgaming",
        aliases=("mg", "microgaming slot", "april"),
        search_queries=(
            '"Microgaming" "Mega Moolah" slot daftar',
            '"Microgaming" slot online login',
            '"Mega Moolah" link alternatif',
        ),
        asset_domains=(
            "microgaming.co.uk",
            "gameassists.co.uk",
            "mgsops.net",
        ),
        url_patterns=(
            "/microgaming/",
            "gameassists",
            "mgsops",
        ),
        game_titles=(
            "mega moolah",
            "immortal romance",
            "thunderstruck ii",
            "9 masks of fire",
        ),
    ),
)


def list_providers() -> list[ProviderProfile]:
    return list(PROVIDER_REGISTRY)


def resolve_provider(query: str | None) -> list[ProviderProfile]:
    """Cocokkan nama/alias provider; jika kosong kembalikan semua provider."""
    q = (query or "").strip().lower()
    if not q:
        return list(PROVIDER_REGISTRY)
    matched = [
        p
        for p in PROVIDER_REGISTRY
        if q == p.slug
        or q.replace(" ", "") == p.slug.replace("_", "")
        or q == p.display_name.lower()
        or q in {a.lower() for a in p.aliases}
    ]
    return matched
