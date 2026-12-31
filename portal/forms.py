from django.utils.translation import gettext, gettext_lazy
from django import forms
from django.contrib.auth.forms import (AuthenticationForm,
                                       UserCreationForm)
from django.contrib.auth.models import User

from .models import (Annonce, Bulletin, Categorie, Exploitant, Produit,
                    ProfilClient, RetourUtilisateur, SemaineRecolte)


def _aide_mot_de_passe(form):
    """Aide courte et rassurante pour les mots de passe (au lieu du
    long texte par défaut de Django, anxiogène à l'inscription)."""
    form.fields["password1"].help_text = (
        gettext_lazy("Au moins 8 caractères. Évitez les mots de passe trop courants."))
    form.fields["password2"].help_text = (
        gettext_lazy("Retapez le mot de passe pour vérifier."))
    # Gestionnaires de mots de passe du navigateur : à l'inscription,
    # ne jamais proposer le mot de passe existant du compte.
    form.fields["password1"].widget.attrs["autocomplete"] = "new-password"
    form.fields["password2"].widget.attrs["autocomplete"] = "new-password"


class InscriptionExploitantForm(UserCreationForm):
    """Inscription exploitant simplifiée : compte + espace pro minimal.
    Pas de nom d'utilisateur à inventer : l'e-mail sert d'identifiant.
    Nom de l'espace, activité et localisation à la création ; tout le
    reste (SIRET, mode de production, logo, description, téléphone,
    réseaux…) se complète ensuite dans la page ⚙️ Paramètres."""

    nom_espace = forms.CharField(
        label=gettext_lazy("Nom de l'espace pro"), max_length=150,
        help_text=gettext_lazy("Le nom affiché sur votre vitrine (modifiable ensuite)."))
    est_demo = forms.BooleanField(
        label=gettext_lazy("Espace de démonstration"), required=False,
        help_text=gettext_lazy("Cochez pour marquer cet espace comme fictif "
                  "(test, formation, démo) : un badge 🧪 DÉMO la distingue "
                  "sur le portail. ⚠️ Attention : une exploitation de "
                  "démonstration peut être supprimée sans préavis lors "
                  "des purges des jeux de démo."))
    activite = forms.ChoiceField(
        label=gettext_lazy("Activité"), choices=Exploitant.Activite.choices,
        initial=Exploitant.Activite.MARAICHER,
        help_text=gettext_lazy("Le symbole de votre métier apparaît sur votre fiche "
                  "publique et les vignettes de recherche."))
    specialite = forms.ChoiceField(
        label=gettext_lazy("Spécialité (selon le métier)"), required=False,
        choices=[("", gettext_lazy("— Précisez la spécialité —"))]
        + list(Exploitant.Specialite.choices),
        help_text=gettext_lazy("OPTIONNELLE, liste propre à chaque métier : "
                  "foodtruck, traiteur, restaurant, éleveur. Elle "
                  "s'affiche sur les pages publiques. Autre métier : "
                  "laisser vide."))
    adresse = forms.CharField(label=gettext_lazy("Adresse"), max_length=255, required=False)
    ville = forms.CharField(label=gettext_lazy("Ville"), max_length=100, required=False)
    code_postal = forms.CharField(
        label=gettext_lazy("Code postal"), max_length=10, required=False,
        help_text=gettext_lazy("Positionne votre exploitation sur la carte et sert à "
                  "la recherche par département."))
    departement = forms.CharField(
        label=gettext_lazy("Département (auto si vide : 2 premiers chiffres du code "
              "postal)"), max_length=3, required=False)
    latitude = forms.FloatField(
        label=gettext_lazy("Latitude (optionnel, pour la carte)"), required=False,
        widget=forms.NumberInput(attrs={"step": "any"}),
        help_text=gettext_lazy("Position sur la carte (optionnel)"))
    longitude = forms.FloatField(
        label=gettext_lazy("Longitude (optionnel, pour la carte)"), required=False,
        widget=forms.NumberInput(attrs={"step": "any"}),
        help_text=gettext_lazy("Position sur la carte (optionnel)"))
    telephone = forms.CharField(label=gettext_lazy("Téléphone"), max_length=20,
                                required=False)
    photo_externe = forms.URLField(max_length=1024,
        label=gettext_lazy("Photo de profil externe (drive, cloud, réseau — rien "
              "n'est hébergé sur le portail)"), required=False)

    # Honeypot anti-bots : champ invisible, jamais rempli par un
    # humain — un robot qui le renseigne fait échouer le formulaire.
    pieux = forms.CharField(
        label="", required=False,
        widget=forms.HiddenInput(
            attrs={"tabindex": -1, "autocomplete": "off"}))

    field_order = ["nom_espace", "est_demo", "activite", "specialite",
                   "adresse", "ville", "code_postal", "departement",
                   "latitude", "longitude", "first_name", "last_name",
                   "email", "telephone", "photo_externe", "pieux",
                   "password1", "password2"]

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")
        labels = {"first_name": gettext_lazy("Prénom"), "last_name": gettext_lazy("Nom"),
                  "email": gettext_lazy("E-mail")}
        help_texts = {"email": gettext_lazy("Sert d'identifiant de connexion : "
                               "pas de nom d'utilisateur à inventer.")}

    def clean_email(self):
        email = self.cleaned_data["email"].lower().strip()
        if (User.objects.filter(username__iexact=email).exists()
                or User.objects.filter(email__iexact=email).exists()):
            raise forms.ValidationError(
                gettext("Un compte existe déjà avec cet e-mail. "
                "Essayez de vous connecter, ou demandez un nouveau "
                "mot de passe via « Mot de passe oublié ? »."))
        return email

    def clean(self):
        donnees = super().clean()
        if donnees.get("pieux"):
            # Honeypot rempli : robot — erreur volontairement générique.
            raise forms.ValidationError(gettext("Formulaire invalide."))
        specialite = donnees.get("specialite")
        if specialite not in Exploitant.SPECIALITES_PAR_ACTIVITE.get(
                donnees.get("activite"), []):
            # Spécialité OPTIONNELLE pour tous les métiers : hors
            # liste du métier choisi (ou métier sans liste), valeur
            # null en base — la spécialité n'existe que pour
            # foodtruck, traiteur, restaurant et éleveur.
            donnees["specialite"] = ""
        return donnees

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _aide_mot_de_passe(self)
        # Autofocus sur le 1er champ + remplissage automatique du
        # navigateur (identité) pour un parcours sans friction.
        self.fields["nom_espace"].widget.attrs["autofocus"] = "autofocus"
        self.fields["first_name"].widget.attrs["autocomplete"] = "given-name"
        self.fields["last_name"].widget.attrs["autocomplete"] = "family-name"
        self.fields["email"].widget.attrs["autocomplete"] = "email"
        self.fields["telephone"].widget.attrs["autocomplete"] = "tel"
        # Symboles d'activité dans le choix (même visuel que les
        # vignettes et pages publiques) et emojis de spécialité.
        self.fields["activite"].choices = [
            (code, Exploitant.ACTIVITE_EMOJIS.get(code, "🌾") + " "
             + str(libelle))
            for code, libelle in Exploitant.Activite.choices]
        self.fields["specialite"].choices = [
            ("", gettext_lazy("— Précisez la spécialité —"))] + [
            (code, Exploitant.SPECIALITE_EMOJIS.get(code, "🚚") + " "
             + str(libelle))
            for code, libelle in Exploitant.Specialite.choices]

    def save(self, commit=True):
        user = super().save(commit=False)
        email = self.cleaned_data["email"].lower().strip()
        user.username = email
        user.email = email
        user.last_name = self.cleaned_data.get("last_name", "") or ""
        if commit:
            user.save()
            code_postal = self.cleaned_data.get("code_postal", "") or ""
            Exploitant.objects.create(
                user=user,
                nom_espace=self.cleaned_data["nom_espace"],
                activite=self.cleaned_data.get(
                    "activite", Exploitant.Activite.MARAICHER),
                specialite=self.cleaned_data.get("specialite", "") or "",
                est_demo=bool(self.cleaned_data.get("est_demo")),
                adresse=self.cleaned_data.get("adresse", ""),
                ville=self.cleaned_data.get("ville", ""),
                code_postal=code_postal,
                departement=(self.cleaned_data.get("departement", "")
                             or (code_postal[:2]
                                 if len(code_postal) >= 2 else "")),
                latitude=self.cleaned_data.get("latitude"),
                longitude=self.cleaned_data.get("longitude"))
            ProfilClient.objects.create(
                user=user,
                telephone=self.cleaned_data.get("telephone", ""),
                photo_url=self.cleaned_data.get("photo_externe", "") or "")
        return user


