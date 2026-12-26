import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

API_KEY = os.environ.get("TOMTOM_API_KEY", "")
TOPIC = os.environ.get("NTFY_TOPIC", "")
PROBAR = os.environ.get("PROBAR", "") == "true"
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")

# Franja alrededor del corredor
BBOX = "-99.15,19.45,-98.70,20.15"

CATEGORIAS = {8, 7}   # 8 = carretera cerrada, 7 = carril cerrado
ARCHIVO = "estado.json"
ARCHIVO_USUARIOS = "usuarios.json"
ARCHIVO_EXCLUIR = "excluir.json"

# Zona horaria de México Centro (UTC-6)
TZ = timezone(timedelta(hours=-6))

# ============ CONFIGURACIÓN DE FILTROS ============

# Números de carretera que SÍ te interesan (MEX 85D / MEX 85)
VIAS_INTERES = ["85d", "85", "mex 85", "mex 85d"]

# Palabras clave que indican que el incidente es en tu corredor
PALABRAS = [
    "pachuca",
    "actopan",
    "laredo",
    "colonia santa julia",
    "indios verdes",
    "autopista méxico-pachuca",
    "mex 85",
    "85d",
]

# Lista por defecto si excluir.json no existe o falla
EXCLUIR_DEFAULT = [
    "miguel hidalgo",
    "tepojaco",
    "tizayuca",
    "san josé",
    "don antonio",
    "fuentes de tizayuca",
    "haciendas de tizayuca",
    "davivir",
    "zacacalco",
    "cydecsa",
]

# =================================================


def cargar_excluir():
    """Lee la lista de exclusión desde excluir.json."""
    try:
        with open(ARCHIVO_EXCLUIR, encoding="utf-8") as f:
            data = json.load(f)
            lista = data.get("excluir", [])
            if isinstance(lista, list) and lista:
                return [str(x).lower().strip() for x in lista]
    except Exception:
        pass
    return EXCLUIR_DEFAULT


EXCLUIR = cargar_excluir()


def coincide(inc):
    """Recibe el incidente completo de TomTom."""
    p = inc.get("properties", {})
    vias = " ".join(p.get("roadNumbers") or []).lower()
    texto = f"{vias} {p.get('from', '')} {p.get('to', '')}".lower()
    eventos = " ".join(e.get("description", "") for e in p.get("events", [])).lower()
    todo = f"{texto} {eventos}"

    # Primero: si está en la lista de exclusión, fuera
    if any(x in todo for x in EXCLUIR):
        return False
    # Después: si el número de carretera coincide
    if any(v in vias for v in VIAS_INTERES):
        return True
    # Finalmente: palabras clave
    return any(pal in todo for pal in PALABRAS)


def coincide_texto(texto):
    """Para los cierres ya guardados en estado.json (strings)."""
    t = texto.lower()
    if any(x in t for x in EXCLUIR):
        return False
    return any(p in t for p in PALABRAS)


def notificar_telegram(titulo, mensaje):
    if not TG_TOKEN or not TG_CHAT:
        return
    try:
        cuerpo = json.dumps({
            "chat_id": TG_CHAT,
            "text": f"{titulo}\n{mensaje}"[:3500],
        }).encode("utf-8")
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            data=cuerpo,
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as e:
        print("Telegram fallo:", e)


