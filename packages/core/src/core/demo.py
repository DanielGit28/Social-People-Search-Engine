"""Demo personas served by `GET /v1/demo/personas` (the "view as" switcher).

Handles must match seed.personas (a unit test checks this).
"""

PERSONAS: tuple[tuple[str, str], ...] = (
    ("ana.backend", "Backend engineer at Kodama Labs, Heredia. Well connected at work."),
    ("luis.design", "Designer at Pura Vida Studio, San José."),
    ("sofia.data", "Data scientist at Andes Analytics, Medellín."),
    ("marco.founder", "Founder of Ceiba Ventures. A hub: ~1,800 connections."),
    ("newbie", "Just joined. Zero connections: shows cold-start suggestions."),
)
