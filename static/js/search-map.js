/* Carte Leaflet de la page de recherche : affiche les RESULTATS FILTRES.
   Les données viennent du bloc json_script "donnees-carte" du template.

   Fonds de carte (sans cle, conformes aux conditions d'utilisation — les
   tuiles OpenStreetMap directes renvoient 403 aux serveurs benevoles) :
   - Monde   : OpenStreetMap standard (tuiles officielles sans clé, pays, régions, villes)
   - Plan    : Plan IGN V2 (Géoplateforme IGN)
   - Ortho   : Esri World Imagery (photographies aeriennes)

   Superpositions administratives (chargees a la demande, au premier
   affichage uniquement) :
   - Regions, Departements : france-geojson (gregoiredavid)
   Les departements (numero + nom) portent une etiquette permanente,
   revelee au-dela d'un seuil de zoom.
*/

var CAT_STYLES = {
  AB:       { color: "#1b5e20", label: "Agriculture Biologique (AB)" },
  PERMA:    { color: "#6a1b9a", label: "Permaculture" },
  PAYSAN:   { color: "#f9a825", label: "Agriculture paysanne" },
  RAISONNE: { color: "#0277bd", label: "Agriculture raisonnée" },
  CONV:     { color: "#546e7a", label: "Conventionnelle" }
};

/* Échappement HTML : toute valeur issue des données (noms, villes,
   URL, horaires) est neutralisée avant insertion dans un popup ou une
   info-bulle — XSS stockée impossible (audit sécurité, lot 1). */
function esc(t) {
  return String(t == null ? "" : t)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

var bloc = document.getElementById("donnees-carte");
var carte = L.map("carte-recherche", {
  zoomControl: false,
  zoomInTitle: traduire("Zoom in"),
  zoomOutTitle: traduire("Zoom out")
}).setView([46.6, 2.4], 6);
/* Le zoom (+) / (-) est regroupé en bas à droite, sans chevaucher
   la barre des modes de visualisation placée en haut centré. */
L.control.zoom({ position: "bottomright" }).addTo(carte);

/* ------------------------------------------------------------------ fonds */
/* Fond « Plan » : Plan IGN V2 (Géoplateforme IGN, données ouvertes, WMTS
   SANS clé — plus fiable que les tuiles OSM directes qui renvoient 403).
   Même source que le Géoportail : data.geopf.fr. */
var fondPlan = L.tileLayer(
  "https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0" +
  "&LAYER=GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2&STYLE=normal&FORMAT=image/png" +
  "&TILEMATRIXSET=PM&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}", {
    maxZoom: 19,
    attribution: "Plan IGN V2 &copy; <a href=\"https://www.geoportail.gouv.fr/\">IGN</a>"
  });

var fondOrtho = L.tileLayer(
  "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
    maxZoom: 19,
    attribution: "Esri, Maxar, Earthstar Geographics"
  });

/* Fond mondial : tuiles raster OpenStreetMap standard, sans clé API.
   Les noms de pays, régions et grandes villes apparaissent selon le zoom.
   URL officielle, attribution et lien fixthemap conformes à la policy OSM. */
var fondMonde = L.tileLayer(
  "https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: "&copy; <a href=\"https://www.openstreetmap.org/copyright\">OpenStreetMap</a> contributors · <a href=\"https://www.openstreetmap.org/fixthemap\" target=\"_blank\" rel=\"noopener\">Signaler une erreur</a>"
  });

fondMonde.addTo(carte);

/* ------------------------------------------- superpositions administratives */
/* Géométries SIMPLIFIÉES (volet carte, lot 11) : mêmes propriétés
   (code, nom), tracé allégé — régions 1,45 Mo → 225 Ko (-84 %),
   départements 3,43 Mo → 569 Ko (-83 %) : chargement des couches
   divisé par ~6, étiquettes et styles inchangés. */
var FOND_ADMIN = "https://raw.githubusercontent.com/gregoiredavid/france-geojson/master/";

var COUCHES_ADMIN = {
  "Régions": {
    url: FOND_ADMIN + "regions-version-simplifiee.geojson",
    style: { color: "#8e24aa", weight: 2, fill: false, opacity: 0.9 }
  },
  "Départements": {
    url: FOND_ADMIN + "departements-version-simplifiee.geojson",
    style: { color: "#1565c0", weight: 1.5, fill: false, opacity: 0.8 },
    etiquette: "dep"      // numéro + nom affichés au-delà du zoom label
  }
};

/* Zoom minimum à partir duquel chaque couche administrative devient
   disponible : en dessous, elle est grisée dans le contrôle et son
   chargement est refusé. (La couche Communes a été retirée : trop
   lourde, et le fond Plan IGN suffit à identifier les communes.) */
var SEUILS = { "Régions": 0, "Départements": 6 };
/* Zoom minimum pour afficher les étiquettes (noms) des couches actives */
var SEUILS_LABELS = { "dep": 8 };

var couchesAdmin = {};
Object.keys(COUCHES_ADMIN).forEach(function (nom) {
  couchesAdmin[nom] = L.layerGroup();
  COUCHES_ADMIN[nom].nom = nom;
});

/* Couche des 13 langues du catalogue. Elle est désactivée par défaut :
   les contours ne se chargent qu'à la demande et les étiquettes ont leur
   propre seuil de zoom (zones mondiales puis zones régionales/insulaires). */
var coucheLangues = L.layerGroup();
var NOM_LAYER_LANGUES = "Zone de langue";
var libelleCoucheLangues = document.getElementById("libelle-couche-langues");
if (libelleCoucheLangues) {
  libelleCoucheLangues.textContent = traduire(NOM_LAYER_LANGUES);
}
var SEUIL_LANGUES = 2;
var languesChargees = false;
var languesEnChargement = false;

/* Couche des zones bioclimatiques Köppen-Geiger. Elle est chargée à la
demande, comme la couche des langues, pour ne pas alourdir la carte initiale. */
var coucheBioclim = L.layerGroup();
var NOM_LAYER_BIOCLIM = "Zones bioclimatiques";
var libelleCoucheBioclim = document.getElementById("libelle-couche-bioclim");
if (libelleCoucheBioclim) {
  libelleCoucheBioclim.textContent = traduire(NOM_LAYER_BIOCLIM);
}
var bioclimChargee = false;
var bioclimEnChargement = false;
var bioclimEntites = [];

// Un seul contrôle de couches : fonds (monde/plan/ortho) + superpositions
var couchesAdminAff = {};
for (var cleCouche in couchesAdmin) { couchesAdminAff[traduire(cleCouche)] = couchesAdmin[cleCouche]; }
couchesAdminAff[traduire(NOM_LAYER_LANGUES)] = coucheLangues;
couchesAdminAff[traduire(NOM_LAYER_BIOCLIM)] = coucheBioclim;
L.control.layers(
  { [traduire("Monde (OSM)")]: fondMonde,
    "Plan": fondPlan,
    [traduire("Ortho (vue aérienne)")]: fondOrtho },
  couchesAdminAff,
  { position: "topleft" }
).addTo(carte);

// Disponibilité d'une couche selon le zoom courant
function coucheDisponible(nom) {
  var seuil = SEUILS[nom] || 0;
  return carte.getZoom() >= seuil;
}

// Griser / dégriser les cases des couches administratives dans le contrôle
function majCouleurs() {
  document.querySelectorAll(".leaflet-control-layers-overlays label").forEach(function (lab) {
    var texte = (lab.textContent || "").trim();
    Object.keys(COUCHES_ADMIN).forEach(function (nom) {
      if (texte.indexOf(nom) === -1) return;
      var input = lab.querySelector("input");
      if (!input) return;
      if (coucheDisponible(nom)) {
        input.disabled = false;
        lab.style.opacity = 1;
        lab.title = "";
      } else {
        input.disabled = true;
        lab.style.opacity = 0.45;
        lab.title = traduire("Disponible à partir du zoom ") + (SEUILS[nom] || 0);
        // retirer la couche si elle était affichée
        if (input.checked && carte.hasLayer(couchesAdmin[nom])) {
          carte.removeLayer(couchesAdmin[nom]);
        }
      }
    });
  });
}

// Afficher / masquer les étiquettes (noms) selon le zoom et l'activation
function majLabels() {
  var conteneur = carte.getContainer();
  ["dep"].forEach(function (cle) {
    var nomCouche = "Départements";
    var actif = carte.hasLayer(couchesAdmin[nomCouche])
      && carte.getZoom() >= (SEUILS_LABELS[cle] || 0);
    conteneur.classList.toggle("labels-" + cle + "-on", actif);
  });
}

// Les couches administratives se chargent au premier affichage seulement,
// et uniquement si le zoom est suffisant.
function confCoucheEvenement(e) {
  if (e.layer === coucheLangues || e.name === traduire(NOM_LAYER_LANGUES)
      || e.name === NOM_LAYER_LANGUES) {
    return null;
  }
  var conf = COUCHES_ADMIN[e.name];
  if (!conf) {
    Object.keys(COUCHES_ADMIN).forEach(function (nom) {
      if (e.name === traduire(nom)) { conf = COUCHES_ADMIN[nom]; }
    });
  }
  return conf;
}

carte.on("overlayadd", function (e) {
  var conf = confCoucheEvenement(e);
  if (!conf || conf.chargee) { return; }
  var nom = conf.nom || e.name;
  if (!coucheDisponible(nom)) {
    // zoom insuffisant : décocher immédiatement, la couche reste grisée
    conf.grisee = true;
    majCouleurs();
    return;
  }
  conf.chargee = true;
  fetch(conf.url).then(function (r) { return r.json(); }).then(function (data) {
    var geo = L.geoJSON(data, {
      style: conf.style,
      onEachFeature: function (feature, couche) {
        var props = feature.properties || {};
        var nomFeature = props.nom || props.NOM || props.code || props.CODE || "";
        if (nomFeature) {
          couche.bindPopup("<strong>" + esc(nomFeature) + "</strong>");
        }
        // Étiquette permanente : masquée par défaut (classe CSS) et
        // révélée par majLabels au-delà du seuil de zoom de sa couche.
        if (conf.etiquette) {
          var etiquette = nomFeature;
          if (conf.etiquette === "dep") {
            var code = props.code || props.CODE || props.code_dep || "";
            etiquette = (code ? code + " — " : "") + nomFeature;
          }
          couche.bindTooltip(esc(etiquette), {
            permanent: true,
            direction: "center",
            className: "label-admin label-" + conf.etiquette
          });
        }
      }
    });
    couchesAdmin[nom].addLayer(geo);
    majLabels();
  }).catch(function () {
    conf.chargee = false;  // permet de retenter en recochant la couche
  });
});

/* ---------------------------------------------------------- zones de langues */
/* Rendu progressif par zoom et étiquettes calligraphiées. Les variables de
   couche et les événements du contrôle Leaflet sont partagés avec le code
   administratif situé avant ce bloc. */
var languesEntites = [];
var languesLabels = [];
var languesCatalogue = [];
var langueLayoutEnAttente = false;
var langueLayoutCandidats = [];

function langueEstInsulaire(props) {
  return props.code === "gcf" || props.code === "rcf";
}

function langueEstRegionale(props) {
  return props.type_zone === "langue_regionale" ||
    (props.approximatif === true && !langueEstInsulaire(props));
}

function langueEstOfficielle(props) {
  return props.type_zone === "langue_officielle_cldr" ||
    (props.codes && props.codes.length > 0);
}

function configLangue(props) {
  if (langueEstInsulaire(props)) {
    return { geoMin: 5, labelMin: 6, extraZoom: 7, maxLabels: 2,
      minArea: 0.01, distance: 0.25, regionale: false, officielle: false };
  }
  if (langueEstRegionale(props)) {
    return { geoMin: 3, labelMin: 4, extraZoom: 5, maxLabels: 6,
      minArea: 0.001, distance: 0.65, regionale: true, officielle: false };
  }
  if (langueEstOfficielle(props)) {
    // Les groupes off_* contiennent un tableau pays : leurs étiquettes sont
    // créées par territoire, pas une seule étiquette pour tout le groupe.
    return { geoMin: 2, labelMin: 3, extraZoom: 5, maxLabels: 100,
      minArea: 2, distance: 2, regionale: false, officielle: true };
  }
  return { geoMin: 2, labelMin: props.zoom_label || 3, extraZoom: 4,
    maxLabels: 4, minArea: 2, distance: 2, regionale: false, officielle: false };
}

