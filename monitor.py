import json
import os
import urllib.parse
import urllib.request

API_KEY = os.environ.get("TOMTOM_API_KEY", "")
TOPIC = os.environ.get("NTFY_TOPIC", "")
PROBAR = os.environ.get("PROBAR", "") == "true"

BBOX = "-99.12,19.48,-98.68,20.35"   # lon_min, lat_min, lon_max, lat_max
CATEGORIAS = {8}                      # 8 = carretera cerrada, 7 = carril cerrado
ARCHIVO = "estado.json"

# Solo avisa si el cierre menciona alguna de estas palabras (en minusculas).
# Agrega aqui el nombre de la carretera frente a tu fraccionamiento.
PALABRAS = ["pachuca", "actopan", "laredo", "85d", "mex 85", "autopista", "carretera", "federal"]


def notificar(titulo, mensaje, prioridad=3, tags=None):
    cuerpo = json.dumps({
        "topic": TOPIC, "title": titulo, "message": mensaje[:1500],
        "priority": prioridad, "tags": tags or [],
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://ntfy.sh/", data=cuerpo,
        headers={"Content-Type": "application/json"},
    )
    urllib.request.urlopen(req, timeout=15).read()


def consultar():
    import urllib.error
    campos = "{incidents{properties{id,iconCategory,from,to,roadNumbers,events{description}}}}"
    q = urllib.parse.urlencode({
        "key": API_KEY, "bbox": BBOX, "fields": campos,
        "timeValidityFilter": "present",
    })
    url = f"https://api.tomtom.com/traffic/services/5/incidentDetails?{q}"
    try:
        with urllib.request.urlopen(url, timeout=25) as r:
            return json.load(r).get("incidents", [])
    except urllib.error.HTTPError as e:
        print("TomTom respondio:", e.code, e.read().decode("utf-8", "ignore")[:500])
        raise


def cargar():
    try:
        with open(ARCHIVO, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"inicializado": False, "cierres": {}}


def main():
    if not API_KEY or not TOPIC:
        raise SystemExit("Faltan los secrets TOMTOM_API_KEY o NTFY_TOPIC")

    if PROBAR:
        notificar("✅ Prueba", "El monitor de carretera funciona.")

    estado = cargar()
    previos = {k: v for k, v in estado.get("cierres", {}).items()
               if any(pal in v.lower() for pal in PALABRAS)}

    actuales = {}
    for inc in consultar():
        p = inc.get("properties", {})
        if p.get("iconCategory") not in CATEGORIAS:
            continue
        eventos = ", ".join(e.get("description", "") for e in p.get("events", []))
        vias = ", ".join(p.get("roadNumbers") or [])
        texto = f"{vias} {p.get('from', '?')} → {p.get('to', '?')}. {eventos}".strip()
        if any(pal in texto.lower() for pal in PALABRAS):
            actuales[p["id"]] = texto

    if not estado.get("inicializado"):
        lista = list(actuales.values())
        texto = f"Monitor activo. {len(lista)} cierres en tus vias."
        if lista:
            texto += "\n" + "\n".join(l[:200] for l in lista[:5])
        notificar("🚧 Monitor iniciado", texto, 3, ["construction"])
    else:
        for iid, desc in actuales.items():
            if iid not in previos:
                notificar("🚧 CIERRE México-Pachuca", desc, 5, ["rotating_light"])
        for iid, desc in previos.items():
            if iid not in actuales:
                notificar("✅ Reabierto", desc, 3, ["white_check_mark"])

    nuevo = {"inicializado": True, "cierres": actuales}
    if nuevo != estado:
        with open(ARCHIVO, "w", encoding="utf-8") as f:
            json.dump(nuevo, f, ensure_ascii=False, indent=1)
    print(f"Cierres activos: {len(actuales)}")


if __name__ == "__main__":
    main()
