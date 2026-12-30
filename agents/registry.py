"""Registre des agents métiers : un agent = une classe décorée avec
@register("nom"), exposant `nom` et `run(ctx)` (voir runner.py)."""

REGISTRE = {}


def register(nom):
    def deco(cls):
        cls.nom = nom
        REGISTRE[nom] = cls()
        return cls
    return deco


def agents_disponibles():
    return sorted(REGISTRE)