function styleLangue(feature) {
  var props = feature.properties || {};
  var zoom = carte && carte.getZoom ? carte.getZoom() : SEUIL_LANGUES;
  return {
    color: props.couleur || "#1565c0",
    weight: props.approximatif && zoom < 5 ? 1.6 : 1.1,
    opacity: 0.9,
    fillColor: props.couleur || "#1565c0",
    // À zoom élevé, les grandes zones restent discrètes pour laisser la
    // place aux zones régionales et à leurs étiquettes.
    fillOpacity: props.approximatif
      ? (zoom >= 6 ? 0.10 : 0.16) : (zoom >= 4 ? 0.035 : 0.07),
    dashArray: props.approximatif ? "5 4" : null
  };
}

function polygonsLangue(geometry) {
  if (!geometry) { return []; }
  if (geometry.type === "Polygon") { return [geometry.coordinates]; }
  if (geometry.type === "MultiPolygon") { return geometry.coordinates; }
  return [];
}

function normaliserLongitude(lon) {
  return ((lon + 180) % 360 + 360) % 360 - 180;
}

// Aire approximative, centroïde et axe principal d'un polygone. Les longitudes
// sont dépliées aux antimeridian pour ne pas produire de centroïde aberrant.
function metricsPolygone(polygon) {
  var ring = polygon && polygon[0] ? polygon[0] : [];
  if (ring.length < 3) { return null; }
  var points = [];
  var previous = null;
  var offset = 0;
  var sumLat = 0;
  var i;
  for (i = 0; i < ring.length; i++) {
    var lon = Number(ring[i][0]);
    var lat = Number(ring[i][1]);
    if (!isFinite(lon) || !isFinite(lat)) { continue; }
    if (previous !== null && Math.abs(lon - previous) > 180) {
      offset += lon - previous > 0 ? -360 : 360;
    }
    points.push([lon + offset, lat]);
    previous = lon;
    sumLat += lat;
  }
  if (points.length < 3) { return null; }
  var meanLat = sumLat / points.length;
  var cosLat = Math.cos(meanLat * Math.PI / 180);
  if (Math.abs(cosLat) < 0.01) { cosLat = 0.01; }
  var area2 = 0;
  var centroidX = 0;
  var centroidY = 0;
  var meanX = 0;
  var meanY = 0;
  for (i = 0; i < points.length; i++) {
    meanX += points[i][0] * cosLat;
    meanY += points[i][1];
  }
  meanX /= points.length;
  meanY /= points.length;
  for (i = 0; i < points.length; i++) {
    var next = (i + 1) % points.length;
    var x1 = points[i][0] * cosLat;
    var y1 = points[i][1];
    var x2 = points[next][0] * cosLat;
    var y2 = points[next][1];
    var cross = x1 * y2 - x2 * y1;
    area2 += cross;
    centroidX += (x1 + x2) * cross;
    centroidY += (y1 + y2) * cross;
  }
  var centroid;
  if (Math.abs(area2) > 0.00000001) {
    centroid = [centroidX / (3 * area2) / cosLat, centroidY / (3 * area2)];
  } else {
    centroid = [meanX / cosLat, meanY];
  }
  var covXX = 0;
  var covYY = 0;
  var covXY = 0;
  for (i = 0; i < points.length; i++) {
    var dx = points[i][0] * cosLat - meanX;
    var dy = points[i][1] - meanY;
    covXX += dx * dx;
    covYY += dy * dy;
    covXY += dx * dy;
  }
  var angle = 0.5 * Math.atan2(2 * covXY, covXX - covYY) * 180 / Math.PI;
  // Conserver l'axe réel du polygone, sans le plafonner à ±45° : le
  // plafonnement déformait l'orientation des zones diagonales ou
  // verticales. La normalisation à ±90° évite un texte à l'envers.
  angle = ((angle + 90) % 180 + 180) % 180 - 90;
  return {
    area: Math.abs(area2) / 2,
    lon: normaliserLongitude(centroid[0]),
    lat: centroid[1],
    angle: Math.round(angle * 10) / 10,
    // Conserver le polygone source : le layout écran devra vérifier que
    // tout le libellé régional reste dans cette géométrie.
    polygone: polygon
  };
}

function polygonesAvecMetrics(feature) {
  if (feature._mpplPolygons) { return feature._mpplPolygons; }
  var polygons = [];
  polygonsLangue(feature.geometry).forEach(function (polygon) {
    var metric = metricsPolygone(polygon);
    if (metric) { polygons.push({ polygon: polygon, metric: metric }); }
  });
  feature._mpplPolygons = polygons;
  return polygons;
}

function metricsFeature(feature) {
  return polygonesAvecMetrics(feature).map(function (item) {
    return item.metric;
  }).sort(function (a, b) { return b.area - a.area; });
}

// Test point-dans-polygone en coordonnées longitude/latitude. Les
// longitudes sont rapprochées de la requête pour les polygones qui
// franchissent l'antiméridien.
function pointDansPolygone(lat, lon, polygon) {
  if (!polygon || !polygon.length || !polygon[0]
      || polygon[0].length < 3
      || !isFinite(Number(lat)) || !isFinite(Number(lon))) {
    return false;
  }
  var numeroLat = Number(lat);
  var numeroLon = Number(lon);
  function ringContient(ring) {
    if (!ring || ring.length < 3) { return false; }
    var inside = false;
    for (var i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      var xi = Number(ring[i][0]);
      var yi = Number(ring[i][1]);
      var xj = Number(ring[j][0]);
      var yj = Number(ring[j][1]);
      if (!isFinite(xi) || !isFinite(yi) || !isFinite(xj) || !isFinite(yj)) {
        continue;
      }
      // Rapprocher chaque sommet de la requête pour les polygones qui
      // franchissent l'antiméridien.
      if (xi - numeroLon > 180) { xi -= 360; }
      if (xi - numeroLon < -180) { xi += 360; }
      if (xj - numeroLon > 180) { xj -= 360; }
      if (xj - numeroLon < -180) { xj += 360; }
      var croise = ((yi > numeroLat) !== (yj > numeroLat)) &&
        (numeroLon < (xj - xi) * (numeroLat - yi) / (yj - yi) + xi);
      if (croise) { inside = !inside; }
    }
    return inside;
  }
  if (!ringContient(polygon[0])) { return false; }
  // Un centroïde dans un trou ne doit pas recevoir d'étiquette.
  for (var i = 1; i < polygon.length; i++) {
    if (ringContient(polygon[i])) { return false; }
  }
  return true;
}

function polygoneContientPoint(feature, lat, lon) {
  return polygonesAvecMetrics(feature).some(function (item) {
    return pointDansPolygone(lat, lon, item.polygon);
  });
}

function itemContenantPoint(feature, lat, lon) {
  var items = polygonesAvecMetrics(feature);
  for (var i = 0; i < items.length; i++) {
    if (pointDansPolygone(lat, lon, items[i].polygon)) { return items[i]; }
  }
  return null;
}

// Retrouve un point intérieur même pour un polygone concave dont le
// centroïde est extérieur. Les candidats sont priorisés près du centroïde.
function pointInterieurPolygone(polygon, metric) {
  var ring = polygon && polygon[0] ? polygon[0] : [];
  if (!ring.length) { return null; }
  if (metric && pointDansPolygone(metric.lat, metric.lon, polygon)) {
    return { lat: metric.lat, lon: metric.lon };
  }
  var minLat = Infinity, maxLat = -Infinity;
  var minLon = Infinity, maxLon = -Infinity;
  var i;
  for (i = 0; i < ring.length; i++) {
    var lon = Number(ring[i][0]);
    var lat = Number(ring[i][1]);
    if (!isFinite(lon) || !isFinite(lat)) { continue; }
    minLon = Math.min(minLon, lon); maxLon = Math.max(maxLon, lon);
    minLat = Math.min(minLat, lat); maxLat = Math.max(maxLat, lat);
  }
  if (!isFinite(minLat) || !isFinite(minLon)) { return null; }
  var candidats = [];
  if (metric) {
    for (i = 0; i < ring.length; i++) {
      [0.25, 0.5, 0.75].forEach(function (ratio) {
        candidats.push({
          lat: metric.lat + (Number(ring[i][1]) - metric.lat) * ratio,
          lon: metric.lon + (Number(ring[i][0]) - metric.lon) * ratio
        });
      });
    }
  }
  for (var ix = 1; ix <= 5; ix++) {
    for (var iy = 1; iy <= 5; iy++) {
      candidats.push({
        lat: minLat + (maxLat - minLat) * iy / 6,
        lon: minLon + (maxLon - minLon) * ix / 6
      });
    }
  }
  if (metric) {
    candidats.sort(function (a, b) {
      return distanceLangue(a.lat, a.lon, metric.lat, metric.lon)
        - distanceLangue(b.lat, b.lon, metric.lat, metric.lon);
    });
  }
  for (i = 0; i < candidats.length; i++) {
    if (pointDansPolygone(candidats[i].lat, candidats[i].lon, polygon)) {
      return candidats[i];
    }
  }
  return null;
}

// Ancre principale : privilégie le centroïde du plus grand polygone quand
// il est intérieur, puis un point intérieur de ce polygone. L'ancre existante
// n'est utilisée qu'en dernier recours, pour ne pas sortir du polygone principal.
function ancrageDansPolygonePrincipal(feature, lat, lon) {
  var items = polygonesAvecMetrics(feature).slice().sort(function (a, b) {
    return b.metric.area - a.metric.area;
  });
  var principal = items.length ? items[0] : null;
  if (principal && pointDansPolygone(
      principal.metric.lat, principal.metric.lon, principal.polygon)) {
    return principal.metric;
  }
  if (principal) {
    var interieur = pointInterieurPolygone(principal.polygon, principal.metric);
    if (interieur) {
      return {
        lat: interieur.lat, lon: interieur.lon,
        angle: principal.metric.angle, area: principal.metric.area,
        polygone: principal.polygon
      };
    }
  }
  if (lat != null && lon != null) {
    var numeroLat = Number(lat);
    var numeroLon = Number(lon);
    var props = feature.properties || {};
    var regionale = langueEstRegionale(props) || langueEstInsulaire(props);
    // Pour une langue régionale, l'ancre existante doit aussi être dans le
    // polygone principal : un polygone secondaire ne suffit pas.
    if (principal && pointDansPolygone(
        numeroLat, numeroLon, principal.polygon)) {
      return {
        lat: numeroLat, lon: numeroLon,
        angle: principal.metric.angle, area: principal.metric.area,
        polygone: principal.polygon
      };
    }
    if (!regionale) {
      // Les langues officielles conservent leur repli historique sur une
      // ancre existante, y compris sur une partie discontinue.
      var contenant = itemContenantPoint(feature, numeroLat, numeroLon);
      if (contenant) {
        return {
          lat: numeroLat, lon: numeroLon,
          angle: contenant.metric.angle, area: contenant.metric.area,
          polygone: contenant.polygon
        };
      }
    }
  }
  // Ne jamais retomber sur un centroïde extérieur au polygone principal :
  // ce repli pourrait faire déborder les libellés régionaux.
  return null;
}

// Pour un groupe officiel multi-pays, conserver une ancre par territoire,
// sans remplacer toutes les ancres par le centroïde du groupe.
function ancreTerritoire(feature, lat, lon) {
  var numeroLat = Number(lat);
  var numeroLon = Number(lon);
  var contenant = itemContenantPoint(feature, numeroLat, numeroLon);
  if (contenant) {
    return { lat: numeroLat, lon: numeroLon,
      angle: contenant.metric.angle, polygone: contenant.polygon };
  }
  var proche = metriqueProche(feature, numeroLat, numeroLon);
  if (proche) {
    var items = polygonesAvecMetrics(feature);
    var itemProche = null;
    for (var i = 0; i < items.length; i++) {
      if (items[i].metric === proche) { itemProche = items[i]; break; }
    }
    var interieur = itemProche
      ? pointInterieurPolygone(itemProche.polygon, itemProche.metric) : null;
    return {
      lat: interieur ? interieur.lat : proche.lat,
      lon: interieur ? interieur.lon : proche.lon,
      angle: proche.angle,
      polygone: itemProche ? itemProche.polygon : proche.polygone
    };
  }
  return { lat: numeroLat, lon: numeroLon, angle: 0, polygone: null };
}

// À bas zoom, seuls les polygones suffisamment grands sont conservés. Cela
// évite de dessiner plusieurs milliers de communes au niveau mondial.
function zoomPolygone(props, config, metric) {
  if (langueEstInsulaire(props)) {
    return metric.area >= 0.01 ? 5 : 6;
  }
  if (config.regionale) {
    if (metric.area >= 0.5) { return 3; }
    if (metric.area >= 0.08) { return 4; }
    if (metric.area >= 0.01) { return 5; }
    return 6;
  }
  if (metric.area >= 2) { return 2; }
  if (metric.area >= 0.5) { return 3; }
  if (metric.area >= 0.05) { return 4; }
  if (metric.area >= 0.005) { return 5; }
  return 6;
}

