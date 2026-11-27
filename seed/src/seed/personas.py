"""Hand-crafted demo users and their neighborhoods (PLAN.md Section 12).

Personas are kept OUT of the random graph; their edges are added afterwards from these
specs, so their neighborhoods have the same shape regardless of `--users`.

The key demo moment: every persona typing `maria` should see a DIFFERENT
"María Rodríguez" at #1. Each persona has one designated María, wired with the social
signal that should win for that viewer. The expected winners live in eval/golden.yaml.
"""

from dataclasses import dataclass, field

# Fixed companies/schools that personas and special people reference by name.
# (name, industry, home city, weight rank: lower = bigger company)
FIXED_COMPANIES: tuple[tuple[str, str, str, int], ...] = (
    ("Kodama Labs", "Software", "Heredia", 12),
    ("Pura Vida Studio", "Design", "San José", 25),
    ("Andes Analytics", "Software", "Medellín", 15),
    ("Ceiba Ventures", "Consulting", "San José", 200),
    ("Volcán Robotics", "Hardware", "Cartago", 60),
)
# (name, city)
FIXED_SCHOOLS: tuple[tuple[str, str], ...] = (
    ("Universidad Montecielo", "San José"),
    ("Instituto Tecnológico Irazú", "Cartago"),
    ("Universidad Altoverde", "Medellín"),
    ("Escuela de Diseño Brisa", "San José"),
)


@dataclass(frozen=True)
class FriendMix:
    """How many 1st-degree connections to draw from each pool."""

    company: int = 0
    school: int = 0
    city: int = 0
    random: int = 0

    @property
    def total(self) -> int:
        return self.company + self.school + self.city + self.random


@dataclass(frozen=True)
class Persona:
    handle: str
    full_name: str
    title: str
    company: str
    school: str
    city: str
    friends: FriendMix
    blurb: str  # shown in the frontend persona switcher


@dataclass(frozen=True)
class Special:
    """A named non-persona user wired into a persona's neighborhood."""

    handle: str
    full_name: str
    title: str
    company: str
    school: str
    city: str
    friend_of: tuple[str, ...] = ()  # persona handles: direct connection
    mutuals_with: dict[str, int] = field(default_factory=dict)  # persona handle -> k mutuals


PERSONAS: tuple[Persona, ...] = (
    Persona(
        "ana.backend", "Ana Castillo", "Senior Backend Engineer", "Kodama Labs",
        "Universidad Montecielo", "Heredia", FriendMix(company=25, school=15, city=12, random=8),
        "Backend engineer at Kodama Labs, Heredia. Well connected at work.",
    ),
    Persona(
        "luis.design", "Luis Araya", "Product Designer", "Pura Vida Studio",
        "Escuela de Diseño Brisa", "San José", FriendMix(company=15, school=10, city=15, random=5),
        "Designer at Pura Vida Studio, San José.",
    ),
    Persona(
        "sofia.data", "Sofía Restrepo", "Data Scientist", "Andes Analytics",
        "Universidad Altoverde", "Medellín", FriendMix(company=20, school=12, city=10, random=8),
        "Data scientist at Andes Analytics, Medellín.",
    ),
    Persona(
        "marco.founder", "Marco Villalobos", "Founder & CEO", "Ceiba Ventures",
        "Universidad Montecielo", "San José",
        FriendMix(company=10, school=150, city=840, random=800),
        "Founder of Ceiba Ventures. A hub: ~1,800 connections.",
    ),
    Persona(
        "newbie", "Nicolás Brenes", "Junior Mechatronics Engineer", "Volcán Robotics",
        "Instituto Tecnológico Irazú", "Cartago", FriendMix(),
        "Just joined. Zero connections: shows cold-start suggestions.",
    ),
)  # fmt: skip

SPECIALS: tuple[Special, ...] = (
    # ana.backend → her colleague María: 1st degree + many mutuals.
    Special(
        "maria.rodriguez.kodama", "María Rodríguez", "Backend Engineer", "Kodama Labs",
        "Universidad Montecielo", "Heredia",
        friend_of=("ana.backend",), mutuals_with={"ana.backend": 15},
    ),
    # luis.design → a designer María he isn't connected to, but shares 10 friends with.
    Special(
        "maria.rodriguez.puravida", "María Rodríguez", "Senior Product Designer",
        "Pura Vida Studio", "Escuela de Diseño Brisa", "San José",
        mutuals_with={"luis.design": 10},
    ),
    # sofia.data → a María at her company in Medellín, 12 mutuals.
    Special(
        "maria.rodriguez.andes", "María Rodríguez", "Data Analyst", "Andes Analytics",
        "Universidad Altoverde", "Medellín",
        mutuals_with={"sofia.data": 12},
    ),
    # marco.founder → one María among his ~1,800 connections.
    Special(
        "maria.rodriguez.ceiba", "María Rodríguez", "Chief Operating Officer", "Ceiba Ventures",
        "Universidad Montecielo", "San José",
        friend_of=("marco.founder",), mutuals_with={"marco.founder": 20},
    ),
    # newbie → no graph at all; this María wins on same company + same school + same city.
    Special(
        "maria.rodriguez.volcan", "María Rodríguez", "Robotics Engineer", "Volcán Robotics",
        "Instituto Tecnológico Irazú", "Cartago",
    ),
    # Text-relevance gate case: luis's well-connected friend Mario fuzzy-matches `maria`
    # but must NOT outrank an actual María just for being a 1st-degree connection.
    Special(
        "mario.quesada", "Mario Quesada", "UX Designer", "Pura Vida Studio",
        "Escuela de Diseño Brisa", "San José",
        friend_of=("luis.design",), mutuals_with={"luis.design": 15},
    ),
)  # fmt: skip

# Deliberate name collisions spread over random users (designated Marías count toward 15).
COLLISIONS: dict[str, int] = {
    "María Rodríguez": 15,
    "José Fernández": 12,
    "Daniel Mora": 10,
    "Ana Solís": 8,
}
