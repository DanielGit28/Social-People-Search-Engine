"""Fixed reference data. Every company and school name here is fictional."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CitySpec:
    name: str
    country: str
    lat: float
    lon: float
    weight: float
    locales: tuple[tuple[str, float], ...]  # Faker locale ("cr" = custom Costa Rica) + weight


_CR = (("cr", 1.0),)
_MX = (("es_MX", 1.0),)
_CO = (("es_CO", 1.0),)
_AR = (("es_AR", 1.0),)
_CL = (("es_CL", 1.0),)
_BR = (("pt_BR", 1.0),)
_ES = (("es_ES", 1.0),)
_PT = (("pt_PT", 1.0),)
_LATAM = (("es_MX", 0.4), ("es_CO", 0.3), ("es_AR", 0.3))
_US = (("en_US", 0.55), ("es_MX", 0.25), ("es_CO", 0.1), ("pt_BR", 0.1))

CITIES: tuple[CitySpec, ...] = (
    CitySpec("San José", "Costa Rica", 9.9281, -84.0907, 12, _CR),
    CitySpec("Heredia", "Costa Rica", 9.9986, -84.1165, 6, _CR),
    CitySpec("Alajuela", "Costa Rica", 10.0163, -84.2116, 5, _CR),
    CitySpec("Cartago", "Costa Rica", 9.8644, -83.9194, 4, _CR),
    CitySpec("Liberia", "Costa Rica", 10.6346, -85.4377, 2, _CR),
    CitySpec("Puntarenas", "Costa Rica", 9.9763, -84.8384, 1, _CR),
    CitySpec("Limón", "Costa Rica", 9.9907, -83.0360, 1, _CR),
    CitySpec("Ciudad de México", "Mexico", 19.4326, -99.1332, 8, _MX),
    CitySpec("Guadalajara", "Mexico", 20.6597, -103.3496, 3, _MX),
    CitySpec("Monterrey", "Mexico", 25.6866, -100.3161, 3, _MX),
    CitySpec("Bogotá", "Colombia", 4.7110, -74.0721, 6, _CO),
    CitySpec("Medellín", "Colombia", 6.2442, -75.5812, 5, _CO),
    CitySpec("Cali", "Colombia", 3.4516, -76.5320, 2, _CO),
    CitySpec("Lima", "Peru", -12.0464, -77.0428, 4, _LATAM),
    CitySpec("Santiago", "Chile", -33.4489, -70.6693, 4, _CL),
    CitySpec("Valparaíso", "Chile", -33.0472, -71.6127, 1, _CL),
    CitySpec("Buenos Aires", "Argentina", -34.6037, -58.3816, 5, _AR),
    CitySpec("Córdoba", "Argentina", -31.4201, -64.1888, 1, _AR),
    CitySpec("Montevideo", "Uruguay", -34.9011, -56.1645, 2, _AR),
    CitySpec("Asunción", "Paraguay", -25.2637, -57.5759, 1, _LATAM),
    CitySpec("São Paulo", "Brazil", -23.5505, -46.6333, 6, _BR),
    CitySpec("Rio de Janeiro", "Brazil", -22.9068, -43.1729, 3, _BR),
    CitySpec("Quito", "Ecuador", -0.1807, -78.4678, 2, _LATAM),
    CitySpec("La Paz", "Bolivia", -16.4897, -68.1193, 1, _LATAM),
    CitySpec("Caracas", "Venezuela", 10.4806, -66.9036, 1, _LATAM),
    CitySpec("Ciudad de Guatemala", "Guatemala", 14.6349, -90.5069, 2, _MX),
    CitySpec("San Salvador", "El Salvador", 13.6929, -89.2182, 1, _MX),
    CitySpec("Tegucigalpa", "Honduras", 14.0723, -87.1921, 1, _MX),
    CitySpec("Managua", "Nicaragua", 12.1140, -86.2362, 1, _CR),
    CitySpec("Ciudad de Panamá", "Panama", 8.9824, -79.5199, 2, _LATAM),
    CitySpec("Santo Domingo", "Dominican Republic", 18.4861, -69.9312, 2, _LATAM),
    CitySpec("San Juan", "Puerto Rico", 18.4655, -66.1057, 1, _US),
    CitySpec("Madrid", "Spain", 40.4168, -3.7038, 3, _ES),
    CitySpec("Barcelona", "Spain", 41.3874, 2.1686, 2, _ES),
    CitySpec("Lisboa", "Portugal", 38.7223, -9.1393, 1, _PT),
    CitySpec("Austin", "United States", 30.2672, -97.7431, 2, _US),
    CitySpec("Miami", "United States", 25.7617, -80.1918, 3, _US),
    CitySpec("New York", "United States", 40.7128, -74.0060, 3, _US),
    CitySpec("San Francisco", "United States", 37.7749, -122.4194, 3, _US),
    CitySpec("Toronto", "Canada", 43.6532, -79.3832, 1, _US),
)

# Common Costa Rican surnames (Faker has no es_CR locale).
CR_SURNAMES: tuple[str, ...] = (
    "Mora", "Rodríguez", "Jiménez", "Vargas", "Rojas", "González", "Hernández", "Sánchez",
    "Solís", "Araya", "Chaves", "Quesada", "Alvarado", "Arias", "Castro", "Brenes", "Fallas",
    "Montero", "Villalobos", "Calderón", "Salazar", "Cordero", "Ulate", "Campos", "Méndez",
    "Zúñiga", "Herrera", "Segura", "Madrigal", "Monge", "Vega", "Porras", "Barrantes", "Picado",
    "Murillo", "Cascante", "Umaña", "Badilla", "Esquivel", "Marín", "Valverde", "Cubero",
)  # fmt: skip

INDUSTRIES: tuple[str, ...] = (
    "Software", "Fintech", "E-commerce", "Health", "Education", "Logistics",
    "Media", "Agritech", "Tourism", "Consulting", "Hardware", "Design",
)  # fmt: skip

# Invented brand roots and suffixes; combined into ~2,000 fictional company names.
COMPANY_ROOTS: tuple[str, ...] = (
    "Kodama", "Ceiba", "Quetzal", "Tucán", "Colibrí", "Jaguar", "Arenal", "Brisa", "Coral",
    "Selva", "Nube", "Roble", "Cumbre", "Faro", "Lumen", "Nimbus", "Orquídea", "Puma", "Terra",
    "Vela", "Guayacán", "Zarpe", "Manglar", "Cacao", "Mapache", "Tortuga", "Lapa", "Yuca",
    "Pejibaye", "Guanacaste", "Cielo", "Bruma", "Ola", "Granito", "Ámbar", "Índigo", "Cobalto",
)  # fmt: skip
SYLLABLES: tuple[str, ...] = (
    "ka", "lo", "ri", "ta", "ve", "no", "zu", "mi", "sa", "do", "re", "la", "xi", "pe", "qu",
    "ba", "te", "vo", "ni", "ra", "mo", "li", "ze", "fa", "go", "ul", "an", "or", "is", "en",
)  # fmt: skip
COMPANY_SUFFIXES: tuple[str, ...] = (
    "Labs", "Studio", "Analytics", "Systems", "Digital", "Group", "Solutions", "Works", "Tech",
    "Health", "Pay", "Logistics", "Foods", "Media", "Ventures", "Robotics", "Cloud", "Data",
    "Partners", "Learning",
)  # fmt: skip

SCHOOL_ROOTS: tuple[str, ...] = (
    "Montecielo", "Altoverde", "Irazú", "Albamar", "Cordillera Sur", "Meridiano", "Horizonte Azul",
    "Piedra Clara", "Valle Alto", "Los Robles", "Aurora Austral", "Santa Brisa", "Río Claro",
    "Puerta del Sol", "Cerro Verde", "Lagos del Norte", "Nueva Esperanza", "Bahía Serena",
)  # fmt: skip
SCHOOL_TEMPLATES_ES: tuple[str, ...] = (
    "Universidad {root}",
    "Instituto Tecnológico {root}",
    "Universidad {root} de {city}",
    "Escuela Superior {root}",
)
SCHOOL_TEMPLATES_PT: tuple[str, ...] = ("Universidade {root}", "Instituto {root} de {city}")
SCHOOL_TEMPLATES_EN: tuple[str, ...] = ("{root} University", "{root} Institute of Technology")


@dataclass(frozen=True)
class RoleFamily:
    titles: tuple[str, ...]
    skills: tuple[str, ...]


ROLE_FAMILIES: dict[str, RoleFamily] = {
    "backend": RoleFamily(
        ("Backend Engineer", "Software Engineer", "Platform Engineer", "API Engineer"),
        ("Python", "Go", "Java", "Kotlin", "PostgreSQL", "Kafka", "distributed systems", "AWS"),
    ),
    "frontend": RoleFamily(
        ("Frontend Engineer", "Full Stack Developer", "Web Developer", "Mobile Engineer"),
        ("React", "TypeScript", "Next.js", "Flutter", "Swift", "Kotlin", "accessibility"),
    ),
    "data": RoleFamily(
        ("Data Scientist", "Data Engineer", "Machine Learning Engineer", "Data Analyst"),
        ("Python", "SQL", "Spark", "dbt", "PyTorch", "statistics", "LLMs", "Airflow"),
    ),
    "infra": RoleFamily(
        ("DevOps Engineer", "Site Reliability Engineer", "Cloud Engineer", "Security Engineer"),
        ("Kubernetes", "Terraform", "AWS", "observability", "Linux", "incident response"),
    ),
    "design": RoleFamily(
        ("Product Designer", "UX Designer", "UX Researcher", "Brand Designer"),
        ("Figma", "design systems", "user research", "prototyping", "illustration"),
    ),
    "product": RoleFamily(
        ("Product Manager", "Product Owner", "Program Manager"),
        ("roadmapping", "discovery", "analytics", "growth", "B2B SaaS"),
    ),
    "business": RoleFamily(
        (
            "Account Executive",
            "Marketing Manager",
            "Recruiter",
            "Financial Analyst",
            "Operations Manager",
            "Customer Success Manager",
            "Sales Development Representative",
        ),
        ("B2B sales", "partnerships", "talent acquisition", "FP&A", "content marketing", "CRM"),
    ),
    "hardware": RoleFamily(
        ("Mechatronics Engineer", "Embedded Engineer", "Electrical Engineer", "Robotics Engineer"),
        ("C++", "embedded Linux", "ROS", "PCB design", "control systems"),
    ),
}
SENIORITY: tuple[tuple[str, float], ...] = (
    ("Junior ", 0.15), ("", 0.45), ("Senior ", 0.28), ("Staff ", 0.06), ("Lead ", 0.06),
)  # fmt: skip

INDUSTRY_FAMILIES: dict[str, dict[str, float]] = {
    "Software": {"backend": 4, "frontend": 3, "data": 2, "infra": 2, "design": 1, "product": 1,
                 "business": 2},
    "Fintech": {"backend": 3, "frontend": 2, "data": 2, "infra": 1, "product": 1, "business": 3},
    "E-commerce": {"backend": 2, "frontend": 2, "data": 1, "design": 1, "product": 1,
                   "business": 4},
    "Health": {"backend": 1, "data": 2, "product": 1, "business": 4},
    "Education": {"frontend": 1, "data": 1, "design": 1, "product": 1, "business": 4},
    "Logistics": {"backend": 2, "data": 2, "infra": 1, "business": 5},
    "Media": {"frontend": 2, "design": 3, "business": 4},
    "Agritech": {"data": 2, "hardware": 2, "backend": 1, "business": 4},
    "Tourism": {"frontend": 1, "design": 1, "business": 6},
    "Consulting": {"backend": 2, "data": 2, "infra": 1, "product": 1, "business": 4},
    "Hardware": {"hardware": 5, "backend": 1, "infra": 1, "business": 2},
    "Design": {"design": 6, "frontend": 2, "product": 1, "business": 1},
}  # fmt: skip

HEADLINE_TEMPLATES: tuple[str, ...] = (
    "{title} at {company}",
    "{title} at {company} · {skill1}, {skill2}",
    "{title} | {skill1} · {skill2} · {skill3}",
    "{title} building with {skill1} and {skill2}",
    "{title} — {skill1} enthusiast",
)
BIO_TEMPLATES: tuple[str, ...] = (
    "Based in {city}. I work on {skill1} and {skill2}.",
    "{title} in {city}. Previously learned a lot about {skill1}.",
    "Curious about {skill1}, {skill2} and coffee. {city}.",
    "Helping teams at {company} with {skill1}.",
)