function popupLangue(feature) {
  var p = feature.properties || {};
  var pays = Array.isArray(p.pays) ? p.pays.map(function (pays) {
    return pays.nom;
  }).join(", ") : "";
  return "<strong>" + esc(p.label || p.natif || p.nom) + "</strong><br>" +
    esc(p.nom) + (pays ? "<br><span class=\"muted\">" + esc(pays) + "</span>" : "") +
    "<br><span class=\"muted\">" +
    esc(p.approximatif
      ? "Contour simplifié et approximatif"
      : "Langues officielles CLDR, contours Natural Earth") + "</span>";
}

// Un layer-group par langue, avec un layer par polygone : Leaflet peut ainsi
// masquer individuellement les petites géométries selon le zoom.
function creerGeoLangue(feature, config) {
  var geo = L.layerGroup();
  var polygons = [];
  polygonesAvecMetrics(feature).forEach(function (item) {
    var latlngs = item.polygon.map(function (ring) {
      return ring.map(function (coord) {
        return [Number(coord[1]), Number(coord[0])];
      });
    });
    var layer = L.polygon(latlngs, styleLangue(feature));
    layer.bindPopup(popupLangue(feature));
    polygons.push({
      layer: layer,
      metric: item.metric,
      emprise: layer.getBounds(),
      minZoom: zoomPolygone(feature.properties || {}, config, item.metric)
    });
  });
  return { geo: geo, polygons: polygons };
}

function distanceLangue(aLat, aLon, bLat, bLon) {
  var meanLat = (aLat + bLat) / 2 * Math.PI / 180;
  var dx = (aLon - bLon) * Math.cos(meanLat);
  var dy = aLat - bLat;
  return Math.sqrt(dx * dx + dy * dy);
}

function angleLabel(feature, lat, lon) {
  var plusProche = null;
  var distanceMin = Infinity;
  polygonesAvecMetrics(feature).forEach(function (item) {
    var distance = distanceLangue(lat, lon, item.metric.lat, item.metric.lon);
    if (distance < distanceMin) {
      distanceMin = distance;
      plusProche = item.metric;
    }
  });
  return plusProche ? plusProche.angle : 0;
}

function nomLabelLangue(props) {
  return props.label || props.natif || props.nom || props.code;
}

function metriqueProche(feature, lat, lon) {
  var plusProche = null;
  var distanceMin = Infinity;
  polygonesAvecMetrics(feature).forEach(function (item) {
    var distance = distanceLangue(lat, lon, item.metric.lat, item.metric.lon);
    if (distance < distanceMin) {
      distanceMin = distance;
      plusProche = item.metric;
    }
  });
  return plusProche;
}

function zoomLabelPays(metric, config) {
  if (!metric) { return config.labelMin; }
  if (!config.officielle) { return config.labelMin; }
  // Les grands pays sont nommés plus tôt ; les micro-territoires attendent
  // un zoom où leur contour est lisible.
  if (metric.area >= 2) { return 3; }
  if (metric.area >= 0.5) { return 4; }
  if (metric.area >= 0.05) { return 5; }
  return 6;
}

function specsLabels(feature, config, order) {
  var props = feature.properties || {};
  var metrics = metricsFeature(feature);
  var specs = [];
  var nom = nomLabelLangue(props);
  var regionale = config.regionale || langueEstInsulaire(props);

  if (config.officielle && Array.isArray(props.pays)) {
    // Une ancre par territoire évite qu'un groupe de plusieurs pays
    // produise une étiquette unique au mauvais endroit (ex. Brésil).
    // Les langues officielles restent horizontales, même si l'axe du
    // polygone est diagonal.
    props.pays.forEach(function (pays) {
      if (pays.label_lat == null || pays.label_lon == null) { return; }
      var ancre = ancreTerritoire(feature, pays.label_lat, pays.label_lon);
      var metric = metriqueProche(feature, ancre.lat, ancre.lon);
      specs.push({
        code: props.code,
        pays: pays.code,
        nom: nom,
        lat: ancre.lat,
        lon: ancre.lon,
        minZoom: zoomLabelPays(metric, config),
        angle: 0,
        regionale: false,
        polygone: ancre.polygone || null,
        principal: true,
        priorite: 1,
        order: order
      });
    });
    // Les ancres pays suffisent pour les groupes multi-territoires : pas de
    // second label calculé sur le centroïde du groupe, qui pourrait atterrir
    // dans un pays voisin.
    return specs;
  }

  var mainZoom = regionale ? config.labelMin : (props.zoom_label || config.labelMin);
  var ancre = ancrageDansPolygonePrincipal(feature, props.label_lat, props.label_lon);
  if (ancre) {
    specs.push({
      code: props.code,
      nom: nom,
      lat: ancre.lat,
      lon: ancre.lon,
      minZoom: mainZoom,
      // L'angle géographique (nord vers le haut) doit être inversé en
      // coordonnées écran (y vers le bas) pour orienter correctement l'arc.
      angle: regionale ? -ancre.angle : 0,
      regionale: regionale,
      polygone: ancre.polygone || null,
      principal: true,
      priorite: regionale ? 0 : 1,
      order: order
    });
  }
  if (regionale) {
    // Chaque partie discontinue significant peut porter son propre libellé.
    // Le confinement écran vérifié plus bas garantit que ce libellé reste
    // dans SON polygone, y compris après un déplacement de la carte.
    var itemsRegionales = polygonesAvecMetrics(feature).slice().sort(function (a, b) {
      return b.metric.area - a.metric.area;
    });
    itemsRegionales.forEach(function (item) {
      if (specs.length >= config.maxLabels
          || (ancre && item.polygon === ancre.polygone)
          || item.metric.area < config.minArea) { return; }
      var interieur = pointInterieurPolygone(item.polygon, item.metric);
      if (!interieur) { return; }
      var principalRegional = specs.length === 0;
      specs.push({
        code: props.code,
        nom: nom,
        lat: interieur.lat,
        lon: interieur.lon,
        minZoom: zoomPolygone(props, config, item.metric),
        angle: -item.metric.angle,
        regionale: true,
        polygone: item.polygon,
        principal: principalRegional,
        priorite: principalRegional ? 0 : 2,
        order: order
      });
    });
    return specs;
  }
  // Les grandes parties discontinues non régionales peuvent recevoir un
  // second label seulement à zoom élevé. Les micro-polygones sont ignorés.
  for (var i = 0; i < metrics.length && specs.length < config.maxLabels; i++) {
    var metric = metrics[i];
    if (metric.area < config.minArea) { continue; }
    var proche = specs.some(function (spec) {
      return distanceLangue(spec.lat, spec.lon, metric.lat, metric.lon) < config.distance;
    });
    if (proche) { continue; }
    specs.push({
      code: props.code,
      nom: nom,
      lat: metric.lat,
      lon: metric.lon,
      minZoom: config.extraZoom,
      angle: regionale ? -metric.angle : 0,
      regionale: regionale,
      polygone: metric.polygone || null,
      principal: false,
      priorite: 2,
      order: order
    });
  }
  return specs;
}

var langueSvgSequence = 0;

// Les langues régionales sont composées en SVG avec textPath : la courbe
// suit réellement l'axe du polygone, contrairement à une rotation CSS
// qui fait seulement pencher une ligne droite.
function svgLabelCourbe(spec) {
  var nom = String(spec.nom || "");
  // Dimensionner la zone sur le texte réel plutôt que sur une largeur
  // minimale de 96 px, qui faisait déborder les petits libellés.
  var largeur = Math.max(72, nom.length * 8 + 24);
  var hauteur = 42;
  var id = "langue-courbe-" + (++langueSvgSequence);
  var chemin = "M 5 32 Q " + (largeur / 2) + " 5 " + (largeur - 5) + " 32";
  return '<svg class="label-langue-svg" width="' + largeur + '" height="' + hauteur +
    '" viewBox="0 0 ' + largeur + ' ' + hauteur + '" aria-hidden="true">' +
    '<defs><path id="' + id + '" d="' + chemin + '"/></defs>' +
    '<text><textPath href="#' + id + '" startOffset="50%" text-anchor="middle">' +
    esc(nom) + '</textPath></text></svg>';
}

function creerMarqueursLabels(specs) {
  specs.forEach(function (spec) {
    var regionale = !!spec.regionale;
    var classes = "label-langue " +
      (regionale ? "label-langue-regionale" : "label-langue-officielle") + " " +
      (spec.principal ? "label-langue-principal" : "label-langue-secondaire");
    var contenu = regionale ? svgLabelCourbe(spec) : esc(spec.nom);
    var style = regionale ? ' style="--langue-angle:' + spec.angle + 'deg"' : "";
    var html = '<span class="' + classes + '" data-langue="' + esc(spec.code) + '"' +
      style + '>' + contenu + '</span>';
    if (regionale) { spec.emprise = emprisePolygone(spec.polygone); }
    var marker = L.marker([spec.lat, spec.lon], {
      icon: L.divIcon({ className: "langue-label-ancre", html: html, iconSize: [1, 1] }),
      interactive: false,
      keyboard: false,
      title: spec.nom
    });
    spec.marker = marker;
    coucheLangues.addLayer(marker);
    marker.setOpacity(0);
    languesLabels.push(spec);
  });
}

function enregistrerLangues(data) {
  languesEntites = [];
  languesLabels = [];
  languesCatalogue = data.metadata && Array.isArray(data.metadata.langues_prises_en_charge)
    ? data.metadata.langues_prises_en_charge : [];
  data.features.forEach(function (feature, index) {
    var props = feature.properties || {};
    var config = configLangue(props);
    var cree = creerGeoLangue(feature, config);
    var emprise = L.latLngBounds();
    cree.polygons.forEach(function (polygone) {
      emprise.extend(polygone.emprise);
    });
    var entite = {
      feature: feature,
      config: config,
      geo: cree.geo,
      polygons: cree.polygons,
      emprise: emprise,
      order: index
    };
    languesEntites.push(entite);
    var specs = specsLabels(feature, config, index);
    specs.forEach(function (spec) { spec.entite = entite; });
    creerMarqueursLabels(specs);
  });
  dedupliquerLabelsLangues();
}

// Une même langue sur deux entités contiguës ne doit pas produire deux
// étiquettes proches. On compare le code ou le nom normalisé, puis les
// emprises et la distance : les zones lointaines conservent leurs labels.
function cleLangueSpec(spec) {
  return String(spec.nom || spec.code || "").trim().toLowerCase();
}

function memeLangueSpec(a, b) {
  return (a.code && b.code && a.code === b.code) ||
    (cleLangueSpec(a) && cleLangueSpec(a) === cleLangueSpec(b));
}

function entitesLanguesContigues(a, b) {
  if (!a.entite || !b.entite || a.entite === b.entite
      || !a.entite.emprise || !b.entite.emprise) {
    return false;
  }
  if (!a.entite.emprise.intersects(b.entite.emprise)) { return false; }
  var distance = distanceLangue(a.lat, a.lon, b.lat, b.lon);
  var limite = (a.regionale || b.regionale) ? 1.5 : 3;
  return distance <= limite;
}

function dedupliquerLabelsLangues() {
  var tries = languesLabels.slice().sort(function (a, b) {
    return a.priorite - b.priorite || a.order - b.order;
  });
  var gardes = [];
  tries.forEach(function (spec) {
    spec.doublon = false;
    var doublon = gardes.some(function (garde) {
      return memeLangueSpec(spec, garde) && entitesLanguesContigues(spec, garde);
    });
    if (doublon) {
      spec.doublon = true;
      spec.marker.setOpacity(0);
    } else {
      gardes.push(spec);
    }
  });
}

function langueCoucheVisible(layer, visible) {
  if (visible) {
    if (!coucheLangues.hasLayer(layer)) { coucheLangues.addLayer(layer); }
  } else if (coucheLangues.hasLayer(layer)) {
    coucheLangues.removeLayer(layer);
  }
}

function rectanglesSeTouchent(a, b) {
  return a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
}

function pointDansRingEcran(x, y, ring) {
  var inside = false;
  for (var i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    var xi = ring[i][0], yi = ring[i][1];
    var xj = ring[j][0], yj = ring[j][1];
    var croise = ((yi > y) !== (yj > y)) &&
      (x < (xj - xi) * (y - yi) / (yj - yi) + xi);
    if (croise) { inside = !inside; }
  }
  return inside;
}

function pointDansPolygoneEcran(x, y, polygon) {
  if (!polygon || !polygon.length || !pointDansRingEcran(x, y, polygon[0])) {
    return false;
  }
  // Les trous du polygone ne doivent pas recevoir de libellé.
  for (var i = 1; i < polygon.length; i++) {
    if (pointDansRingEcran(x, y, polygon[i])) { return false; }
  }
  return true;
}