class InscriptionFermeSeuleForm(forms.Form):
    """Création de l'espace pro pour un compte DÉJÀ existant (cas
    « Continuer avec Google ») : seul le bloc « Ma ferme » est
    demandé — prénom, nom, e-mail et photo viennent du compte courant
    (profil Google ou inscription maison)."""

    nom_espace = forms.CharField(
        label=gettext_lazy("Nom de l'espace pro"), max_length=150,
        help_text=gettext_lazy("Le nom affiché sur votre vitrine (modifiable ensuite)."))
    est_demo = forms.BooleanField(
        label=gettext_lazy("Espace de démonstration"), required=False,
        help_text=gettext_lazy("Cochez pour marquer cet espace comme fictif "
                  "(test, formation, démo) : un badge 🧪 DÉMO la distingue "
                  "sur le portail. ⚠️ Attention : une exploitation de "
                  "démonstration peut être supprimée sans préavis lors "
                  "des purges des jeux de démo."))
    activite = forms.ChoiceField(
        label=gettext_lazy("Activité"), choices=Exploitant.Activite.choices,
        initial=Exploitant.Activite.MARAICHER,
        help_text=gettext_lazy("Le symbole de votre métier apparaît sur votre fiche "
                  "publique et les vignettes de recherche."))
    specialite = forms.ChoiceField(
        label=gettext_lazy("Spécialité (selon le métier)"), required=False,
        choices=[("", gettext_lazy("— Précisez la spécialité —"))]
        + list(Exploitant.Specialite.choices),
        help_text=gettext_lazy("OPTIONNELLE, liste propre à chaque métier : "
                  "foodtruck, traiteur, restaurant, éleveur. Elle "
                  "s'affiche sur les pages publiques. Autre métier : "
                  "laisser vide."))
    adresse = forms.CharField(label=gettext_lazy("Adresse"), max_length=255, required=False)
    ville = forms.CharField(label=gettext_lazy("Ville"), max_length=100, required=False)
    code_postal = forms.CharField(
        label=gettext_lazy("Code postal"), max_length=10, required=False,
        help_text=gettext_lazy("Positionne votre exploitation sur la carte et sert à "
                  "la recherche par département."))
    departement = forms.CharField(
        label=gettext_lazy("Département (auto si vide : 2 premiers chiffres du code "
              "postal)"), max_length=3, required=False)
    latitude = forms.FloatField(
        label=gettext_lazy("Latitude (optionnel, pour la carte)"), required=False,
        widget=forms.NumberInput(attrs={"step": "any"}),
        help_text=gettext_lazy("Position sur la carte (optionnel)"))
    longitude = forms.FloatField(
        label=gettext_lazy("Longitude (optionnel, pour la carte)"), required=False,
        widget=forms.NumberInput(attrs={"step": "any"}),
        help_text=gettext_lazy("Position sur la carte (optionnel)"))

    # Honeypot anti-bots : le consentement CGU / politique de
    # confidentialité est recueilli dans le pop-up de choix (valable
    # pour la voie Google ET la voie e-mail) avant d'arriver ici.
    pieux = forms.CharField(
        label="", required=False,
        widget=forms.HiddenInput(
            attrs={"tabindex": -1, "autocomplete": "off"}))

    field_order = ["nom_espace", "est_demo", "activite", "specialite",
                   "adresse", "ville", "code_postal", "departement",
                   "latitude", "longitude", "pieux"]

    def clean(self):
        donnees = super().clean()
        if donnees.get("pieux"):
            # Honeypot rempli : robot — erreur volontairement générique.
            raise forms.ValidationError(gettext("Formulaire invalide."))
        specialite = donnees.get("specialite")
        if specialite not in Exploitant.SPECIALITES_PAR_ACTIVITE.get(
                donnees.get("activite"), []):
            # Spécialité OPTIONNELLE pour tous les métiers : hors
            # liste du métier choisi (ou métier sans liste), valeur
            # null en base — la spécialité n'existe que pour
            # foodtruck, traiteur, restaurant et éleveur.
            donnees["specialite"] = ""
        return donnees

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Symboles d'activité et de spécialité : même visuel que
        # l'inscription complète.
        self.fields["activite"].choices = [
            (code, Exploitant.ACTIVITE_EMOJIS.get(code, "🌾") + " "
             + str(libelle))
            for code, libelle in Exploitant.Activite.choices]
        self.fields["specialite"].choices = [
            ("", gettext_lazy("— Précisez la spécialité —"))] + [
            (code, Exploitant.SPECIALITE_EMOJIS.get(code, "🚚") + " "
             + str(libelle))
            for code, libelle in Exploitant.Specialite.choices]

    def save(self, utilisateur):
        """Rattache la nouvelle exploitation au compte existant : les
        informations personnelles (e-mail, nom, photo) restent celles
        du compte courant."""
        code_postal = self.cleaned_data.get("code_postal", "") or ""
        return Exploitant.objects.create(
            user=utilisateur,
            nom_espace=self.cleaned_data["nom_espace"],
            activite=self.cleaned_data.get(
                "activite", Exploitant.Activite.MARAICHER),
            specialite=self.cleaned_data.get("specialite", "") or "",
            est_demo=bool(self.cleaned_data.get("est_demo")),
            adresse=self.cleaned_data.get("adresse", ""),
            ville=self.cleaned_data.get("ville", ""),
            code_postal=code_postal,
            departement=(self.cleaned_data.get("departement", "")
                         or (code_postal[:2]
                             if len(code_postal) >= 2 else "")),
            latitude=self.cleaned_data.get("latitude"),
            longitude=self.cleaned_data.get("longitude"))


