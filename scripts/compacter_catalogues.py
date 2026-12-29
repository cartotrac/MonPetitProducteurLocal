"""Compile les catalogues gettext (.po) de l'interface en .mo.

Usage :  python3 scripts/compacter_catalogues.py [dossier locale]

Sans dépendance (ni gettext, ni Django) : l'écriture suit le format
binaire GNU MO (magic 0x950412de, tables triées), validé en lecture
par la vérification intégrée. Lancé par la CI avant les tests et à
l'installer au déploiement — seuls les .po sont versionnés (usage
gettext standard), les .mo sont REGÉNÉRÉS, jamais commités.
"""
import struct
import sys
from pathlib import Path

MAGIC = 0x950412DE


def desechapper(texte):
    """Convention gettext : dans le binaire .mo les échappements de la
    source .po deviennent des caractères RÉELS (\n -> saut de ligne,
    \\" -> guillemet, \\\\ -> barre oblique inversée) — sans cela,
    le lecteur gettext ne trouve pas le charset de l'en-tête."""
    return (texte.replace("\\n", "\n")
                 .replace("\\t", "\t")
                 .replace('\\"', '"')
                 .replace("\\\\", "\\"))


def analyser_po(chemin):
    """Lit un fichier .po : dict msgid -> msgstr ou, pour les entrées
    PLURIELLES, tuple (pluriel, [traductions 0..n]). Fusions de
    lignes et échappements gérés comme msgfmt."""
    entrees = {}
    cid, cst, cpluriel, ctrads = [], [], [], []
    cible = None

    def pousser():
        if not cid:
            return
        cle = desechapper("".join(cid))
        if cpluriel:
            entrees[cle] = (desechapper("".join(cpluriel)),
                             [desechapper("".join(t)) for t in ctrads])
        elif cst:
            entrees[cle] = desechapper("".join(cst))

    for ligne in open(chemin, encoding="utf-8"):
        l = ligne.strip()
        if l.startswith("msgid "):
            pousser()
            cid, cst, cpluriel, ctrads = [l[6:].strip('"')], [], [], []
            cible = "id"
        elif l.startswith("msgid_plural "):
            cpluriel = [l[13:].strip('"')]
            cible = "pluriel"
        elif l.startswith("msgstr["):
            fin = l.index("]")
            ctrads.append([l[fin + 2:].strip('"')])
            cible = ("trad", fin)
        elif l.startswith("msgstr "):
            cst = [l[7:].strip('"')]
            cible = "str"
        elif l.startswith('"') and l.endswith('"') and cible:
            if cible == "id":
                cid.append(l[1:-1])
            elif cible == "pluriel":
                cpluriel.append(l[1:-1])
            elif cible == "str":
                cst.append(l[1:-1])
            else:
                ctrads[cible[1]].append(l[1:-1])
    pousser()
    return entrees


def ecrire_mo(entrees, chemin):
    """Écrit le binaire .mo : en-tête 7 mots, table des msgid puis
    table des msgstr (tri par octets), puis les deux blobs. Les
    entrées plurielles deviennent 'singulier\x00pluriel' côté msgid
    et traductions jointes par \x00 côté msgstr (format GNU)."""
    items = []
    for k, v in entrees.items():
        if isinstance(v, tuple):
            pluriel, trads = v
            items.append((k.encode() + b"\x00" + pluriel.encode(),
                          b"\x00".join(t.encode() for t in trads)))
        else:
            items.append((k.encode(), v.encode()))
    items.sort(key=lambda p: p[0])
    n = len(items)
    tete = 28
    off_ids = tete + 2 * n * 8
    table_id, table_str = [], []
    ids_blob, strs_blob = b"", b""
    for k, v in items:
        table_id.append((len(k), off_ids + len(ids_blob)))
        ids_blob += k + b"\x00"
    off_strs = off_ids + len(ids_blob)
    for _k, v in items:
        table_str.append((len(v), off_strs + len(strs_blob)))
        strs_blob += v + b"\x00"
    # En-tête GNU MO : magic, version, N, offset table ORIGINAUX,
    # offset table TRADUCTIONS, taille de table de hachage (0), offset
    # de table de hachage (0) — le 5e mot est bien l'offset des
    # traductions, sans quoi le lecteur gettext lit au mauvais endroit.
    donnees = struct.pack("<7I", MAGIC, 0, n, tete,
                          tete + n * 8, 0, 0)
    for l, o in table_id:
        donnees += struct.pack("<2I", l, o)
    for l, o in table_str:
        donnees += struct.pack("<2I", l, o)
    donnees += ids_blob + strs_blob
    chemin.write_bytes(donnees)
    return n


def verifier_mo(chemin):
    """Relit le .mo produit : doit se décoder intégralement et
    refléter chaque msgid -> msgstr attendu."""
    avec = chemin.read_bytes()
    magic, _v, n, o = struct.unpack_from("<4I", avec, 0)
    assert magic == MAGIC, "magic .mo invalide"
    table = {}
    for i in range(n):
        l, off = struct.unpack_from("<2I", avec, o + i * 8)
        msgid = avec[off:off + l].decode()
        lt, offt = struct.unpack_from("<2I", avec, o + n * 8 + i * 8)
        msgstr = avec[offt:offt + lt].decode()
        if "\x00" in msgid:
            singulier, pluriel = msgid.split("\x00", 1)
            table[singulier] = (pluriel, msgstr.split("\x00"))
        else:
            table[msgid] = msgstr
    return table


def main():
    racine = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("locale")
    compiles = 0
    for po in sorted(racine.glob("*/LC_MESSAGES/*.po")):
        entrees = analyser_po(po)
        if not entrees:
            continue
        mo = po.with_suffix(".mo")
        ecrire_mo(entrees, mo)
        # Contrôle intégral de ce qui vient d'être écrit.
        relu = verifier_mo(mo)
        for k, v in entrees.items():
            relu_v = relu.get(k)
            if isinstance(v, tuple):
                # Pluriel : relu donne (pluriel, [traductions])
                pluriel, trads = v
                assert isinstance(relu_v, tuple) and relu_v[0] == pluriel \
                    and list(relu_v[1]) == trads, f".mo incohérent : {k}"
            else:
                assert relu_v == v, f".mo incohérent : {k}"
        compiles += 1
        print(f"[+] {po} -> {mo} : {len(entrees)} entrées, contrôle OK")
    if not compiles:
        print("Aucun catalogue .po trouvé sous", racine)
    return 0


if __name__ == "__main__":
    sys.exit(main())