function polygoneEcranPourLabel(spec) {
  if (!spec.polygone || !carte.latLngToContainerPoint) { return null; }
  try {
    return spec.polygone.map(function (ring) {
      return ring.map(function (coord) {
        var point = carte.latLngToContainerPoint(
          [Number(coord[1]), Number(coord[0])]);
        return [point.x, point.y];
      });
    });
  } catch (e) { return null; }
}

function emprisePolygone(polygone) {
  if (!polygone) { return null; }
  var emprise = L.latLngBounds();
  polygone.forEach(function (ring) {
    ring.forEach(function (coord) {
      emprise.extend([Number(coord[1]), Number(coord[0])]);
    });
  });
  return emprise;
}

function rectangleDansCarte(rect, mapRect) {
  return !mapRect || !mapRect.width || !mapRect.height || (
    rect.left >= mapRect.left + 2 && rect.right <= mapRect.right - 2
    && rect.top >= mapRect.top + 2 && rect.bottom <= mapRect.bottom - 2);
}

// Intersection d'un segment avec le rectangle axe-aligné du label.
// Utilisée pour détecter aussi les bords concaves qu'un simple échantillonnage
// de quelques points pourrait laisser passer.
function segmentIntersectRectangle(x1, y1, x2, y2, rect) {
  var dx = x2 - x1;
  var dy = y2 - y1;
  var p = [-dx, dx, -dy, dy];
  var q = [x1 - rect.left, rect.right - x1,
    y1 - rect.top, rect.bottom - y1];
  var t0 = 0;
  var t1 = 1;
  for (var i = 0; i < 4; i++) {
    if (p[i] === 0) {
      if (q[i] < 0) { return false; }
    } else {
      var r = q[i] / p[i];
      if (p[i] < 0) {
        if (r > t1) { return false; }
        if (r > t0) { t0 = r; }
      } else {
        if (r < t0) { return false; }
        if (r < t1) { t1 = r; }
      }
    }
  }
  return true;
}

// Le rectangle axe-aligné du label doit être entièrement contenu dans le
// polygone projeté. Les coins sont testés contre les trous et aucune arête
// du polygone ne doit traverser le rectangle : cela garantit aussi le cas
// concave, contrairement à une grille de points approximative.
function rectangleDansPolygone(rect, spec, mapRect, polygonProj) {
  var polygon = polygonProj || polygoneEcranPourLabel(spec);
  if (!polygon || !mapRect) { return true; }
  var rectangle = {
    // Agrandir la boîte de sécurité : la réduire pourrait au contraire
    // laisser passer un libellé qui déborde d'un bord du polygone.
    left: rect.left - mapRect.left - 2,
    right: rect.right - mapRect.left + 2,
    top: rect.top - mapRect.top - 2,
    bottom: rect.bottom - mapRect.top + 2
  };
  if (rectangle.right <= rectangle.left
      || rectangle.bottom <= rectangle.top) { return false; }
  var coins = [
    [rectangle.left, rectangle.top], [rectangle.right, rectangle.top],
    [rectangle.right, rectangle.bottom], [rectangle.left, rectangle.bottom]
  ];
  for (var i = 0; i < coins.length; i++) {
    if (!pointDansPolygoneEcran(coins[i][0], coins[i][1], polygon)) {
      return false;
    }
  }
  for (var ir = 0; ir < polygon.length; ir++) {
    var ring = polygon[ir];
    for (var ij = 0, ik = ring.length - 1; ij < ring.length; ik = ij++) {
      var x1 = ring[ik][0], y1 = ring[ik][1];
      var x2 = ring[ij][0], y2 = ring[ij][1];
      // Une arête dont la boîte englobante ne touche pas le rectangle ne
      // peut pas l'intersecter. Ce tri rapide est important pour les grands
      // polygones dissous, pendant les déplacements de la carte.
      if (Math.max(x1, x2) < rectangle.left
          || Math.min(x1, x2) > rectangle.right
          || Math.max(y1, y2) < rectangle.top
          || Math.min(y1, y2) > rectangle.bottom) { continue; }
      if (segmentIntersectRectangle(x1, y1, x2, y2, rectangle)) {
        return false;
      }
    }
  }
  return true;
}

// Essaie l'axe du polygone puis un repli horizontal, à plusieurs échelles.
function essayerRenduRegional(spec, label, angleInitial, mapRect, polygonProj) {
  var angles = angleInitial === 0 ? [0] : [angleInitial, 0];
  var echelles = [1, 0.85, 0.7];
  for (var ia = 0; ia < angles.length; ia++) {
    for (var ie = 0; ie < echelles.length; ie++) {
      label.style.setProperty("--langue-angle", angles[ia] + "deg");
      label.style.transform = "translate(-50%, -50%) rotate(" +
        angles[ia] + "deg) scale(" + echelles[ie] + ")";
      if (rectangleDansPolygone(label.getBoundingClientRect(), spec, mapRect,
          polygonProj)) {
        return true;
      }
    }
  }
  return false;
}

// Place le libellé régional dans l'intersection du polygone et de la carte.
// L'ancre géographique reste fixe : seul le span est décalé, ce qui permet de
// garder le libellé visible même lorsque l'ancre sort de l'emprise.
function ajusterLabelRegionalDansPolygone(spec, label, mapRect) {
  if (!spec.regionale || !spec.polygone || !mapRect) { return true; }
  var angleInitial = Number(spec.angle) || 0;
  var polygon = polygoneEcranPourLabel(spec);
  var ancre = carte.latLngToContainerPoint
    ? carte.latLngToContainerPoint([spec.lat, spec.lon])
    : { x: mapRect.width / 2, y: mapRect.height / 2 };
  var visible = {
    left: 2, top: 2,
    right: mapRect.width - 2, bottom: mapRect.height - 2
  };
  label.style.left = "0px";
  label.style.top = "0px";
  label.style.setProperty("--langue-angle", angleInitial + "deg");
  if (!polygon || !polygon.length || visible.right <= visible.left
      || visible.bottom <= visible.top) {
    label.style.removeProperty("transform");
    return false;
  }

  function essayerPosition(candidat) {
    label.style.left = (candidat.x - ancre.x) + "px";
    label.style.top = (candidat.y - ancre.y) + "px";
    if (!essayerRenduRegional(spec, label, angleInitial, mapRect, polygon)) {
      return false;
    }
    return rectangleDansCarte(label.getBoundingClientRect(), mapRect);
  }

  // Conserver la position d'origine dès qu'elle est lisible et visible.
  if (ancre.x >= visible.left && ancre.x <= visible.right
      && ancre.y >= visible.top && ancre.y <= visible.bottom
      && essayerPosition(ancre)) { return true; }

  var ring = polygon[0] || [];
  var minX = Infinity, maxX = -Infinity;
  var minY = Infinity, maxY = -Infinity;
  ring.forEach(function (point) {
    minX = Math.min(minX, point[0]); maxX = Math.max(maxX, point[0]);
    minY = Math.min(minY, point[1]); maxY = Math.max(maxY, point[1]);
  });
  minX = Math.max(visible.left, minX);
  maxX = Math.min(visible.right, maxX);
  minY = Math.max(visible.top, minY);
  maxY = Math.min(visible.bottom, maxY);
  if (maxX <= minX || maxY <= minY) {
    label.style.removeProperty("transform");
    return false;
  }

  var cible = {
    x: Math.max(visible.left, Math.min(visible.right, ancre.x)),
    y: Math.max(visible.top, Math.min(visible.bottom, ancre.y))
  };
  var candidats = [];
  function ajouter(x, y) {
    if (x < visible.left || x > visible.right || y < visible.top || y > visible.bottom) {
      return;
    }
    if (!pointDansPolygoneEcran(x, y, polygon)) { return; }
    if (candidats.some(function (c) {
      return Math.abs(c.x - x) < 0.01 && Math.abs(c.y - y) < 0.01;
    })) { return; }
    candidats.push({ x: x, y: y });
  }
  ajouter(cible.x, cible.y);
  ajouter((minX + maxX) / 2, (minY + maxY) / 2);
  // La grille est limitée à la partie visible : un polygone immense dont
  // l'ancre est hors écran ne fait pas échouer le placement.
  for (var ix = 1; ix <= 9; ix++) {
    for (var iy = 1; iy <= 9; iy++) {
      ajouter(minX + (maxX - minX) * ix / 10,
        minY + (maxY - minY) * iy / 10);
    }
  }
  candidats.sort(function (a, b) {
    var da = (a.x - cible.x) * (a.x - cible.x)
      + (a.y - cible.y) * (a.y - cible.y);
    var db = (b.x - cible.x) * (b.x - cible.x)
      + (b.y - cible.y) * (b.y - cible.y);
    return da - db;
  });
  for (var ic = 0; ic < candidats.length; ic++) {
    if (essayerPosition(candidats[ic])) { return true; }
  }
  label.style.left = "0px";
  label.style.top = "0px";
  label.style.removeProperty("transform");
  label.style.setProperty("--langue-angle", angleInitial + "deg");
  return false;
}

function layoutEtiquettesLangues(candidats) {
  var occupees = [];
  var mapElement = carte.getContainer && carte.getContainer();
  var mapRect = mapElement && mapElement.getBoundingClientRect
    ? mapElement.getBoundingClientRect() : null;
  var tries = candidats.slice().sort(function (a, b) {
    return a.priorite - b.priorite || a.order - b.order;
  });
  tries.forEach(function (spec) {
    var marker = spec.marker;
    var element = marker.getElement && marker.getElement();
    var label = element && element.querySelector(".label-langue");
    if (!label) {
      marker.setOpacity(0);
      return;
    }
    if (!ajusterLabelRegionalDansPolygone(spec, label, mapRect)) {
      marker.setOpacity(0);
      return;
    }
    var rect = label.getBoundingClientRect();
    if (!rect.width || !rect.height) {
      marker.setOpacity(0);
      return;
    }
    if (mapRect && mapRect.width > 0 && (
        rect.left < mapRect.left + 2 || rect.right > mapRect.right - 2
        || rect.top < mapRect.top + 2 || rect.bottom > mapRect.bottom - 2)) {
      marker.setOpacity(0);
      return;
    }
    var pad = 4;
    var rectangle = {
      left: rect.left - pad, right: rect.right + pad,
      top: rect.top - pad, bottom: rect.bottom + pad
    };
    var collision = occupees.some(function (autre) {
      return rectanglesSeTouchent(rectangle, autre);
    });
    if (collision) {
      marker.setOpacity(0);
      return;
    }
    occupees.push(rectangle);
    marker.setOpacity(1);
  });
}

function planifierLayoutLangues(candidats) {
  langueLayoutCandidats = candidats;
  if (langueLayoutEnAttente) { return; }
  langueLayoutEnAttente = true;
  var executer = function () {
    langueLayoutEnAttente = false;
    layoutEtiquettesLangues(langueLayoutCandidats || []);
  };
  if (window.requestAnimationFrame) {
    window.requestAnimationFrame(executer);
  } else {
    setTimeout(executer, 0);
  }
}

function majCandidatsLangues() {
  var actif = carte.hasLayer(coucheLangues);
  var zoom = carte.getZoom();
  var bounds = carte.getBounds();
  var candidats = [];
  languesLabels.forEach(function (spec) {
    var dansEmprise = spec.regionale
      ? spec.emprise && spec.emprise.isValid() && bounds.intersects(spec.emprise)
      : bounds.contains([spec.lat, spec.lon]);
    var eligible = actif && !spec.doublon && zoom >= spec.minZoom && dansEmprise;
    if (eligible) {
      if (!coucheLangues.hasLayer(spec.marker)) { coucheLangues.addLayer(spec.marker); }
      // Rester invisible pendant le calcul de confinement ; le layout
      // réaffichera le marqueur seulement si tout le libellé tient dedans.
      spec.marker.setOpacity(0);
      candidats.push(spec);
    } else {
      spec.marker.setOpacity(0);
    }
  });
  planifierLayoutLangues(candidats);
}

function majRenduLangues() {
  var actif = carte.hasLayer(coucheLangues);
  var zoom = carte.getZoom();
  var toggle = document.getElementById("toggle-zones-langues");
  if (toggle) { toggle.checked = actif; }
  languesEntites.forEach(function (entite) {
    var visible = actif && zoom >= entite.config.geoMin;
    langueCoucheVisible(entite.geo, visible);
    entite.polygons.forEach(function (polygone) {
      var polygoneVisible = visible && zoom >= polygone.minZoom;
      if (polygoneVisible) {
        if (!entite.geo.hasLayer(polygone.layer)) {
          entite.geo.addLayer(polygone.layer);
        }
        polygone.layer.setStyle(styleLangue(entite.feature));
      } else if (entite.geo.hasLayer(polygone.layer)) {
        entite.geo.removeLayer(polygone.layer);
      }
    });
  });
  majCandidatsLangues();
  majLegendeLangues();
}

