# Generated for lot viticulteur : nouvelle activité VITICULTEUR et
# spécialités viticoles (ROUGE, BLANC, ROSE, EFFERVESCENT, RAISINS).
# Aucune opération sur la base : les champs sont des CharField, seules
# les listes de choix évoluent (état Django réaligné sur models.py).

from django.db import migrations, models


ACTIVITES = [
    ('MARAICHER', 'Maraîcher·ère'),
    ('ARBORICULTEUR', 'Arboriculteur·rice'),
    ('ELEVEUR', 'Éleveur·euse'),
    ('FROMAGER', 'Fromager·ère'),
    ('APICULTEUR', 'Apiculteur·rice'),
    ('MICRO_BRASSEUR', 'Micro-brasseur·euse'),
    ('CONSERVERIE', 'Conserverie'),
    ('FOODTRUCK', 'Foodtruck'),
    ('TRAITEUR', 'Traiteur·e'),
    ('RESTAURANT', 'Restaurant'),
    ('VITICULTEUR', 'Viticulteur·rice'),
    ('AUTRE', 'Autre production locale'),
]

SPECIALITES = [
    ('SANDWICHS', 'Sandwichs & plats'),
    ('PIZZA', 'Pizza au feu de bois'),
    ('BURGER', 'Burger gourmet'),
    ('TRAITEUR', 'Traiteur'),
    ('ROTISSEUR', 'Rôtisseur'),
    ('TACOS', 'Tacos & mexicain'),
    ('KEBAB', 'Kebab & grec'),
    ('GALETTE', 'Crêpes & galettes'),
    ('POISSON', 'Fish & chips — friture'),
    ('ASIATIQUE', 'Wok, buns & bao'),
    ('GLACIER', 'Glaces & desserts'),
    ('BUFFET', 'Buffets & réceptions'),
    ('COCKTAIL', 'Pièces cocktail & verrines'),
    ('FETES', 'Repas de fête & banquets'),
    ('MARITIME', 'Traiteur maritime'),
    ('CHARCUTIER', 'Charcutier-traiteur'),
    ('MARCHE', 'Cuisine du marché'),
    ('BISTRO', 'Bistronomie'),
    ('GASTRO', 'Gastronomique'),
    ('GRILL', 'Grillades & viandes'),
    ('MER', 'Poissons & fruits de mer'),
    ('PIZZERIA', 'Pizzeria'),
    ('TERROIR', 'Cuisine de terroir'),
    ('VEGETAL', 'Végétal & végétarien'),
    ('BOVINE', 'Viande bovine'),
    ('VOLAILLE', 'Volailles & œufs'),
    ('PORCINE', 'Porc & charcuterie'),
    ('OVINE', 'Agneau & mouton'),
    ('LAPIN', 'Lapins'),
    ('AQUACULTURE', 'Pisciculture & aquaculture'),
    ('ESCARGOT', 'Héliciculture — escargots'),
    ('ROUGE', 'Vins rouges'),
    ('BLANC', 'Vins blancs'),
    ('ROSE', 'Vins rosés'),
    ('EFFERVESCENT', 'Effervescents'),
    ('RAISINS', 'Raisins de table'),
]


class Migration(migrations.Migration):

    dependencies = [
        ('portal', '0019_retire_categorie_emoji'),
    ]

    operations = [
        migrations.AlterField(
            model_name='exploitant',
            name='activite',
            field=models.CharField(
                choices=ACTIVITES, default='MARAICHER', max_length=15,
                verbose_name='Activité',
                help_text="Les pros déjà enregistrés sont typés maraîcher ; "
                          "d'autres activités (élevage, fromagerie, "
                          "arboriculture…) arriveront avec leurs listes de "
                          "produits dédiées."),
        ),
        migrations.AlterField(
            model_name='exploitant',
            name='specialite',
            field=models.CharField(
                choices=SPECIALITES, max_length=12, blank=True,
                default='', verbose_name='Spécialité',
                help_text="Affine l'activité, listes propres à chaque "
                          "métier : foodtrucks (pizza, burger, tacos…), "
                          "traiteurs (buffets, pièces cocktail…), "
                          "restaurants (cuisine du marché, "
                          "bistronomie…), éleveurs (bovine, "
                          "volailles…) et viticulteurs (rouges, "
                          "blancs, effervescents…). OPTIONNELLE pour "
                          "tous, vide pour les autres activités."),
        ),
        migrations.AlterField(
            model_name='produitstandard',
            name='activite',
            field=models.CharField(
                choices=ACTIVITES, default='MARAICHER', max_length=15,
                verbose_name='Activité'),
        ),
        migrations.AlterField(
            model_name='retourutilisateur',
            name='activite',
            field=models.CharField(
                choices=ACTIVITES, max_length=15, blank=True,
                default='', verbose_name='Activité'),
        ),
    ]
