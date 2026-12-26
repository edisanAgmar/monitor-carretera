import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

API_KEY = os.environ.get("TOMTOM_API_KEY", "")
DEEPSEEK_KEY = os.environ.get("DEEPSEEK_API_KEY", "")
TOPIC = os.environ.get("NTFY_TOPIC", "")
PROBAR = os.environ.get("PROBAR", "") == "true"
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TG_CHAT = os.environ.get("TELEGRAM_CHAT_ID", "")

# Franja alrededor del corredor México-Pachuca
BBOX = "-99.15,19.45,-98.70,20.15"

CATEGORIAS = {8, 7}
ARCHIVO = "estado.json"
ARCHIVO_USUARIOS = "usuarios.json"
ARCHIVO_EXCLUIR = "excluir.json"
ARCHIVO_REPORTE = "reporte.json"

TZ = timezone(timedelta(hours=-6))

VIAS_INTERES = ["85d", "85", "mex 85", "mex 85d"]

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


def cargar_excluir():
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
    p = inc.get("properties", {})
    vias = " ".join(p.get("roadNumbers") or []).lower()
    texto = f"{vias} {p.get('from', '')} {p.get('to', '')}".lower()
    eventos = " ".join(e.get("description", "") for e in p.get("events", [])).lower()
    todo = f"{texto} {eventos}"

    if any(x in todo for x in EXCLUIR):
        return False
    if any(v in vias for v in VIAS_INTERES):
        return True
    return any(pal in todo for pal in PALABRAS)


def coincide_texto(texto):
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
    except Exception as e:
        print("Routing fallo:", e)
        return None


def mapa_estatico(lat, lon, zoom=12):
    """Genera URL de imagen estática de TomTom centrada en el incidente."""
    q = urllib.parse.urlencode({
        "key": API_KEY,
        "center": f"{lat},{lon}",
        "zoom": zoom,
        "width": 600,
        "height": 300,
        "layer": "basic",
        "style": "main",
        "format": "png",
    })
    return f"https://api.tomtom.com/map/1/staticimage?{q}"


def resumen_con_ia(actuales, viajes):
    """Usa DeepSeek para redactar un resumen humano; si falla, usa texto automático."""
    lista_txt = "\n".join(f"- {v}" for v in list(actuales.values())[:5]) or "- Sin cierres activos"
    viajes_txt = "\n".join(
        f"- {v['nombre']}: salida {v['salida']}, llega {v['llega']} ({v['tiempo_min']} min, retraso {v['retraso_min']} min)"
        for v in viajes
    ) or "- Sin viajes configurados"

    if DEEPSEEK_KEY:
        prompt = (
            "Eres un asistente de tráfico para la autopista México-Pachuca. "
            "Con estos datos reales, escribe un resumen de máximo 3 frases en español, "
            "directo y útil para alguien que va a viajar hoy. Menciona si hay bloqueos, "
            "el retraso estimado y una recomendación breve. No inventes datos.\n\n"
            f"INCIDENTES:\n{lista_txt}\n\nVIAJES:\n{viajes_txt}"
        )
        cuerpo = json.dumps({
            "model": "deepseek-chat",
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.3,
            "max_tokens": 180,
        }).encode("utf-8")
        req = urllib.request.Request(
            "https://api.deepseek.com/chat/completions",
            data=cuerpo,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {DEEPSEEK_KEY}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                data = json.load(r)
                return data["choices"][0]["message"]["content"].strip()
        except Exception as e:
            print("DeepSeek fallo, usando resumen automático:", e)

    # Respaldo automático
    if not actuales:
        return "Sin cierres reportados en tu corredor. El tráfico se ve normal."
    return f"Se detectaron {len(actuales)} incidentes en la México-Pachuca. Revisa los detalles abajo."


def revisar_viajes(estado):
    usuarios = cargar_usuarios()
    if not usuarios:
        return []

    ahora = datetime.now(TZ)
    avisos_enviados = estado.get("avisos", {})
    viajes_reporte = []

    for u in usuarios:
        hh, mm = map(int, u["salida"].split(":"))
        salida = ahora.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if salida <= ahora:
            salida += timedelta(days=1)

        minutos_antes = (salida - ahora).total_seconds() / 60
        avisar_antes = u.get("avisar_antes_min", 30)

        res = calcular_viaje(u["origen"], u["destino"], u["salida"])
        if res:
            viajes_reporte.append({
                "nombre": u["nombre"],
                "salida": u["salida"],
                "llega": res["llega"].strftime("%H:%M"),
                "tiempo_min": res["tiempo_min"],
                "retraso_min": res["retraso_min"],
            })

        if avisar_antes - 15 <= minutos_antes <= avisar_antes + 10:
            clave = f"{u['nombre']}_{salida.strftime('%Y-%m-%d')}"
            if clave in avisos_enviados:
                continue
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
    return viajes_reporte


def main():
    if not API_KEY or not TOPIC:
        raise SystemExit("Faltan los secrets TOMTOM_API_KEY o NTFY_TOPIC")

    if PROBAR:
        notificar("✅ Prueba", "El monitor de carretera funciona.")

    estado = cargar()
    previos = {k: v for k, v in estado.get("cierres", {}).items() if coincide_texto(v)}

    actuales = {}
    incidentes_reporte = []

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

        lat = lon = None
        mapa_url = gmaps_url = ""
        if isinstance(punto, list) and len(punto) >= 2:
            lon, lat = punto[0], punto[1]
            mapa_url = mapa_estatico(lat, lon)
            gmaps_url = f"https://maps.google.com/?q={lat},{lon}"

        actuales[p["id"]] = texto
        incidentes_reporte.append({
            "titulo": f"{vias or 'MEX 85D'} · {p.get('from', '?')} → {p.get('to', '?')}",
            "descripcion": eventos or "Incidente reportado",
            "largo_m": int(largo) if largo else 0,
            "lat": lat,
            "lon": lon,
            "mapa_url": mapa_url,
            "gmaps_url": gmaps_url,
        })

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

    viajes_reporte = revisar_viajes(estado)
    resumen = resumen_con_ia(actuales, viajes_reporte)

    # Calcular estado general
    max_retraso = max((v["retraso_min"] for v in viajes_reporte), default=0)
    if max_retraso >= 20 or len(actuales) >= 3:
        estado_gral = "bloqueado"
    elif max_retraso >= 8 or len(actuales) > 0:
        estado_gral = "lento"
    else:
        estado_gral = "normal"

    reporte = {
        "actualizado": datetime.now(TZ).strftime("%Y-%m-%d %H:%M"),
        "estado": estado_gral,
        "resumen_ia": resumen,
        "incidentes": incidentes_reporte,
        "viajes": viajes_reporte,
    }
    with open(ARCHIVO_REPORTE, "w", encoding="utf-8") as f:
        json.dump(reporte, f, ensure_ascii=False, indent=1)

    nuevo = {
        "inicializado": True,
        "cierres": actuales,
        "avisos": estado.get("avisos", {}),
    }
    if nuevo != estado:
        with open(ARCHIVO, "w", encoding="utf-8") as f:
            json.dump(nuevo, f, ensure_ascii=False, indent=1)

    print(f"Cierres activos: {len(actuales)} | Estado: {estado_gral}")


if __name__ == "__main__":
    main()