function langueEstPriseEnCharge(props, catalogue) {
  var codes = Array.isArray(props.codes) && props.codes.length
    ? props.codes : [props.code];
  if (!catalogue.length) { return true; }
  // La légende ne présente que des items entièrement pris en charge.
  // Les co-officialités contenant une langue (nd) restent sur la carte,
  // mais leur item complet n'apparaît pas dans cette légende.
  return codes.every(function (code) {
    return catalogue.indexOf(code) >= 0;
  });
}

function langueVisibleDansEmprise(entite, bounds, zoom) {
  if (!entite.emprise || !entite.emprise.isValid()
      || !bounds.intersects(entite.emprise)) { return false; }
  return entite.polygons.some(function (polygone) {
    return zoom >= polygone.minZoom && polygone.emprise
      && bounds.intersects(polygone.emprise);
  });
}

function majLegendeLangues() {
  var conteneur = document.getElementById("langues-legende");
  if (!conteneur) { return; }
  conteneur.innerHTML = "";
  var actif = carte.hasLayer(coucheLangues);
  var bounds = carte.getBounds();
  var zoom = carte.getZoom();
  var visibles = 0;
  if (actif) {
    languesEntites.forEach(function (entite) {
      var p = entite.feature.properties || {};
      var libelle = nomLabelLangue(p);
      // Aucun item (nd), même dans une co-officialité mixte.
      if (libelle.indexOf("(nd)") >= 0
          || !langueEstPriseEnCharge(p, languesCatalogue)
          || !langueVisibleDansEmprise(entite, bounds, zoom)) { return; }
      var puce = document.createElement("span");
      puce.className = "langue-puce";
      puce.style.setProperty("--langue-couleur", p.couleur || "#1565c0");
      puce.title = p.nom + (p.approximatif ? " — contour approximatif" : "");
      var pastille = document.createElement("i");
      pastille.setAttribute("aria-hidden", "true");
      puce.appendChild(pastille);
      puce.appendChild(document.createTextNode(libelle));
      conteneur.appendChild(puce);
      visibles++;
    });
  }
  conteneur.hidden = visibles === 0;
}

function construireLegendeLangues(data) {
  languesCatalogue = data.metadata && Array.isArray(data.metadata.langues_prises_en_charge)
    ? data.metadata.langues_prises_en_charge : [];
  majLegendeLangues();
}

function fetchJsonLangues(url) {
  return fetch(url).then(function (r) {
    if (!r.ok) { throw new Error("GeoJSON langues indisponible"); }
    return r.json();
  });
}

function fusionnerManifestLangues(manifest, url) {
  // Le manifeste permet de répartir le GeoJSON détaillé en plusieurs fichiers
  // locaux sans changer le rendu ni dépendre d'un service distant.
  if (!manifest.parts) { return manifest; }
  var base = url.substring(0, url.lastIndexOf("/") + 1);
  var queryIndex = url.indexOf("?");
  var suffixe = queryIndex >= 0 ? url.substring(queryIndex) : "";
  return Promise.all(manifest.parts.map(function (part) {
    return fetchJsonLangues(base + part + suffixe);
  })).then(function (parts) {
    var features = [];
    parts.forEach(function (part) {
      features = features.concat(part.features || []);
    });
    var order = manifest.order || [];
    features.sort(function (a, b) {
      var codeA = a.properties && a.properties.code;
      var codeB = b.properties && b.properties.code;
      var indexA = order.indexOf(codeA);
      var indexB = order.indexOf(codeB);
      return (indexA < 0 ? 999 : indexA) - (indexB < 0 ? 999 : indexB);
    });
    return { type: "FeatureCollection", metadata: manifest.metadata, features: features };
  });
}

function chargerLangues() {
  if (languesChargees || languesEnChargement || !carte.hasLayer(coucheLangues)
      || carte.getZoom() < SEUIL_LANGUES) { return; }
  var blocCarteLangues = document.getElementById("carte-recherche");
  var url = blocCarteLangues && blocCarteLangues.getAttribute("data-langues-url");
  if (!url) { return; }
  languesEnChargement = true;
  fetchJsonLangues(url).then(function (data) {
    return fusionnerManifestLangues(data, url);
  }).then(function (data) {
    if (!carte.hasLayer(coucheLangues)) { return; }
    enregistrerLangues(data);
    languesChargees = true;
    construireLegendeLangues(data);
    majRenduLangues();
  }).catch(function () {
    // La case reste décochée si le fichier local est indisponible.
    languesEnChargement = false;
    var toggle = document.getElementById("toggle-zones-langues");
    if (toggle) { toggle.checked = false; }
  }).finally(function () {
    languesEnChargement = false;
  });
}

carte.on("overlayadd", function (e) {
  if (e.layer === coucheLangues || e.name === traduire(NOM_LAYER_LANGUES)
      || e.name === NOM_LAYER_LANGUES) {
    chargerLangues();
    majRenduLangues();
  }
});
carte.on("overlayremove", function (e) {
  if (e.layer === coucheLangues || e.name === traduire(NOM_LAYER_LANGUES)
      || e.name === NOM_LAYER_LANGUES) {
    majRenduLangues();
  }
});

// Case de visibilité dédiée sous la carte, synchronisée avec le contrôle
// Leaflet des couches.
(function () {
  var toggle = document.getElementById("toggle-zones-langues");
  if (!toggle) { return; }
  toggle.addEventListener("change", function () {
    if (toggle.checked) {
      if (!carte.hasLayer(coucheLangues)) { coucheLangues.addTo(carte); }
      chargerLangues();
    } else if (carte.hasLayer(coucheLangues)) {
      carte.removeLayer(coucheLangues);
    }
    majRenduLangues();
  });
})();

carte.on("zoomend", function () {
  majCouleurs();
  majLabels();
  chargerLangues();
  majRenduLangues();
});
carte.on("move", function () {
  if (languesChargees && carte.hasLayer(coucheLangues)) {
    majCandidatsLangues();
  }
});
carte.on("moveend", majRenduLangues);
carte.on("overlayremove", majLabels);
carte.whenReady(function () {
  majCouleurs();
  majLabels();
  majRenduLangues();
});


/* ------------------------------------------------- zones bioclimatiques */
/* Köppen-Geiger 1976-2000, un polygone MultiPolygon par classe. Le
   chargement est différé jusqu'à l'activation de la couche. */
function styleBioclim(feature) {
  var props = feature.properties || {};
  var couleur = props.couleur || "#1565c0";
  return {
    color: couleur,
    weight: 0.7,
    opacity: 0.75,
    fillColor: couleur,
    fillOpacity: 0.38
  };
}

function libelleBioclim(props) {
  var code = props.code || "";
  return traduire(props.libelle || code);
}

function popupBioclim(feature) {
  var props = feature.properties || {};
  var code = props.code || "";
  var libelle = libelleBioclim(props);
  var titre = code + (libelle && libelle !== code ? " · " + libelle : "");
  return "<strong>" + esc(titre) + "</strong><br>" +
    "<span class=\"muted\">Köppen-Geiger · 1976-2000</span>";
}

function enregistrerBioclim(data) {
  bioclimEntites = [];
  (data.features || []).forEach(function (feature) {
    var geo = L.geoJSON(feature, {
      style: styleBioclim,
      onEachFeature: function (feature, layer) {
        layer.bindPopup(popupBioclim(feature));
      }
    });
    bioclimEntites.push({
      feature: feature,
      geo: geo,
      emprise: geo.getBounds()
    });
  });
}

function bioclimVisibleDansEmprise(entite, bounds) {
  return entite.emprise && entite.emprise.isValid()
    && bounds.intersects(entite.emprise);
}

function majLegendeBioclim() {
  var conteneur = document.getElementById("bioclim-legende");
  if (!conteneur) { return; }
  conteneur.innerHTML = "";
  var actif = carte.hasLayer(coucheBioclim);
  var bounds = carte.getBounds();
  var visibles = 0;
  if (actif) {
    bioclimEntites.forEach(function (entite) {
      if (!bioclimVisibleDansEmprise(entite, bounds)) { return; }
      var props = entite.feature.properties || {};
      var code = props.code || "";
      var libelle = libelleBioclim(props);
      var texte = code + (libelle && libelle !== code ? " · " + libelle : "");
      var puce = document.createElement("span");
      puce.className = "langue-puce bioclim-puce";
      puce.style.setProperty("--langue-couleur", props.couleur || "#1565c0");
      puce.title = texte + " · Köppen-Geiger 1976-2000";
      var pastille = document.createElement("i");
      pastille.setAttribute("aria-hidden", "true");
      puce.appendChild(pastille);
      puce.appendChild(document.createTextNode(texte));
      conteneur.appendChild(puce);
      visibles++;
    });
  }
  conteneur.hidden = visibles === 0;
}

function majRenduBioclim() {
  var actif = carte.hasLayer(coucheBioclim);
  var toggle = document.getElementById("toggle-zones-bioclim");
  if (toggle) { toggle.checked = actif; }
  bioclimEntites.forEach(function (entite) {
    if (actif && !coucheBioclim.hasLayer(entite.geo)) {
      coucheBioclim.addLayer(entite.geo);
    } else if (!actif && coucheBioclim.hasLayer(entite.geo)) {
      coucheBioclim.removeLayer(entite.geo);
    }
  });
  majLegendeBioclim();
}

function chargerBioclim() {
  if (bioclimChargee || bioclimEnChargement || !carte.hasLayer(coucheBioclim)) {
    return;
  }
  var blocCarteBioclim = document.getElementById("carte-recherche");
  var url = blocCarteBioclim && blocCarteBioclim.getAttribute("data-bioclim-url");
  if (!url) { return; }
  bioclimEnChargement = true;
  fetch(url).then(function (r) {
    if (!r.ok) { throw new Error("GeoJSON bioclimatiques indisponible"); }
    return r.json();
  }).then(function (data) {
    enregistrerBioclim(data);
    bioclimChargee = true;
    if (carte.hasLayer(coucheBioclim)) { majRenduBioclim(); }
  }).catch(function () {
    bioclimEnChargement = false;
    if (carte.hasLayer(coucheBioclim)) { carte.removeLayer(coucheBioclim); }
    var toggle = document.getElementById("toggle-zones-bioclim");
    if (toggle) { toggle.checked = false; }
  }).finally(function () {
    bioclimEnChargement = false;
  });
}

carte.on("overlayadd", function (e) {
  if (e.layer === coucheBioclim || e.name === traduire(NOM_LAYER_BIOCLIM)
      || e.name === NOM_LAYER_BIOCLIM) {
    chargerBioclim();
    majRenduBioclim();
  }
});
carte.on("overlayremove", function (e) {
  if (e.layer === coucheBioclim || e.name === traduire(NOM_LAYER_BIOCLIM)
      || e.name === NOM_LAYER_BIOCLIM) {
    majRenduBioclim();
  }
});

(function () {
  var toggle = document.getElementById("toggle-zones-bioclim");
  if (!toggle) { return; }
  toggle.addEventListener("change", function () {
    if (toggle.checked) {
      if (!carte.hasLayer(coucheBioclim)) { coucheBioclim.addTo(carte); }
      chargerBioclim();
    } else if (carte.hasLayer(coucheBioclim)) {
      carte.removeLayer(coucheBioclim);
    }
    majRenduBioclim();
  });
})();

carte.on("moveend zoomend", majLegendeBioclim);
carte.whenReady(majRenduBioclim);


var ACTIVITES = {
  "MARAICHER": traduire("🥬 Maraîcher·ère"),
  "ARBORICULTEUR": traduire("🍎 Arboriculteur·rice"),
  "ELEVEUR": traduire("🚜 Éleveur·euse"),
  "FROMAGER": traduire("🧀 Fromager·ère"),
  "APICULTEUR": traduire("🍯 Apiculteur·rice"),
  "MICRO_BRASSEUR": traduire("🍺 Micro-brasseur·euse"),
  "CONSERVERIE": traduire("🥫 Conserverie"),
  "FOODTRUCK": traduire("🚚 Foodtruck"),
  "TRAITEUR": traduire("🥗 Traiteur·e"),
  "RESTAURANT": traduire("🍽️ Restaurant"),
  "VITICULTEUR": traduire("🍇 Viticulteur·rice"),
  "AUTRE": traduire("🌾 Autre production locale")
};

/* ------------------- i18n (catalogue djangojs, phase 1) ---------- */
/* Traduction des libellés : le catalogue JavaScript de Django est
   chargé AVANT ce script (voir search_results.html) ; repli sur le
   texte français si le catalogue est absent. */
function traduire(texte) {
  return (typeof gettext === "function") ? gettext(texte) : texte;
}
/* Pluriel « producteur(s) » dans les popups (ngettext si dispo). */
function nbProd(n) {
  if (typeof ngettext === "function") {
    return ngettext("%(n)s producteur", "%(n)s producteurs", n)
      .replace("%(n)s", n);
  }
  return n + " producteur" + (n > 1 ? "s" : "");
}