def enviar_ntfy(topic, titulo, mensaje, prioridad=3, tags=None):
    cuerpo = json.dumps({
        "topic": topic,
        "title": titulo,
        "message": mensaje[:1500],
        "priority": prioridad,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://ntfy.sh/",
        data=cuerpo,
        headers={"Content-Type": "application/json"},
    )
    try:
        urllib.request.urlopen(req, timeout=15).read()
    except urllib.error.HTTPError as e:
        print("ntfy fallo:", e.code, e.read().decode("utf-8", "ignore")[:300])
    except Exception as e:
        print("ntfy fallo:", e)


def notificar(titulo, mensaje, prioridad=3, tags=None):
    enviar_ntfy(TOPIC, titulo, mensaje, prioridad, tags)
    notificar_telegram(titulo, mensaje)


def consultar():
    campos = "{incidents{geometry{type,coordinates},properties{id,iconCategory,from,to,length,roadNumbers,events{description}}}}"
    q = urllib.parse.urlencode({
        "key": API_KEY,
        "bbox": BBOX,
        "fields": campos,
        "categoryFilter": "8,7",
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
        return {"inicializado": False, "cierres": {}, "avisos": {}}


def cargar_usuarios():
    try:
        with open(ARCHIVO_USUARIOS, encoding="utf-8") as f:
            return json.load(f).get("usuarios", [])
    except Exception:
        return []


def calcular_viaje(origen, destino, hora_salida):
    ahora = datetime.now(TZ)
    hh, mm = map(int, hora_salida.split(":"))
    salida = ahora.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if salida <= ahora:
        salida += timedelta(days=1)

    depart_at = salida.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    q = urllib.parse.urlencode({
        "key": API_KEY,
        "departAt": depart_at,
        "traffic": "true",
        "travelMode": "car",
    })
    url = f"https://api.tomtom.com/routing/1/calculateRoute/{origen}:{destino}/json?{q}"
    try:
        with urllib.request.urlopen(url, timeout=25) as r:
            data = json.load(r)
        resumen = data["routes"][0]["summary"]
        tiempo_seg = resumen["travelTimeInSeconds"]
        retraso_seg = resumen.get("trafficDelayInSeconds", 0)
        return {
            "salida": salida,
            "tiempo_min": round(tiempo_seg / 60),
            "retraso_min": round(retraso_seg / 60),
            "llega": salida + timedelta(seconds=tiempo_seg),
        }
    except urllib.error.HTTPError as e:
        print("Routing fallo:", e.code, e.read().decode("utf-8", "ignore")[:500])
        return None
    except Exception as e:
        print("Routing fallo:", e)
        return None


def revisar_viajes(estado):
    usuarios = cargar_usuarios()
    if not usuarios:
        return

    ahora = datetime.now(TZ)
    avisos_enviados = estado.get("avisos", {})

    for u in usuarios:
        hh, mm = map(int, u["salida"].split(":"))
        salida = ahora.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if salida <= ahora:
            salida += timedelta(days=1)

        minutos_antes = (salida - ahora).total_seconds() / 60
        avisar_antes = u.get("avisar_antes_min", 30)

        if avisar_antes - 10 <= minutos_antes <= avisar_antes + 5:
            clave = f"{u['nombre']}_{salida.strftime('%Y-%m-%d')}"
            if clave in avisos_enviados:
                continue

            res = calcular_viaje(u["origen"], u["destino"], u["salida"])
            if not res:
                continue

            hora_llegada = res["llega"].strftime("%H:%M")
            mensaje = (
                f"Salida: {u['salida']} → Llegada estimada: {hora_llegada}\n"
                f"Tiempo de viaje: {res['tiempo_min']} min\n"
                f"Retraso por tráfico: {res['retraso_min']} min"
            )
            topic_usuario = u.get("topic_ntfy") or TOPIC
            enviar_ntfy(topic_usuario, f"🚗 {u['nombre']}: hora de salir", mensaje, 4)
            notificar_telegram(f"🚗 {u['nombre']}: hora de salir", mensaje)
            avisos_enviados[clave] = True

    estado["avisos"] = avisos_enviados


def main():
    if not API_KEY or not TOPIC:
        raise SystemExit("Faltan los secrets TOMTOM_API_KEY o NTFY_TOPIC")

    if PROBAR:
        notificar("✅ Prueba", "El monitor de carretera funciona.")

    estado = cargar()
    previos = {k: v for k, v in estado.get("cierres", {}).items() if coincide_texto(v)}

    actuales = {}
    for inc in consultar():
        p = inc.get("properties", {})
        if p.get("iconCategory") not in CATEGORIAS:
            continue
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
        texto = f"Monitor activo. {len(lista)} cierres en tus vías."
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

    revisar_viajes(estado)

    nuevo = {
        "inicializado": True,
        "cierres": actuales,
        "avisos": estado.get("avisos", {}),
    }
    if nuevo != estado:
        with open(ARCHIVO, "w", encoding="utf-8") as f:
            json.dump(nuevo, f, ensure_ascii=False, indent=1)
    print(f"Cierres activos: {len(actuales)}")


if __name__ == "__main__":
    main()