class InscriptionClientForm(UserCreationForm):
    """Inscription client : l'e-mail sert d'identifiant (pas de nom
    d'utilisateur à inventer)."""

    telephone = forms.CharField(
        label=gettext_lazy("Téléphone"), max_length=20, required=False,
        help_text=gettext_lazy("Optionnel — utile pour être prévenu d'un souci de "
                  "livraison."))
    photo_externe = forms.URLField(max_length=1024,
        label=gettext_lazy("Photo de profil externe (drive, cloud, réseau — rien "
              "n'est hébergé sur le portail)"), required=False)

    # Honeypot anti-bots : champ invisible, jamais rempli par un
    # humain — un robot qui le renseigne fait échouer le formulaire.
    pieux = forms.CharField(
        label="", required=False,
        widget=forms.HiddenInput(
            attrs={"tabindex": -1, "autocomplete": "off"}))

    field_order = ["first_name", "last_name", "email", "telephone",
                   "photo_externe", "pieux",
                   "password1", "password2"]

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")
        labels = {"first_name": gettext_lazy("Prénom"), "last_name": gettext_lazy("Nom"),
                  "email": gettext_lazy("E-mail")}
        help_texts = {"email": gettext_lazy("Sert d'identifiant de connexion.")}

    def clean_email(self):
        email = self.cleaned_data["email"].lower().strip()
        if (User.objects.filter(username__iexact=email).exists()
                or User.objects.filter(email__iexact=email).exists()):
            raise forms.ValidationError(
                gettext("Un compte existe déjà avec cet e-mail. "
                "Essayez de vous connecter, ou demandez un nouveau "
                "mot de passe via « Mot de passe oublié ? »."))
        return email

    def clean(self):
        donnees = super().clean()
        if donnees.get("pieux"):
            # Honeypot rempli : robot — erreur volontairement générique.
            raise forms.ValidationError(gettext("Formulaire invalide."))
        return donnees

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _aide_mot_de_passe(self)
        # Autofocus sur le 1er champ + remplissage automatique du
        # navigateur (identité) pour un parcours sans friction.
        self.fields["first_name"].widget.attrs["autofocus"] = "autofocus"
        self.fields["first_name"].widget.attrs["autocomplete"] = "given-name"
        self.fields["last_name"].widget.attrs["autocomplete"] = "family-name"
        self.fields["email"].widget.attrs["autocomplete"] = "email"
        self.fields["telephone"].widget.attrs["autocomplete"] = "tel"

    def save(self, commit=True):
        user = super().save(commit=False)
        email = self.cleaned_data["email"].lower().strip()
        user.username = email
        user.email = email
        user.last_name = self.cleaned_data.get("last_name", "") or ""
        if commit:
            user.save()
            ProfilClient.objects.create(
                user=user,
                telephone=self.cleaned_data.get("telephone", ""),
                photo_url=self.cleaned_data.get("photo_externe", "") or "")
        return user