/* ------------------- mode de visualisation (producteurs <-> restauration) */
var blocCarte = document.getElementById("carte-recherche");
var modeCarte = (blocCarte && blocCarte.getAttribute("data-mode"))
  || "producteurs";
var ACTIVITES_RESTAURATION = ["FOODTRUCK", "TRAITEUR", "RESTAURANT"];
var ACTIVITES_VINS = ["VITICULTEUR", "MICRO_BRASSEUR"];
/* Activités affichées dans la légende selon le mode : tout sauf
   foodtruck / traiteur en mode producteurs, uniquement ces deux-là
   en mode restauration (la légende suit la bascule). */
function activitesDuMode() {
  /* Mode vins : vignerons récoltants et micro-brasseurs seuls. */
  if (modeCarte === "vins") {
    return ["VITICULTEUR", "MICRO_BRASSEUR"];
  }
  return Object.keys(ACTIVITES).filter(function (cle) {
    /* Mode All-in-1 : toutes les activités à la légende. */
    if (modeCarte === "tout") { return true; }
    if (modeCarte === "restauration") {
      return ACTIVITES_RESTAURATION.indexOf(cle) >= 0;
    }
    /* Mode producteurs : vignerons et brasseurs vivent dans la
       vue « vins », ils ne sont plus légendés ici. */
    return ACTIVITES_RESTAURATION.indexOf(cle) < 0
      && ACTIVITES_VINS.indexOf(cle) < 0;
  });
}

/* Spécialités foodtruck : libellés pour le popup du marqueur
   (le symbole du camion est complété par l'emoji de spécialité). */
var SPECIALITES = {
  "SANDWICHS": traduire("Sandwichs & plats"),
  "PIZZA": traduire("Pizza au feu de bois"),
  "BURGER": traduire("Burger gourmet"),
  "TRAITEUR": traduire("Traiteur"),
  "ROTISSEUR": traduire("Rôtisseur"),
  "TACOS": traduire("Tacos & mexicain"),
  "KEBAB": traduire("Kebab & grec"),
  "GALETTE": traduire("Crêpes & galettes"),
  "POISSON": traduire("Fish & chips — friture"),
  "ASIATIQUE": traduire("Wok, buns & bao"),
  "GLACIER": traduire("Glaces & desserts"),
  "BUFFET": traduire("Buffets & réceptions"),
  "COCKTAIL": traduire("Pièces cocktail & verrines"),
  "FETES": traduire("Repas de fête & banquets"),
  "MARITIME": traduire("Traiteur maritime"),
  "CHARCUTIER": traduire("Charcutier-traiteur"),
  "MARCHE": traduire("Cuisine du marché"),
  "BISTRO": traduire("Bistronomie"),
  "GASTRO": traduire("Gastronomique"),
  "GRILL": traduire("Grillades & viandes"),
  "MER": traduire("Poissons & fruits de mer"),
  "PIZZERIA": traduire("Pizzeria"),
  "TERROIR": traduire("Cuisine de terroir"),
  "VEGETAL": traduire("Végétal & végétarien"),
  "BOVINE": traduire("Viande bovine"),
  "VOLAILLE": traduire("Volailles & œufs"),
  "PORCINE": traduire("Porc & charcuterie"),
  "OVINE": traduire("Agneau & mouton"),
  "LAPIN": traduire("Lapins"),
  "AQUACULTURE": traduire("Pisciculture & aquaculture"),
  "ESCARGOT": traduire("Héliciculture — escargots"),
  "ROUGE": traduire("Vins rouges"),
  "BLANC": traduire("Vins blancs"),
  "ROSE": traduire("Vins rosés"),
  "EFFERVESCENT": traduire("Effervescents"),
  "RAISINS": traduire("Raisins de table")
};

/* --------------------------------------------------------------- legende */
var legend = L.control({ position: "bottomright" });
var legendSpans = {};   // clés d'activité -> <span> pour mise à jour des comptes
legend.onAdd = function () {
  var div = L.DomUtil.create("div", "map-legend");
  /* Symboles par activité (identiques aux marqueurs et aux vignettes) —
     seuls symboles affichés : le filtre par cases à cocher (modes de
     production) a été retiré pour alléger la légende. Chaque ligne
     porte le dénombrement des entités VISIBLES dans l'emprise. */
  var symboles = document.createElement("div");
  symboles.className = "legend-symbole";
  function ligneLegend(cle, libelle) {
    return '<span data-activite="' + cle + '">' + libelle +
           ' <em class="legend-nb"></em></span>';
  }
  if (modeCarte === "marches") {
    /* Mode marchés : deux symboles seulement — les marchés et les
       boutiques de producteurs détectés, dénombrés dans l'emprise. */
    symboles.innerHTML =
      ligneLegend("MARCHE", traduire("🎪 Marchés")) +
      ligneLegend("BOUTIQUE", traduire("🏪 Boutiques"));
  } else if (modeCarte === "tout") {
    /* Mode All-in-1 : légende en trois groupes thématiques —
       producteurs, restauration, puis marchés & boutiques (tous
       dénombrés dans l'emprise, comme les autres modes). */
    var groupesLegend = [
      { titre: traduire("🚜🥬 Producteurs"),
        cles: activitesDuMode().filter(function (cle) {
          return ACTIVITES_RESTAURATION.indexOf(cle) < 0
            && ACTIVITES_VINS.indexOf(cle) < 0; }) },
      { titre: traduire("🍽️ Restauration"),
        cles: activitesDuMode().filter(function (cle) {
          return ACTIVITES_RESTAURATION.indexOf(cle) >= 0; }) },
      { titre: traduire("🍾 Vignerons & Brasseurs"),
        cles: activitesDuMode().filter(function (cle) {
          return ACTIVITES_VINS.indexOf(cle) >= 0; }) },
      { titre: traduire("🎪 Marchés & Boutiques"),
        fixes: [ligneLegend("MARCHE", traduire("🎪 Marchés")),
                ligneLegend("BOUTIQUE", traduire("🏪 Boutiques"))] }
    ];
    symboles.innerHTML = groupesLegend.map(function (grp) {
      return '<div class="legend-titre">' + grp.titre + "</div>" +
        (grp.fixes ? grp.fixes.join("")
         : grp.cles.map(function (cle) {
             return ligneLegend(cle, ACTIVITES[cle]); }).join(""));
    }).join("");
  } else {
    symboles.innerHTML = activitesDuMode().map(function (cle) {
      return '<span data-activite="' + cle + '">' + ACTIVITES[cle] +
             ' <em class="legend-nb"></em></span>';
    }).join("");
  }
  div.appendChild(symboles);
  Array.prototype.forEach.call(
    symboles.querySelectorAll("span[data-activite]"), function (s) {
      legendSpans[s.getAttribute("data-activite")] =
        s.querySelector(".legend-nb");
    });
  return div;
};
/* La légende n'est plus un contrôle Leaflet posé PAR-DESSUS la carte :
   elle est rendue dans le bloc HTML situé juste sous #carte-recherche. */
var legendeHorsCarte = document.getElementById("legende-recherche");
if (legendeHorsCarte) {
  legendeHorsCarte.appendChild(legend.onAdd());
} else {
  legend.addTo(carte);
}

var markers = [];
var exploitants = JSON.parse(bloc.textContent);

/* ------------------------------------------------------- L4 : clustering
   Regroupement des marqueurs proches (Leaflet.markercluster) :
   au zoom national, chaque zone dense montre UNE pastille compteur
   au lieu de dizaines d'emojis superposés ; en zoomant, les
   marqueurs individuels réapparaissent (comportement standard).
   Volet carte (lot 11) : la pastille affiche aussi un mini-badge
   🎪 du nombre de MARCHÉS qu'elle contient — en mode All-in-1, on
   voit d'un coup d'œil si une zone vaut le détour pour ses stands
   de producteurs, sans devoir zoomer.
   Repli gracieux : si la bibliothèque ne charge pas (CDN coupé),
   les marqueurs passent directement sur la carte, sans erreur. */
var groupe = (typeof L.markerClusterGroup === "function")
  ? L.markerClusterGroup({
      maxClusterRadius: 45,
      showCoverageOnHover: false,
      spiderfyDistanceMultiplier: 1.4,
      iconCreateFunction: function (cluster) {
        var marches = 0;
        cluster.getAllChildMarkers().forEach(function (m) {
          if (m._activite === "MARCHE" || m._activite === "BOUTIQUE") {
            marches += 1;
          }
        });
        return L.divIcon({
          className: "marker-cluster-mppl",
          html: "<span>" + cluster.getChildCount() + "</span>"
                + (marches
                     ? '<span class="cluster-marches">🎪' + marches
                       + "</span>"
                     : ""),
          iconSize: [34, 34]
        });
      }
    })
  : null;
if (groupe) { carte.addLayer(groupe); }
var calqueMarkers = groupe || carte;

exploitants.forEach(function (e) {
  /* Marché / boutique de producteurs : marqueur dédié (🎪 orange,
     🏪 rose), popup avec les horaires déduits et lien vers la
     fiche virtuelle ; le type alimente la légende. */
  if (e.est_marche) {
    var iconeM = L.divIcon({
      className: "marker-exploitant",
      html: '<span class="marker-activite marker-marche">' +
            esc(e.symbole) + "</span>",
      iconSize: [22, 22], iconAnchor: [11, 11]
    });
    var horairesM = (e.horaires_txt || []).map(esc).join("<br>");
    var markerM = L.marker([e.latitude, e.longitude],
                           { icon: iconeM }).bindPopup(
      "<strong>" + esc(e.nom) + "</strong>" +
      '<br><span class="muted">' +
      (e.type === "MARCHE" ? traduire("🎪 Marché") : traduire("🏪 Boutique")) +
      " · " + nbProd(e.nb_producteurs) + "</span>" +
      (horairesM ? "<br>" + horairesM : "") +
      "<br>" + esc(e.ville || "") +
      '<br><a href="' + esc(e.url) + '">' + traduire("Voir la fiche →") + '</a>'
    );
    markerM._activite = e.type;
    markers.push(markerM);
    calqueMarkers.addLayer(markerM);
    return;
  }
  var style = CAT_STYLES[e.mode_production] || CAT_STYLES.CONV;
  var activite = ACTIVITES[e.activite] || "";
  /* Symbole : camion + emoji de spécialité pour les foodtrucks,
     symbole de l'activité sinon (précalculé côté serveur). */
  var symbole = e.symbole
    || (activite || "🌾 Autre").split(" ")[0];
  var libelle = activite;
  if (e.specialite && SPECIALITES[e.specialite]) {
    libelle += " — " + SPECIALITES[e.specialite];
  }
  var badgeDemo = e.est_demo
    ? '<br><span class="badge badge-demo">'+traduire("🧪 DÉMO")+'</span>' : "";
  /* Marqueur compact : le symbole d'activité est le corps du marqueur,
     la couleur du mode de production est portée par une petite pastille
     en bas à droite (peu d'espace pris sur la carte). */
  var icone = L.divIcon({
    className: "marker-exploitant",
    html: '<span class="marker-activite' +
          (e.activite === "FOODTRUCK" && e.specialite
             ? " marker-foodtruck" : "") + '">' + esc(symbole) + "</span>" +
          '<span class="marker-point" style="background:' + style.color + '"></span>',
    iconSize: [22, 22], iconAnchor: [11, 11]
  });
  /* Position dynamique (foodtrucks) : emplacement du créneau en
     cours ou du prochain arrêt, calculé au moment de la recherche. */
  var positionDyn = (e.position_libelle || "")
    ? '<br><span class="muted">📍 ' + esc(e.position_libelle) + "</span>"
    : "";
  /* Favori direct depuis le popup : étoile pour les visiteurs
     connectés — soumission POST vers favoris_toggle puis retour
     à la page de recherche courante (champ « next »), la page est
     rechargée et l'étoile reflète le nouvel état. */
  var favoriPopup = "";
  if (e.connecte && e.url_favori) {
    var csrfPopup = (blocCarte.getAttribute("data-csrf") || "").trim();
    favoriPopup =
      '<form method="post" action="' + esc(e.url_favori) + '" ' +
      'class="popup-favori-form">' +
      '<input type="hidden" name="csrfmiddlewaretoken" value="' +
      csrfPopup + '">' +
      '<input type="hidden" name="next" value="' +
      window.location.pathname + window.location.search + '">' +
      '<button type="submit" class="btn-favori-vignette' +
      (e.est_favori ? " actif" : "") + '" title="' +
      traduire(e.est_favori ? "Retirer des favoris" : "Ajouter aux favoris") +
      '" aria-label="' + traduire(e.est_favori ? "Retirer %(nom)s des favoris" : "Ajouter %(nom)s aux favoris").replace("%(nom)s", esc(e.nom_espace)) +
      '">' + (e.est_favori ? "⭐" : "☆") + "</button></form> ";
  }
  var marker = L.marker([e.latitude, e.longitude], { icon: icone }).bindPopup(
    "<strong>" + esc(e.nom_espace) + "</strong>" +
    (libelle ? '<br><span class="muted">' + esc(libelle) + "</span>" : "") +
    badgeDemo +
    "<br>" + esc(e.ville || "") +
    positionDyn +
    "<br>" + favoriPopup +
    '<a href="' + esc(e.url) + '">' + traduire("Nos Produits →") + '</a>'
  );
  marker._category = e.mode_production;
  marker._activite = e.activite;
  markers.push(marker);
  calqueMarkers.addLayer(marker);
});

