import json
import os
import urllib.error
import urllib.parse
import urllib.request

API_KEY = os.environ.get("TOMTOM_API_KEY", "")
TOPIC = os.environ.get("NTFY_TOPIC", "")
PROBAR = os.environ.get("PROBAR", "") == "true"
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")

# MODIFICADO: bbox más estrecho, franja alrededor de la autopista México-Pachuca
# Antes: "-99.12,19.48,-98.68,20.35" (cubría toda CDMX + Hidalgo)
BBOX = "-99.15,19.45,-98.70,20.15"

CATEGORIAS = {8}                      # 8 = carretera cerrada, 7 = carril cerrado
CATEGORIAS_VIA = {"motorway", "trunk"}  # NUEVO: solo autopista y carretera principal
ARCHIVO = "estado.json"

# Solo avisa si el cierre menciona alguna de estas palabras (en minusculas).
# Agrega aqui el nombre de la carretera frente a tu fraccionamiento.
PALABRAS = ["pachuca", "actopan", "laredo", "85d", "mex 85"]
# Si una calle que NO te interesa se cuela, agrega aqui parte de su nombre.
EXCLUIR = ["miguel hidalgo"]


def coincide(inc):
    """NUEVO: recibe el incidente completo, no solo el texto.
    Prioriza roadNumbers (MEX 85D / MEX 85) sobre palabras clave."""
    p = inc.get("properties", {})
    vias = " ".join(p.get("roadNumbers") or []).lower()
    texto = f"{vias} {p.get('from', '')} {p.get('to', '')}".lower()
    # La autopista México-Pachuca es MEX 85D (cuota) o MEX 85 (libre)
    if "85d" in vias or "85" in vias:
        return True
    return any(pal in texto for pal in PALABRAS) and not any(x in texto for x in EXCLUIR)


def notificar_telegram(titulo, mensaje):
    if not TG_TOKEN or not TG_CHAT:
        return
    try:
        cuerpo = json.dumps({
            "chat_id": TG_CHAT,
            "text": f"{titulo}\n{mensaje}"[:3500],
        }).encode("utf-8")
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", data=cuerpo,
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as e:
        print("Telegram fallo:", e)


def notificar(titulo, mensaje, prioridad=3, tags=None):
    cuerpo = json.dumps({
        "topic": TOPIC, "title": titulo, "message": mensaje[:1500],
        "priority": prioridad,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://ntfy.sh/", data=cuerpo,
        headers={"Content-Type": "application/json"},
    )
    try:
        urllib.request.urlopen(req, timeout=15).read()
    except urllib.error.HTTPError as e:
        print("ntfy fallo:", e.code, e.read().decode("utf-8", "ignore")[:300])
    except Exception as e:
        print("ntfy fallo:", e)
    notificar_telegram(titulo, mensaje)


def consultar():
    # MODIFICADO: se agregó roadCategory a fields
    campos = "{incidents{geometry{type,coordinates},properties{id,iconCategory,from,to,length,roadNumbers,roadCategory,events{description}}}}"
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
    previos = {k: v for k, v in estado.get("cierres", {}).items() if coincide(v)}

    actuales = {}
    for inc in consultar():
        p = inc.get("properties", {})
        if p.get("iconCategory") not in CATEGORIAS:
            continue
        # NUEVO: filtrar por tipo de vía (solo autopista y carretera principal)
        if p.get("roadCategory") not in CATEGORIAS_VIA:
            continue
        # MODIFICADO: coincide() ahora recibe el incidente completo
        if not coincide(inc):
            continue
        eventos = ", ".join(e.get("description", "") for e in p.get("events", []))
        vias = ", ".join(p.get("roadNumbers") or [])
        texto = f"{vias} {p.get('from', '?')} → {p.get('to', '?')}. {eventos}".strip()
        largo = p.get("length")
        if largo:
            texto += f" (tramo de {int(largo)} m)"
        punto = (inc.get("geometry") or {}).get("coordinates")
        while isinstance(punto, list) and punto and isinstance(punto[0], list):
            punto = punto[len(punto) // 2]
        if isinstance(punto, list) and len(punto) >= 2:
            texto += f"\nhttps://maps.google.com/?q={punto[1]},{punto[0]}"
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