class ConnexionForm(AuthenticationForm):
    """Connexion par nom d'utilisateur OU e-mail (les comptes créés
    via l'inscription utilisent l'e-mail comme identifiant)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = gettext_lazy("Nom d'utilisateur ou e-mail")
        # Autofocus + gestionnaires de mots de passe du navigateur :
        # le bon mot de passe est proposé au bon endroit.
        self.fields["username"].widget.attrs["autofocus"] = "autofocus"
        self.fields["username"].widget.attrs["autocomplete"] = "username"
        self.fields["password"].widget.attrs["autocomplete"] = "current-password"

    def clean_username(self):
        username = self.cleaned_data.get("username")
        if username and not User.objects.filter(
                username__iexact=username).exists():
            autre = User.objects.filter(
                email__iexact=username).first()
            if autre:
                return autre.username
        # L'identifiant saisi (ou l'e-mail résolu) peut désigner un
        # compte créé via Google : sans mot de passe maison, l'erreur
        # générique « identifiant ou mot de passe incorrect » induit
        # en erreur — message explicite vers le bouton Google.
        resolu = User.objects.filter(
            username__iexact=username).first()
        if resolu is not None and not resolu.has_usable_password():
            raise forms.ValidationError(
                gettext("Ce compte se connecte uniquement via Google : "
                "utilisez le bouton « Continuer avec Google »."))
        return username


class ProduitForm(forms.ModelForm):
    image_externe = forms.URLField(
        label=gettext_lazy("Lien photo externe (drive, cloud, réseau — rien n'est "
              "hébergé sur le portail)"), required=False)
    # Unité de vente personnalisée : saisie quand « Autre » est choisi.
    unite_autre = forms.CharField(
        label=gettext_lazy("Unité personnalisée"), required=False, max_length=16,
        help_text=gettext_lazy("À renseigner si vous choisissez « Autre » "
                  "ci-dessus (ex : « pot 500 g », « bûche 300 g »)."))

    class Meta:
        model = Produit
        fields = ["nom", "categorie", "description", "illustration",
                  "unite_vente", "prix", "actif"]
        labels = {"nom": gettext_lazy("Nom"), "categorie": gettext_lazy("Catégorie"),
                  "description": gettext_lazy("Description"), "illustration": gettext_lazy("Photo"),
                  "unite_vente": gettext_lazy("Unité de vente"),
                  "prix": gettext_lazy("Prix de référence (€)"),
                  "actif": gettext_lazy("Actif")}
        help_texts = {
            "nom": gettext_lazy("Ex : « Tomates anciennes », « Œufs plein air »…"),
            "description": gettext_lazy("Quelques mots suffisent : variété, goût, "
                           "préparation…"),
            "illustration": gettext_lazy("2 Mo max — optionnelle."),
            "prix": gettext_lazy("Prix indicatif affiché aux clients ; vous "
                    "l'ajustez chaque semaine dans la récolte si besoin."),
            "actif": gettext_lazy("Décochez pour masquer le produit sans le supprimer."),
        }

    def __init__(self, *args, exploitant=None, **kwargs):
        super().__init__(*args, **kwargs)
        # Les catégories sont propres à chaque exploitant (issue #5).
        if exploitant is not None:
            self.fields["categorie"].queryset = Categorie.objects.filter(
                exploitant=exploitant)
        else:
            self.fields["categorie"].queryset = Categorie.objects.none()
        if self.instance and self.instance.pk:
            self.fields["image_externe"].initial = (
                self.instance.attributs or {}).get("image_url", "")
        # Unité : liste par défaut + option « Autre » (libellé libre,
        # 16 caractères max) ; une unité personnalisée existante
        # reste sélectionnée dans la liste.
        unites = list(Produit.Unite.choices)
        if (self.instance and self.instance.pk
                and self.instance.unite_vente
                and self.instance.unite_vente not in Produit.Unite.values):
            unites.append((self.instance.unite_vente,
                           self.instance.unite_vente))
        unites.append(("__autre__", gettext_lazy("Autre (préciser)")))
        self.fields["unite_vente"].choices = unites

    def clean(self):
        nettoye = super().clean()
        if nettoye.get("unite_vente") == "__autre__":
            autre = (self.data.get("unite_autre") or "").strip()
            if autre:
                nettoye["unite_vente"] = autre[:16]
            else:
                self.add_error("unite_vente",
                               gettext("Précisez l'unité personnalisée "
                               "(ou choisissez dans la liste)."))
        return nettoye


class ProfilExploitantForm(forms.ModelForm):
    """Édition de sa fiche par un maraîcher (badge SIRET inclus)."""
    logo_externe = forms.URLField(
        label=gettext_lazy("Lien logo externe"), required=False)
    logo_forme = forms.ChoiceField(
        label=gettext_lazy("Forme du logo"), required=False,
        choices=[("ROND", gettext_lazy("⭕ Cercle (défaut)")),
                 ("CARRE", gettext_lazy("⬛ Carré")),
                 ("ARRONDI", gettext_lazy("🔲 Coins arrondis"))],
        help_text=gettext_lazy("Affichage du logo sur les vignettes de recherche "
                  "et la vitrine publique."))
    site_web = forms.URLField(
        label=gettext_lazy("Site web de l'exploitation"), required=False)
    facebook = forms.URLField(label=gettext_lazy("Page Facebook"), required=False)
    instagram = forms.URLField(label=gettext_lazy("Compte Instagram"), required=False)
    field_order = ["nom_espace", "activite", "specialite", "siret", "mode_production",
                   "logo_externe", "logo_forme", "telephone", "mode_fonctionnement", "description",
                   "adresse", "ville", "code_postal", "departement", "latitude",
                   "longitude", "est_demo"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Symboles d'activité dans le choix (cohérents avec les
        # vignettes publiques) et emojis de spécialité foodtruck.
        self.fields["activite"].choices = [
            (code, Exploitant.ACTIVITE_EMOJIS.get(code, "🌾") + " "
             + str(libelle))
            for code, libelle in Exploitant.Activite.choices]
        self.fields["specialite"].choices = [
            (code, Exploitant.SPECIALITE_EMOJIS.get(code, "🚚") + " "
             + str(libelle))
            for code, libelle in Exploitant.Specialite.choices]

    class Meta:
        model = Exploitant
        fields = ["nom_espace", "activite", "specialite", "siret", "mode_production",
                  "description", "adresse", "ville", "code_postal",
                  "departement", "telephone", "latitude", "longitude",
                  "est_demo", "mode_fonctionnement"]
        labels = {"nom_espace": gettext_lazy("Nom de l'espace pro"),
                  "specialite": gettext_lazy("Spécialité"),
                  "activite": gettext_lazy("Activité"),
                  "siret": gettext_lazy("SIRET (14 chiffres)"),
                  "mode_production": gettext_lazy("Mode de production"),
                  "description": gettext_lazy("Présentation"),
                  "departement": gettext_lazy("Département (auto si vide)"),
                  "latitude": gettext_lazy("Latitude (optionnel)"),
                  "longitude": gettext_lazy("Longitude (optionnel)"),
                  "est_demo": gettext_lazy("Exploitation de démonstration"),
                  "mode_fonctionnement": gettext_lazy("Mode de fonctionnement")}
        help_texts = {"est_demo": (
            gettext_lazy("Cochez pour marquer cette exploitation comme fictive "
            "(test, formation, démo) : un badge 🧪 DÉMO la distingue "
            "sur le portail."))}

    def clean_facebook(self):
        url = (self.cleaned_data.get("facebook") or "").strip()
        if not url:
            return ""
        if "facebook.com" not in url.lower() and "fb.com" not in url.lower() and "fb.me" not in url.lower():
            raise forms.ValidationError(gettext("L'adresse doit être un lien vers une page ou profil Facebook (ex : https://www.facebook.com/votrepage)."))
        return url

    def clean_instagram(self):
        url = (self.cleaned_data.get("instagram") or "").strip()
        if not url:
            return ""
        if "instagram.com" not in url.lower():
            raise forms.ValidationError(gettext("L'adresse doit être un lien vers un compte Instagram (ex : https://www.instagram.com/votrecompte)."))
        return url

    def clean_specialite(self):
        """La spécialité n'existe que pour les métiers qui ont leur
        liste (foodtruck, traiteur, restaurant, éleveur) : hors liste
        du métier choisi — y compris après un changement d'activité
        en cours de route — on la vide silencieusement (null)."""
        specialite = self.cleaned_data.get("specialite")
        activite = self.cleaned_data.get("activite")
        if specialite not in Exploitant.SPECIALITES_PAR_ACTIVITE.get(
                activite, []):
            return ""
        return specialite


class ProfilPersonnelForm(forms.Form):
    """Informations personnelles du compte individuel (client, maraîcher
    propriétaire ou membre d'une équipe) : prénom, nom, téléphone, photo
    (lien externe). L'e-mail et l'identifiant de connexion, données
    sensibles, se gèrent dans la section 🔐 Sécurité."""

    prenom = forms.CharField(label=gettext_lazy("Prénom"), max_length=150, required=False)
    nom = forms.CharField(label=gettext_lazy("Nom"), max_length=150, required=False)
    telephone = forms.CharField(label=gettext_lazy("Téléphone"), max_length=20,
                                required=False)
    photo_externe = forms.URLField(max_length=1024,
        label=gettext_lazy("Photo de profil (lien externe — rien n'est hébergé "
              "sur le portail)"), required=False)
    alias = forms.CharField(
        label=gettext_lazy("Alias affiché"), max_length=80, required=False,
        help_text=gettext_lazy("S'il est renseigné, cet alias remplace votre nom "
                  "partout où il apparaît (salutation, commandes passées "
                  "en votre nom propre) — laissez vide pour garder votre "
                  "nom complet."))

class ProfilGerantForm(forms.Form):
    """Identité publique du GÉRANT de l'espace actif, éditée par le
    support depuis Paramètres → Profil gérant : prénom, nom, photo —
    les informations affichées sur la vitrine (rubrique équipe).
    Le gérant lui-même édite les mêmes champs depuis « Mon profil »."""

    prenom = forms.CharField(label=gettext_lazy("Prénom"), max_length=150, required=False)
    nom = forms.CharField(label=gettext_lazy("Nom"), max_length=150, required=False)
    telephone = forms.CharField(label=gettext_lazy("Téléphone"), max_length=20,
                                required=False)
    photo_externe = forms.URLField(max_length=1024,
        label=gettext_lazy("Photo du gérant (lien externe — rien n'est hébergé "
              "sur le portail)"), required=False)


class BulletinForm(forms.ModelForm):
    """Newsletter / bulletin diffusé aux clients d'une exploitation."""

    class Meta:
        model = Bulletin
        fields = ["semaine", "objet", "corps"]
        labels = {"semaine": gettext_lazy("Récolte liée (optionnel)"),
                  "objet": gettext_lazy("Objet du message"),
                  "corps": gettext_lazy("Message")}

    def __init__(self, *args, exploitant=None, **kwargs):
        super().__init__(*args, **kwargs)
        if exploitant is not None:
            self.fields["semaine"].queryset = SemaineRecolte.objects.filter(
                exploitant=exploitant).order_by("-lundi")
        else:
            self.fields["semaine"].queryset = (
                SemaineRecolte.objects.none())


class AnnonceForm(forms.ModelForm):
    """Annonce ponctuelle (« paniers disponibles », …)."""

    class Meta:
        model = Annonce
        fields = ["objet", "corps"]
        labels = {"objet": gettext_lazy("Objet de l'annonce"), "corps": gettext_lazy("Annonce")}


class MessagerieForm(forms.Form):
    """Serveur d'envoi d'e-mails et passerelle SMS de l'exploitation
    (page Paramètres, propriétaire). Le SMTP propre à l'exploitation
    est utilisé pour la diffusion des publications ; la passerelle SMS
    servira aux envois de disponibilité hebdo des produits. Tout champ
    laissé vide retire le paramètre correspondant."""

    email_host = forms.CharField(
        label=gettext_lazy("Serveur SMTP (ex : smtp.alwaysdata.com)"), required=False)
    email_port = forms.IntegerField(
        label=gettext_lazy("Port SMTP (25 par défaut)"), required=False,
        min_value=1, max_value=65535)
    email_user = forms.CharField(label=gettext_lazy("Utilisateur SMTP"), required=False)
    email_password = forms.CharField(
        label=gettext_lazy("Mot de passe SMTP"), required=False,
        widget=forms.PasswordInput(render_value=True))
    email_tls = forms.BooleanField(
        label=gettext_lazy("Connexion chiffrée (STARTTLS)"), required=False)
    email_from = forms.EmailField(
        label=gettext_lazy("Adresse d'expédition (« From »)"), required=False)
    sms_url = forms.URLField(
        label=gettext_lazy("Passerelle SMS — URL de l'API (ex : https://api…/messages)"),
        required=False)
    sms_cle = forms.CharField(
        label=gettext_lazy("Passerelle SMS — clé / jeton d'API"), required=False,
        widget=forms.PasswordInput(render_value=True))
    sms_expediteur = forms.CharField(
        label=gettext_lazy("Passerelle SMS — nom d'expéditeur (11 caractères max)"),
        required=False, max_length=11)
    sms_dispo_hebdo = forms.BooleanField(
        label=gettext_lazy("Envoyer chaque semaine la disponibilité des produits par SMS"),
        required=False)



class RetourUtilisateurForm(forms.ModelForm):
    """Fenêtre « Donner mon avis » (mentions légales) : saisie
    segmentée par profil — et par activité pour les gérants d'espaces
    pro. Anti-spam maison : honeypot « piege », invisible et jamais
    demandé — les robots qui le remplissent repartent avec un merci
    sans rien enregistrer."""

    piege = forms.CharField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = RetourUtilisateur
        fields = ("profil", "activite", "axe", "message", "email", "page")
        labels = {
            "profil": gettext_lazy("Vous êtes"),
            "activite": gettext_lazy("Votre activité"),
            "axe": gettext_lazy("Sujet de votre retour"),
            "message": gettext_lazy("Votre retour"),
            "email": gettext_lazy("E-mail si vous souhaitez une réponse (facultatif)"),
            "page": gettext_lazy("Page concernée (facultatif)"),
        }
        widgets = {
            "message": forms.Textarea(
                attrs={"rows": 6,
                       "placeholder": gettext_lazy("Ce qui vous a gêné, manqué ou plu…")}),
            "page": forms.TextInput(
                attrs={"placeholder": gettext_lazy("Ex : recherche, commande, dashboard…")}),
        }

    def clean(self):
        nettoye = super().clean()
        if (nettoye.get("profil") == RetourUtilisateur.Profil.GERANT
                and not nettoye.get("activite")):
            self.add_error("activite",
                           gettext("Indiquez votre activité pour orienter votre retour."))
        return nettoye