/* --------------------------- filtre spatial dynamique + dénombrements */
/* Légende : compte des marqueurs par activité DANS l'emprise courante ;
   vignettes : seules celles dans l'emprise restent affichées. */
function majEmprise() {
  var bornes = carte.getBounds();
  var comptes = {};
  markers.forEach(function (m) {
    if (bornes.contains(m.getLatLng())) {
      comptes[m._activite] = (comptes[m._activite] || 0) + 1;
    }
  });
  Object.keys(legendSpans).forEach(function (cle) {
    var nb = comptes[cle] || 0;
    if (legendSpans[cle]) {
      legendSpans[cle].textContent = "(" + nb + ")";
      var ligne = legendSpans[cle].parentNode;
      if (modeCarte === "tout") {
        /* Mode All-in-1 : une entite sans marqueur dans l'emprise
           DISPARAIT de la legende (au lieu d'etre grisee). */
        ligne.style.display = nb ? "" : "none";
        ligne.style.opacity = 1;
      } else {
        ligne.style.display = "";
        ligne.style.opacity = nb ? 1 : 0.45;
      }
    }
  });
  if (modeCarte === "tout") {
    /* Mode All-in-1 : un groupe thematique entierement vide
       (aucune ligne visible) disparait a son tour. */
    var lignesVisibles = 0;
    Array.prototype.forEach.call(
      document.querySelectorAll(".map-legend .legend-titre"),
      function (titre) {
        var visible = false;
        var elt = titre.nextElementSibling;
        while (elt && !elt.classList.contains("legend-titre")) {
          if (elt.tagName === "SPAN" && elt.style.display !== "none") {
            visible = true;
            break;
          }
          elt = elt.nextElementSibling;
        }
        titre.style.display = visible ? "" : "none";
        if (visible) { lignesVisibles++; }
      });
    /* Aucune ligne visible : la legende entiere disparait (boite
       comprise) plutot qu'un cadre vide sur la carte. */
    var boite = document.querySelector(".map-legend");
    if (boite) {
      boite.style.display = lignesVisibles ? "" : "none";
    }
  }
  var cartes = document.querySelectorAll(
    ".vignette-producteur[data-lat]");
  cartes.forEach(function (card) {
    var lat = parseFloat(card.getAttribute("data-lat"));
    var lng = parseFloat(card.getAttribute("data-lng"));
    card.classList.toggle(
      "hors-carte", !bornes.contains(L.latLng(lat, lng)));
  });
}
carte.on("moveend zoomend", majEmprise);
/* Premier passage DES LE CHARGEMENT : sinon les lignes de legende a 0
   (mode All-in-1) et les compteurs ne sont mis a jour qu'au premier
   deplacement de la carte — au chargement, tout restait affiche. */
majEmprise();

/* Plus de cadrage AUTOMATIQUE sur les résultats au chargement :
   la carte s'ouvre sur la France (ou la zone saisie) et l'emprise
   enregistrée est restaurée — le bouton de cadrage général reste
   disponible pour recadrer à la demande (retour Julien). */
carte.whenReady(majEmprise);

/* ----------------------------------------------- géolocalisation (cible) */
/* Boutons 🎯 🏠 🌍 dans le bloc HTML au-dessus de la carte ;
   le repli Leaflet reste disponible si ce bloc est absent. */
/* Bascule DIRECTE de mode depuis la carte : une barre compacte en haut
   centré, avec défilement horizontal. Le mode courant reste surligné et
   centré ; la roulette verticale fait défiler la barre sans zoomer la
   carte. Le formulaire est re-soumis avec le mode choisi. */
var modeBarre = document.createElement("div");
modeBarre.id = "navigation-modes";
modeBarre.className = "mode-carte";
modeBarre.setAttribute("role", "toolbar");
modeBarre.setAttribute("aria-label", traduire("Modes de visualisation"));
(function () {
  var MODES = [
    { cle: "producteurs", icone: "🚜",
      titre: traduire("Producteurs & exploitations locales") },
    { cle: "restauration", icone: "🍽️",
      titre: traduire("Restauration & foodtrucks") },
    { cle: "vins", icone: "🍾",
      titre: traduire("Vignerons & brasseurs") },
    { cle: "marches", icone: "🎪", titre: traduire("Marchés & boutiques") },
    { cle: "tout", icone: "🌍", titre: traduire("All-in-1 — tout afficher") }
  ];
  var soumissionMode = false;
  MODES.forEach(function (m) {
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "mode-btn";
    btn.textContent = m.icone;
    btn.title = traduire("Basculer : ") + m.titre;
    btn.setAttribute("aria-label", btn.title);
    btn.setAttribute("aria-pressed", modeCarte === m.cle ? "true" : "false");
    if (modeCarte === m.cle) { btn.classList.add("mode-actif"); }
    btn.addEventListener("click", function (evenement) {
      evenement.preventDefault();
      if (soumissionMode) { return; }
      var form = document.querySelector(".search-bar");
      if (!form) { return; }
      soumissionMode = true;
      /* Le clic fait d'abord tourner la roue jusqu'au symbole choisi :
         le fond vert suit la vue active pendant ce court déplacement. */
      modeBarre.querySelectorAll(".mode-btn").forEach(function (autre) {
        autre.classList.remove("mode-actif");
        autre.setAttribute("aria-pressed", "false");
      });
      btn.classList.add("mode-actif");
      btn.setAttribute("aria-pressed", "true");
      centrerModeActif("smooth", btn);
      var cache = form.querySelector('input[name="visu"]');
      if (!cache) {
        cache = document.createElement("input");
        cache.type = "hidden";
        cache.name = "visu";
        form.appendChild(cache);
      }
      cache.value = m.cle === "producteurs" ? "" : m.cle;
      /* Les filtres attributaires du mode précédent ne sont pas
         transposables : on les réinitialise pour repartir d'une carte
         propre. L'emprise (recherche libre, zone) est conservée. */
      form.querySelectorAll(
        'input[name="activite"], input[name="mode"], input[name="type_marche"]').forEach(
        function (caseFiltre) { caseFiltre.checked = false; });
      window.setTimeout(function () {
        window.mpplSoumettre ? window.mpplSoumettre(form, false) : form.submit();
      }, 300);
    });
    modeBarre.appendChild(btn);
  });
  carte.getContainer().appendChild(modeBarre);
  L.DomEvent.disableClickPropagation(modeBarre);
  L.DomEvent.disableScrollPropagation(modeBarre);
  function centrerModeActif(behavior, bouton) {
    var actif = bouton || modeBarre.querySelector(".mode-actif");
    if (!actif) { return; }
    var cible = actif.offsetLeft - (modeBarre.clientWidth - actif.clientWidth) / 2;
    modeBarre.scrollTo({
      left: Math.max(0, cible),
      behavior: behavior || "auto"
    });
  }
  modeBarre.addEventListener("wheel", function (evenement) {
    if (Math.abs(evenement.deltaY) > Math.abs(evenement.deltaX)) {
      evenement.preventDefault();
      modeBarre.scrollLeft += evenement.deltaY;
    }
  }, { passive: false });
  window.requestAnimationFrame(function () { centrerModeActif("auto"); });
  window.addEventListener("resize", function () { centrerModeActif("auto"); });
})();

var geolocCtrl = L.control({ position: "topright" });
geolocCtrl.onAdd = function () {
  var destination = document.getElementById("navigation-carte");
  var div = destination || L.DomUtil.create("div",
    "leaflet-bar leaflet-control ctrl-geoloc");
  if (destination) {
    destination.innerHTML = "";
    destination.classList.add("ctrl-geoloc");
  }
  var btn = L.DomUtil.create("button", "btn-geoloc-cible", div);
  btn.type = "button";
  btn.title = traduire("Me géolocaliser");
  btn.setAttribute("aria-label", traduire("Me géolocaliser"));
  btn.textContent = "🎯";
  L.DomEvent.disableClickPropagation(div);
  btn.addEventListener("click", function () {
    if (!navigator.geolocation) {
      alert(traduire("La géolocalisation n'est pas supportée par votre navigateur."));
      return;
    }
    navigator.geolocation.getCurrentPosition(
      function (pos) {
        carte.setView([pos.coords.latitude, pos.coords.longitude], 11);
        L.circleMarker([pos.coords.latitude, pos.coords.longitude], {
          radius: 6, color: "#c62828", fillColor: "#ef5350", fillOpacity: 0.9
        }).addTo(carte).bindPopup(traduire("Vous êtes ici")).openPopup();
      },
      function () { alert(traduire("Position non disponible.")); },
      { timeout: 10000 }
    );
  });
  /* 🏠 « Chez moi » : pro connecté → son exploitation (coordonnées
     passées par le serveur) ; client connecté → géolocalisation ;
     visiteur anonyme → pas de bouton. */
  var chezMoi = null;
  var blocMaison = document.getElementById("home-carte");
  if (blocMaison) {
    try { chezMoi = JSON.parse(blocMaison.textContent); } catch (e) {}
  }
  if (chezMoi) {
    var maison = L.DomUtil.create("button", "btn-geoloc-cible", div);
    maison.type = "button";
    maison.title = traduire("Chez moi");
    maison.setAttribute("aria-label", traduire("Centrer sur mon adresse"));
    maison.textContent = "🏠";
    maison.addEventListener("click", function () {
      if (chezMoi.lat !== null && chezMoi.lat !== undefined) {
        carte.setView([chezMoi.lat, chezMoi.lon], 12);
        L.circleMarker([chezMoi.lat, chezMoi.lon], {
          radius: 6, color: "#1565c0", fillColor: "#64b5f6",
          fillOpacity: 0.9
        }).addTo(carte).bindPopup(traduire("🏠 Mon exploitation")).openPopup();
      } else if (navigator.geolocation) {
        navigator.geolocation.getCurrentPosition(function (pos) {
          carte.setView([pos.coords.latitude, pos.coords.longitude], 11);
        }, function () { alert(traduire("Position non disponible.")); },
        { timeout: 10000 });
      }
    });
  }
  /* 🌍 Recadrage global : tous les marqueurs visibles à l'écran. */
  var monde = L.DomUtil.create("button", "btn-geoloc-cible", div);
  monde.type = "button";
  monde.title = traduire("Revoir tous les résultats");
  monde.setAttribute("aria-label", traduire("Recadrer sur tous les résultats"));
  monde.textContent = "🌍";
  monde.addEventListener("click", function () {
    if (exploitants.length) {
      var bornes = [];
      exploitants.forEach(function (e) {
        bornes.push([e.latitude, e.longitude]);
      });
      carte.fitBounds(bornes, { padding: [30, 30], maxZoom: 12 });
    }
  });
  return div;
};
if (document.getElementById("navigation-carte")) {
  geolocCtrl.onAdd();
} else {
  geolocCtrl.addTo(carte);
}
/* La barre des modes est ajoutée directement au conteneur Leaflet,
   en haut centré ; les contrôles 🎯 🏠 🌍 restent à droite. */

/* --------------------------- « Autour de moi » (accueil ?autour=1) */
/* Cadrage commun : rayon de 30 km autour d'un centre (position
   géolocalisée ou adresse du profil), cercle pointillé pour rendre
   l'emprise lisible. Utilisé par le bandeau d'accueil ET, à l'avenir,
   par tout nouveau déclencheur « autour ». */
