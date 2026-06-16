from __future__ import annotations

from typing import Any

SPAIN_SQUAD_SOURCE = (
    "https://www.transfermarkt.com/spanien/kader/verein/3375/saison_id/2026"
)


def player(
    name: str,
    shirt_number: int,
    position: str,
    market_value: float,
    projected_xi_probability: float,
) -> dict[str, Any]:
    return {
        "name": name,
        "shirt_number": shirt_number,
        "position": position,
        "market_value": market_value,
        "currency": "EUR",
        "source": SPAIN_SQUAD_SOURCE,
        "projected_xi_probability": projected_xi_probability,
        "availability_status": "available",
    }


OFFICIAL_WORLD_CUP_SQUADS: dict[str, list[dict[str, Any]]] = {
    "Spain": [
        player("Joan Garcia", 13, "GK", 45_000_000, 0.35),
        player("David Raya", 1, "GK", 30_000_000, 0.78),
        player("Unai Simon", 23, "GK", 22_000_000, 0.55),
        player("Pau Cubarsi", 22, "CB", 80_000_000, 0.86),
        player("Eric Garcia", 4, "CB", 40_000_000, 0.66),
        player("Marc Pubill", 2, "CB", 35_000_000, 0.48),
        player("Aymeric Laporte", 14, "CB", 8_000_000, 0.58),
        player("Marc Cucurella", 24, "FB", 50_000_000, 0.82),
        player("Alejandro Grimaldo", 3, "FB", 20_000_000, 0.46),
        player("Pedro Porro", 12, "FB", 35_000_000, 0.62),
        player("Marcos Llorente", 5, "FB", 20_000_000, 0.44),
        player("Martin Zubimendi", 18, "DM", 75_000_000, 0.72),
        player("Rodri", 16, "DM", 50_000_000, 0.9),
        player("Pedri", 20, "CM", 150_000_000, 0.9),
        player("Fabian Ruiz", 8, "CM", 30_000_000, 0.64),
        player("Gavi", 9, "CM", 30_000_000, 0.58),
        player("Mikel Merino", 6, "CM", 25_000_000, 0.5),
        player("Dani Olmo", 10, "AM", 60_000_000, 0.76),
        player("Alex Baena", 15, "Winger", 40_000_000, 0.54),
        player("Nico Williams", 17, "Winger", 40_000_000, 0.86),
        player("Victor Munoz", 25, "Winger", 30_000_000, 0.34),
        player("Lamine Yamal", 19, "Winger", 200_000_000, 0.82),
        player("Yeremy Pino", 11, "Winger", 30_000_000, 0.42),
        player("Ferran Torres", 7, "ST", 50_000_000, 0.7),
        player("Mikel Oyarzabal", 21, "ST", 25_000_000, 0.5),
        player("Borja Iglesias", 26, "ST", 2_800_000, 0.2),
    ],
}