var RAYON_AUTOUR_M = 30000;
function mpplCadreAutour(lat, lon, libelle) {
  var centre = L.latLng(lat, lon);
  carte.fitBounds(centre.toBounds(RAYON_AUTOUR_M), { padding: [20, 20] });
  L.circle(centre, {
    radius: RAYON_AUTOUR_M, weight: 1.5, color: "#1565c0",
    dashArray: "6 6", fill: false, opacity: 0.7
  }).addTo(carte).bindPopup(libelle).openPopup();
}
(function () {
  var panneau = document.getElementById("bandeau-autour");
  if (!panneau) { return; }
  var adresseMoi = null;
  var blocAdresse = document.getElementById("adresse-moi");
  if (blocAdresse) {
    try { adresseMoi = JSON.parse(blocAdresse.textContent); } catch (e) {}
  }
  var CLE_CHOIX = "mppl_autour", CLE_POS = "mppl_autour_pos";
  function stocke(cle, val) {
    try { sessionStorage.setItem(cle, val); } catch (e) {}
  }
  function lit(cle) {
    try { return sessionStorage.getItem(cle); } catch (e) { return null; }
  }
  function cadreEtFerme(lat, lon, libelle) {
    mpplCadreAutour(lat, lon, libelle);
    panneau.hidden = true;
  }
  function viaAdresse() {
    cadreEtFerme(adresseMoi.lat, adresseMoi.lon, traduire("🏠 Mon adresse"));
  }
  function viaGeoloc() {
    if (!navigator.geolocation) {
      alert(traduire("La géolocalisation n'est pas supportée par votre navigateur."));
      return;
    }
    navigator.geolocation.getCurrentPosition(function (pos) {
      stocke(CLE_CHOIX, "oui");
      stocke(CLE_POS, pos.coords.latitude + "," + pos.coords.longitude);
      cadreEtFerme(pos.coords.latitude, pos.coords.longitude,
                   traduire("📍 Vous (géolocalalisé)"));
    }, function () {
      /* Refus ou échec : repli sur l'adresse du profil si présente,
         sinon la carte garde son cadrage par défaut. */
      panneau.hidden = true;
      if (adresseMoi) { viaAdresse(); }
    }, { timeout: 10000 });
  }
  /* Choix DÉJÀ fait cette session : on recadre sans redemander
     (position mémorisée pour la géoloc, adresse du profil sinon). */
  var choix = lit(CLE_CHOIX);
  if (choix === "oui" || choix === "adresse") {
    var pos = (lit(CLE_POS) || "").split(",");
    var lat = parseFloat(pos[0]), lon = parseFloat(pos[1]);
    if (!isNaN(lat) && !isNaN(lon)) {
      cadreEtFerme(lat, lon, traduire("📍 Vous"));
    } else if (adresseMoi) {
      viaAdresse();
    }
    return;
  }
  if (choix === "non") { return; }  /* refus de la session : plus rien */
  panneau.hidden = false;
  document.getElementById("autour-geoloc")
    .addEventListener("click", viaGeoloc);
  var btnAdresse = document.getElementById("autour-adresse");
  if (btnAdresse) {
    btnAdresse.addEventListener("click", function () {
      stocke(CLE_CHOIX, "adresse");
      viaAdresse();
    });
  }
  document.getElementById("autour-non")
    .addEventListener("click", function () {
      stocke(CLE_CHOIX, "non");
      panneau.hidden = true;
    });
})();

/* ------------------------------------------- zone spatiale (dept/région/CP) */
/* Saisie intelligente : nom ou numéro de département, nom de région
   ou code postal (les 2 premiers chiffres suffisent) — la carte
   zoome directement dessus au chargement. Le champ ne filtre PAS
   le jeu de résultats côté serveur : ce sont l'emprise de la carte
   et majEmprise() qui masquent les vignettes hors zone. */
(function () {
  /* Emprise enregistrée avant re-soumission (filtres, bascule
     Démo/Réel) : on la RESTAURE et on saute le cadrage sur la
     zone saisie — l'utilisateur n'a pas demandé à recadrer. */
  try {
    var vue = sessionStorage.getItem("mppl_vue_carte");
    if (vue) {
      sessionStorage.removeItem("mppl_vue_carte");
      var compo = vue.split(",");
      carte.setView([parseFloat(compo[0]), parseFloat(compo[1])],
                    parseInt(compo[2], 10) || 6);
      return;
    }
  } catch (e) {}
  var zone = ((blocCarte.getAttribute("data-zone") || "")).trim();
  if (!zone) { return; }
  function normalise(t) {
    return (t || "").toLowerCase()
      .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
      .replace(/[^a-z0-9]/g, "");
  }
  var chiffres = (zone.match(/\d/g) || []).join("");
  var code = chiffres.length >= 2 ? chiffres.slice(0, 2) : "";
  var nom = normalise(zone.replace(/\d+/g, ""));
  function cherche(features) {
    return features.filter(function (f) {
      var p = f.properties || {};
      if (code && String(p.code).replace(/^0+/, "") ===
          code.replace(/^0+/, "")) { return true; }
      return !!(nom && normalise(p.nom) === nom);
    });
  }
  function cadreSiTrouve(features) {
    var trouves = cherche(features);
    if (!trouves.length) { return false; }
    var bornes = L.latLngBounds();
    trouves.forEach(function (f) {
      bornes.extend(L.geoJSON(f).getBounds());
    });
    carte.fitBounds(bornes, { padding: [30, 30] });
    return true;
  }
  function essai(url, ensuite) {
    fetch(url).then(function (r) { return r.json(); })
      .then(function (gj) { ensuite(gj.features || []); })
      .catch(function () { /* réseau indisponible : cadrage par défaut */ });
  }
  essai(FOND_ADMIN + "departements-version-simplifiee.geojson", function (feats) {
    if (!cadreSiTrouve(feats)) {
      essai(FOND_ADMIN + "regions-version-simplifiee.geojson", cadreSiTrouve);
    }
  });
})();

/* ---- Boîte 🔎 de saisie d'adresse intelligente (page recherche) :
   mêmes suggestions Nominatim que la page Paramètres (pick-map.js) —
   la carte zoome sur le lieu choisi, sans marqueur ni champs à
   remplir. Bloc HTML à gauche au-dessus de la carte. ---- */
(function () {
  var conteneur = null;
  var ctrl = L.control({ position: "topleft" });
  ctrl.onAdd = function () {
    var destination = document.getElementById("recherche-localisation-carte");
    var div = destination || L.DomUtil.create("div",
      "leaflet-bar leaflet-control ctrl-recherche");
    if (destination) {
      destination.innerHTML = "";
      destination.classList.add("ctrl-recherche");
    }
    var boite = L.DomUtil.create("div", "recherche-boite", div);
    var input = L.DomUtil.create("input", "recherche-input", boite);
    var liste = L.DomUtil.create("ul", "recherche-liste", boite);
    input.type = "search";
    input.placeholder = traduire("🔎 Commune, adresse, département…");
    input.setAttribute("aria-label",
      traduire("Rechercher un lieu : la carte zoome dessus"));
    liste.hidden = true;
    L.DomEvent.disableClickPropagation(div);
    L.DomEvent.disableScrollPropagation(div);

    var minuteur = null, sequence = 0;
    function cacher() { liste.hidden = true; liste.innerHTML = ""; }
    function chercher(q, cb) {
      var n = ++sequence;
      fetch("https://nominatim.openstreetmap.org/search" +
            "?format=json&limit=6&addressdetails=0&q=" +
            encodeURIComponent(q))
        .then(function (r) { return r.json(); })
        .then(function (res) { if (n === sequence) { cb(res || []); } })
        .catch(function () { if (n === sequence) { cb([]); } });
    }
    function choisir(res) {
      cacher();
      var libelle = (res.display_name || "").split(",")[0];
      if (libelle) { input.value = libelle; }
      var lat = parseFloat(res.lat), lon = parseFloat(res.lon);
      if (isNaN(lat) || isNaN(lon)) { return; }
      if (res.boundingbox && res.boundingbox.length === 4) {
        carte.fitBounds(L.latLngBounds(
          [[+res.boundingbox[0], +res.boundingbox[2]],
           [+res.boundingbox[1], +res.boundingbox[3]]]),
          { padding: [20, 20] });
      } else {
        carte.setView([lat, lon], 12);
      }
    }
    function suggestions(res) {
      liste.innerHTML = "";
      res.forEach(function (r) {
        var li = document.createElement("li");
        li.textContent = r.display_name || "";
        li.addEventListener("click", function () { choisir(r); });
        liste.appendChild(li);
      });
      liste.hidden = !res.length;
    }
    input.addEventListener("input", function () {
      var q = input.value.trim();
      clearTimeout(minuteur);
      if (q.length < 3) { cacher(); return; }
      minuteur = setTimeout(function () { chercher(q, suggestions); }, 350);
    });
    input.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { cacher(); input.blur(); return; }
      if (e.key !== "Enter") { return; }
      e.preventDefault();
      var q = input.value.trim();
      if (!q) { return; }
      clearTimeout(minuteur);
      var premier = !liste.hidden && liste.querySelector("li");
      if (premier) { premier.click(); }
      else { chercher(q, function (res) {
        if (res.length) { choisir(res[0]); } else { cacher(); }
      }); }
    });
    document.addEventListener("click", function (e) {
      if (!boite.contains(e.target)) { cacher(); }
    });
    conteneur = div;
    return div;
  };
  if (document.getElementById("recherche-localisation-carte")) {
    ctrl.onAdd();
  } else {
    ctrl.addTo(carte);
    /* Repli Leaflet si le bloc HTML est absent. */
    var coin = document.querySelector("#carte-recherche .leaflet-top.leaflet-left");
    if (coin && conteneur && conteneur.parentNode === coin) {
      coin.insertBefore(conteneur, coin.firstChild);
    }
  }
})();

/* ------------------------------------------- état de carte pour i18n (V5.19) */
/* Le changement de langue recharge la page. On sauvegarde donc ensemble
   le centre/zoom, le fond et les superpositions actives, puis on réutilise
   les events Leaflet existants pour recharger les couches sans dupliquer
   leurs chargeurs. */
function etatCartePourLangue() {
  var centre = carte.getCenter();
  var fond = "monde";
  if (carte.hasLayer(fondPlan)) { fond = "plan"; }
  else if (carte.hasLayer(fondOrtho)) { fond = "ortho"; }
  var overlays = [];
  Object.keys(couchesAdmin).forEach(function (nom) {
    if (carte.hasLayer(couchesAdmin[nom])) { overlays.push(nom); }
  });
  if (carte.hasLayer(coucheLangues)) { overlays.push(NOM_LAYER_LANGUES); }
  if (carte.hasLayer(coucheBioclim)) { overlays.push(NOM_LAYER_BIOCLIM); }
  return {
    lat: centre.lat,
    lng: centre.lng,
    zoom: carte.getZoom(),
    fond: fond,
    overlays: overlays
  };
}

window.mpplSauvegarderCarte = function () {
  try {
    var etat = etatCartePourLangue();
    sessionStorage.setItem("mppl_carte_langue", JSON.stringify(etat));
    /* Clé historique utilisée aussi par les filtres et la bascule Démo/Réel. */
    sessionStorage.setItem("mppl_vue_carte",
      etat.lat.toFixed(5) + "," + etat.lng.toFixed(5) + "," + etat.zoom);
  } catch (e) { /* stockage indisponible : la navigation reste possible */ }
};

function reactiverCoucheApresLangue(nom, layer) {
  if (!layer || carte.hasLayer(layer)) { return; }
  layer.addTo(carte);
  /* Les chargeurs administratifs, langues et bioclimatiques écoutent déjà
     overlayadd : cet événement les réactive avec leur logique habituelle. */
  carte.fire("overlayadd", { layer: layer, name: nom });
}

function restaurerEtatCarteLangue() {
  var brut;
  try {
    brut = sessionStorage.getItem("mppl_carte_langue");
    if (!brut) { return; }
    sessionStorage.removeItem("mppl_carte_langue");
  } catch (e) { return; }
  var etat;
  try { etat = JSON.parse(brut); } catch (e) { return; }
  if (!etat || !isFinite(Number(etat.lat)) || !isFinite(Number(etat.lng))) {
    return;
  }
  var zoom = parseInt(etat.zoom, 10) || 6;
  carte.setView([Number(etat.lat), Number(etat.lng)], zoom);
  [fondMonde, fondPlan, fondOrtho].forEach(function (fond) {
    if (carte.hasLayer(fond)) { carte.removeLayer(fond); }
  });
  var fondChoisi = etat.fond === "plan" ? fondPlan
    : (etat.fond === "ortho" ? fondOrtho : fondMonde);
  fondChoisi.addTo(carte);
  (Array.isArray(etat.overlays) ? etat.overlays : []).forEach(function (nom) {
    if (COUCHES_ADMIN[nom]) {
      reactiverCoucheApresLangue(nom, couchesAdmin[nom]);
    } else if (nom === NOM_LAYER_LANGUES) {
      reactiverCoucheApresLangue(nom, coucheLangues);
    } else if (nom === NOM_LAYER_BIOCLIM) {
      reactiverCoucheApresLangue(nom, coucheBioclim);
    }
  });
  majCouleurs();
  majLabels();
  majRenduLangues();
  majRenduBioclim();
}

restaurerEtatCarteLangue();
