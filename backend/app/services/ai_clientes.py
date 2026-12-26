"""Clientes HTTP de los proveedores de IA (generar texto, herramientas,
listar modelos, embeddings de Jina). Separado de ai_service.py (auditoria
CAL-1); ai_service.py los reexporta."""

import json
import logging
import time

import httpx

from app.models.ai_config import AiConfig
from app.models.doc_chunk import EMBEDDING_DIM
from app.services import ai_providers

logger = logging.getLogger(__name__)

_GEMINI_GENERATE_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_GEMINI_MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"

_JINA_EMBED_URL = "https://api.jina.ai/v1/embeddings"
_JINA_EMBED_MODEL = "jina-embeddings-v3"


def _bearer(api_key: str | None) -> dict:
    """Cabecera de autorización; vacía si el proveedor no pide clave (Ollama en la red, servicios propios)."""
    return {"Authorization": f"Bearer {api_key}"} if api_key else {}


class AiServiceError(Exception):
    """Error de configuración o de la API del proveedor, para mostrar al admin."""


# 503 ("high demand") y 429 (límite de cuota) son transitorios por
# naturaleza, no un error de la petición en sí -visto en vivo con
# gemini-3.6-flash, consistente varias veces seguidas en cuestión de
# segundos-. Reintentar unas pocas veces con una espera corta es lo que
# haría cualquiera a mano; no hace falta que el admin lo haga él mismo cada
# vez que pregunta algo.
_CODIGOS_REINTENTABLES = (429, 503)
_REINTENTOS = 3
_ESPERA_ENTRE_REINTENTOS = 3.0

# El reindexado (proceso de fondo, nadie mirando la pantalla) puede permitirse
# insistir varias veces. Una pregunta en vivo del Asistente no: el admin está
# esperando la respuesta en pantalla, y con 3 reintentos de hasta 60s cada uno
# la espera real llega a ~3 minutos antes de mostrar cualquier error -se sintió
# "colgado" en vivo con Gemini devolviendo 503 "high demand"-. Para ese camino
# interactivo alcanza con un solo reintento corto: si el proveedor sigue
# fallando después de eso, mejor avisar ya que seguir insistiendo en silencio.
_REINTENTOS_INTERACTIVO = 1
_ESPERA_ENTRE_REINTENTOS_INTERACTIVO = 2.0


def _post_con_reintentos(
    url: str,
    headers: dict,
    body: dict,
    timeout: float,
    reintentos: int = _REINTENTOS,
    espera: float = _ESPERA_ENTRE_REINTENTOS,
) -> httpx.Response:
    ultimo_error: Exception | None = None
    for intento in range(1, reintentos + 1):
        try:
            r = httpx.post(url, headers=headers, json=body, timeout=timeout)
            if r.status_code in _CODIGOS_REINTENTABLES and intento < reintentos:
                logger.warning(
                    "Proveedor de IA devolvió %d (intento %d/%d), reintentando...",
                    r.status_code, intento, reintentos,
                )
                time.sleep(espera)
                continue
            r.raise_for_status()
            return r
        except httpx.HTTPStatusError:
            raise
        except httpx.HTTPError as e:
            ultimo_error = e
            if intento < reintentos:
                time.sleep(espera)
                continue
            raise
    raise ultimo_error  # pragma: no cover - inalcanzable, el bucle siempre retorna o lanza


# --- Embeddings (siempre Jina AI, ver nota al principio del archivo) --------

def _jina_embed(texto: str, api_key: str, task: str) -> list[float]:
    """Pide un embedding a Jina AI, con la dimensión fija del proyecto.

    `task` distingue indexar documentos (`retrieval.passage`) de buscar con
    una pregunta (`retrieval.query`): son embeddings asimétricos a propósito
    -Jina entrena un adaptador LoRA distinto según el rol-, y usar el mismo
    para los dos lados empeora la búsqueda.
    """
    body = {
        "model": _JINA_EMBED_MODEL,
        "task": task,
        "dimensions": EMBEDDING_DIM,
        "input": [texto],
    }
    try:
        r = _post_con_reintentos(_JINA_EMBED_URL, _bearer(api_key), body, timeout=30)
    except httpx.HTTPStatusError as e:
        raise AiServiceError(f"Jina AI rechazó la petición de embedding: {e.response.text[:300]}")
    except httpx.HTTPError as e:
        raise AiServiceError(f"No se pudo conectar con Jina AI: {e}")

    datos = r.json().get("data") or []
    valores = datos[0].get("embedding") if datos else None
    if not valores:
        raise AiServiceError("Jina AI no devolvió un embedding válido.")
    return valores


def probar_jina(api_key: str) -> int:
    """Prueba la key de Jina pidiendo un embedding de una palabra corta.

    Devuelve la dimensión obtenida -confirma que la key funciona y que
    coincide con lo que espera la tabla (768), sin gastar más que una
    llamada mínima.
    """
    vector = _jina_embed("prueba de conexión", api_key, "retrieval.passage")
    return len(vector)


def _error_proveedor(nombre: str, e: httpx.HTTPStatusError) -> AiServiceError:
    """Traduce un error HTTP del proveedor a un mensaje claro para el usuario.

    429/503 son los casos que motivaron esto -límite de cuota agotado o el
    proveedor saturado-, y son justo los que un admin necesita distinguir de
    "la pregunta está mal" o "hay un bug": acá no hay nada que arreglar del
    lado de SquidManager, hay que esperar o cambiar de proveedor/modelo en
    Configuración.
    """
    if e.response.status_code == 429:
        return AiServiceError(
            f"{nombre} rechazó la petición: se agotó el límite de uso de la API key "
            "(código 429). Esperá a que se renueve la cuota o cambiá de proveedor/"
            "modelo en Configuración."
        )
    if e.response.status_code == 503:
        return AiServiceError(
            f"{nombre} no está disponible en este momento (alta demanda, código 503). "
            "Probá de nuevo en un momento."
        )
    return AiServiceError(f"{nombre} rechazó la petición: {e.response.text[:300]}")


# --- Proveedores: generación de la respuesta (Gemini u Ollama Cloud) --------

def _gemini_generar(system: str, prompt: str, api_key: str, model: str, interactivo: bool = False) -> str:
    url = _GEMINI_GENERATE_URL.format(model=model)
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "systemInstruction": {"parts": [{"text": system}]},
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 2048},
    }
    reintentos = _REINTENTOS_INTERACTIVO if interactivo else _REINTENTOS
    espera = _ESPERA_ENTRE_REINTENTOS_INTERACTIVO if interactivo else _ESPERA_ENTRE_REINTENTOS
    try:
        # 60s, no 30: a diferencia de un embedding (rápido, texto corto), una
        # respuesta generada puede tardar bastante más bajo demanda alta -se
        # vio en vivo: un 503 "high demand" seguido de un timeout a 30s en el
        # reintento con el mismo modelo-.
        r = _post_con_reintentos(
            url, {"x-goog-api-key": api_key}, body, timeout=60,
            reintentos=reintentos, espera=espera,
        )
    except httpx.HTTPStatusError as e:
        raise _error_proveedor("Gemini", e)
    except httpx.HTTPError as e:
        raise AiServiceError(f"No se pudo conectar con Gemini: {e}")

    candidatos = r.json().get("candidates") or []
    if not candidatos:
        raise AiServiceError("Gemini no devolvió ninguna respuesta (puede haber bloqueado el contenido).")
    if candidatos[0].get("finishReason") == "MAX_TOKENS":
        # Se corta la respuesta a mitad de frase sin ningún aviso salvo este
        # campo -visto en vivo con maxOutputTokens=800-. Mejor decirlo claro
        # que entregar una respuesta que parece completa y no lo está.
        logger.warning("Respuesta de Gemini cortada por MAX_TOKENS")
    partes = candidatos[0].get("content", {}).get("parts") or []
    texto = "".join(p.get("text", "") for p in partes).strip()
    if not texto:
        raise AiServiceError("Gemini devolvió una respuesta vacía.")
    return texto


def _ollama_cloud_generar(system: str, prompt: str, api_key: str, model: str, interactivo: bool = False) -> str:
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "stream": False,
    }
    reintentos = _REINTENTOS_INTERACTIVO if interactivo else _REINTENTOS
    espera = _ESPERA_ENTRE_REINTENTOS_INTERACTIVO if interactivo else _ESPERA_ENTRE_REINTENTOS
    try:
        r = _post_con_reintentos(
            "https://ollama.com/api/chat",
            _bearer(api_key),
            body,
            timeout=60,
            reintentos=reintentos,
            espera=espera,
        )
    except httpx.HTTPStatusError as e:
        raise _error_proveedor("Ollama Cloud", e)
    except httpx.HTTPError as e:
        raise AiServiceError(f"No se pudo conectar con Ollama Cloud: {e}")

    contenido = (r.json().get("message") or {}).get("content", "").strip()
    if not contenido:
        raise AiServiceError("Ollama Cloud devolvió una respuesta vacía.")
    return contenido


_ANTHROPIC_VERSION = "2023-06-01"
_ANTHROPIC_MAX_TOKENS = 2048


def _anthropic_headers(api_key: str) -> dict:
    return {"x-api-key": api_key, "anthropic-version": _ANTHROPIC_VERSION}


def _anthropic_generar(system: str, prompt: str, api_key: str, model: str, interactivo: bool = False) -> str:
    body = {"model": model, "max_tokens": _ANTHROPIC_MAX_TOKENS, "system": system,
            "messages": [{"role": "user", "content": prompt}]}
    reintentos = _REINTENTOS_INTERACTIVO if interactivo else _REINTENTOS
    espera = _ESPERA_ENTRE_REINTENTOS_INTERACTIVO if interactivo else _ESPERA_ENTRE_REINTENTOS
    try:
        r = _post_con_reintentos(f"{ai_providers.PROVEEDORES['anthropic']['url']}/messages",
                                 _anthropic_headers(api_key), body, timeout=60, reintentos=reintentos, espera=espera)
    except httpx.HTTPStatusError as e:
        raise _error_proveedor("Anthropic", e)
    except httpx.HTTPError as e:
        raise AiServiceError(f"No se pudo conectar con Anthropic: {e}")
    texto = "".join(b.get("text", "") for b in (r.json().get("content") or []) if b.get("type") == "text").strip()
    if not texto:
        raise AiServiceError("Anthropic devolvió una respuesta vacía.")
    return texto


def _anthropic_generar_con_herramientas(messages: list[dict], tools: list[dict], api_key: str, model: str, system: str) -> dict:
    body = {
        "model": model, "max_tokens": _ANTHROPIC_MAX_TOKENS, "system": system, "messages": messages,
        "tools": [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools],
    }
    try:
        r = _post_con_reintentos(f"{ai_providers.PROVEEDORES['anthropic']['url']}/messages", _anthropic_headers(api_key), body,
                                 timeout=60, reintentos=_REINTENTOS_INTERACTIVO, espera=_ESPERA_ENTRE_REINTENTOS_INTERACTIVO)
    except httpx.HTTPStatusError as e:
        raise _error_proveedor("Anthropic", e)
    except httpx.HTTPError as e:
        raise AiServiceError(f"No se pudo conectar con Anthropic: {e}")
    bloques = r.json().get("content") or []
    usos = [b for b in bloques if b.get("type") == "tool_use"]
    if usos:
        return {"tipo": "tool_calls",
                "llamadas": [{"id": b.get("id"), "nombre": b.get("name"), "argumentos": b.get("input") or {}} for b in usos],
                "mensaje_bruto": {"role": "assistant", "content": bloques}}
    texto = "".join(b.get("text", "") for b in bloques if b.get("type") == "text").strip()
    if not texto:
        raise AiServiceError("Anthropic devolvió una respuesta vacía.")
    return {"tipo": "texto", "contenido": texto}


def _listar_modelos_anthropic(api_key: str) -> list[str]:
    try:
        r = httpx.get(f"{ai_providers.PROVEEDORES['anthropic']['url']}/models?limit=100", headers=_anthropic_headers(api_key), timeout=20)
        r.raise_for_status()
    except httpx.HTTPStatusError as e:
        raise AiServiceError(f"Anthropic rechazó la petición: {e.response.text[:300]}")
    except httpx.HTTPError as e:
        raise AiServiceError(f"No se pudo conectar con Anthropic: {e}")
    return sorted(m["id"] for m in (r.json().get("data") or []) if m.get("id"))


# Proveedores que exponen el formato estándar de OpenAI
# (`POST {base_url}/chat/completions`, `choices[0].message.content`) — la
# gran mayoría de los que ofrecen un nivel gratis generoso lo hacen, así que
# sumar uno nuevo es agregar una fila acá, no escribir un adaptador nuevo.
# Verificado en la documentación oficial de cada uno antes de sumarlo, no
# asumido por parecido de nombre.
_PROVEEDORES_OPENAI_COMPATIBLE = {
    "nvidia_nim": ("https://integrate.api.nvidia.com/v1", "NVIDIA NIM"),
    "groq": ("https://api.groq.com/openai/v1", "Groq"),
}


def _openai_compatible_generar(
    system: str, prompt: str, api_key: str, model: str, base_url: str, nombre: str,
    interactivo: bool = False,
) -> str:
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
    }
    reintentos = _REINTENTOS_INTERACTIVO if interactivo else _REINTENTOS
    espera = _ESPERA_ENTRE_REINTENTOS_INTERACTIVO if interactivo else _ESPERA_ENTRE_REINTENTOS
    try:
        r = _post_con_reintentos(
            f"{base_url}/chat/completions",
            _bearer(api_key),
            body,
            timeout=60,
            reintentos=reintentos,
            espera=espera,
        )
    except httpx.HTTPStatusError as e:
        raise _error_proveedor(nombre, e)
    except httpx.HTTPError as e:
        raise AiServiceError(f"No se pudo conectar con {nombre}: {e}")

    choices = r.json().get("choices") or []
    if not choices:
        raise AiServiceError(f"{nombre} no devolvió ninguna respuesta.")
    contenido = (choices[0].get("message") or {}).get("content", "").strip()
    if not contenido:
        raise AiServiceError(f"{nombre} devolvió una respuesta vacía.")
    return contenido


# --- Modo agéntico: generación con herramientas (tool calling) -------------
#
# Solo Gemini y los proveedores OpenAI-compatible (Groq, NVIDIA NIM): son los
# que se verificaron contra su documentación oficial antes de sumar esto (ver
# docs/project-log.md). Ollama Cloud queda fuera del modo agéntico -no se
# confirmó su soporte- pero sigue funcionando igual que siempre para el modo
# de solo documentación.

def _gemini_generar_con_herramientas(contents: list[dict], tools: list[dict], api_key: str, model: str, system: str) -> dict:
    url = _GEMINI_GENERATE_URL.format(model=model)
    body = {
        "contents": contents,
        "systemInstruction": {"parts": [{"text": system}]},
        "tools": [{"functionDeclarations": tools}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 2048},
    }
    try:
        r = _post_con_reintentos(
            url, {"x-goog-api-key": api_key}, body, timeout=60,
            reintentos=_REINTENTOS_INTERACTIVO, espera=_ESPERA_ENTRE_REINTENTOS_INTERACTIVO,
        )
    except httpx.HTTPStatusError as e:
        raise _error_proveedor("Gemini", e)
    except httpx.HTTPError as e:
        raise AiServiceError(f"No se pudo conectar con Gemini: {e}")

    candidatos = r.json().get("candidates") or []
    if not candidatos:
        raise AiServiceError("Gemini no devolvió ninguna respuesta (puede haber bloqueado el contenido).")
    partes = candidatos[0].get("content", {}).get("parts") or []

    llamadas = []
    texto = ""
    for p in partes:
        if "functionCall" in p:
            fc = p["functionCall"]
            llamadas.append({"id": None, "nombre": fc.get("name"), "argumentos": fc.get("args") or {}})
        elif "text" in p:
            texto += p["text"]

    if llamadas:
        return {"tipo": "tool_calls", "llamadas": llamadas, "mensaje_bruto": {"role": "model", "parts": partes}}
    texto = texto.strip()
    if not texto:
        raise AiServiceError("Gemini devolvió una respuesta vacía.")
    return {"tipo": "texto", "contenido": texto}


def _openai_compatible_generar_con_herramientas(
    messages: list[dict], tools: list[dict], api_key: str, model: str, base_url: str, nombre: str,
) -> dict:
    body = {
        "model": model,
        "messages": messages,
        "tools": [{"type": "function", "function": t} for t in tools],
    }
    try:
        r = _post_con_reintentos(
            f"{base_url}/chat/completions",
            _bearer(api_key),
            body, timeout=60,
            reintentos=_REINTENTOS_INTERACTIVO, espera=_ESPERA_ENTRE_REINTENTOS_INTERACTIVO,
        )
    except httpx.HTTPStatusError as e:
        raise _error_proveedor(nombre, e)
    except httpx.HTTPError as e:
        raise AiServiceError(f"No se pudo conectar con {nombre}: {e}")

    choices = r.json().get("choices") or []
    if not choices:
        raise AiServiceError(f"{nombre} no devolvió ninguna respuesta.")
    mensaje = choices[0].get("message") or {}
    tool_calls = mensaje.get("tool_calls")

    if tool_calls:
        llamadas = []
        for tc in tool_calls:
            fn = tc.get("function", {})
            try:
                argumentos = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                argumentos = {}
            llamadas.append({"id": tc.get("id"), "nombre": fn.get("name"), "argumentos": argumentos})
        return {"tipo": "tool_calls", "llamadas": llamadas, "mensaje_bruto": mensaje}

    contenido = (mensaje.get("content") or "").strip()
    if not contenido:
        raise AiServiceError(f"{nombre} devolvió una respuesta vacía.")
    return {"tipo": "texto", "contenido": contenido}


# --- Listado de modelos disponibles (para probar la key antes de guardar) ---

def _listar_modelos_gemini(api_key: str) -> list[str]:
    try:
        r = httpx.get(_GEMINI_MODELS_URL, headers={"x-goog-api-key": api_key}, timeout=20)
        r.raise_for_status()
    except httpx.HTTPStatusError as e:
        raise AiServiceError(f"Gemini rechazó la petición: {e.response.text[:300]}")
    except httpx.HTTPError as e:
        raise AiServiceError(f"No se pudo conectar con Gemini: {e}")

    modelos = r.json().get("models") or []
    return sorted(
        m["name"].removeprefix("models/")
        for m in modelos
        if "generateContent" in (m.get("supportedGenerationMethods") or []) and m.get("name")
    )


def _listar_modelos_openai_compatible(base_url: str, api_key: str, nombre: str) -> list[str]:
    try:
        r = httpx.get(f"{base_url}/models", headers=_bearer(api_key), timeout=20)
        r.raise_for_status()
    except httpx.HTTPStatusError as e:
        raise AiServiceError(f"{nombre} rechazó la petición: {e.response.text[:300]}")
    except httpx.HTTPError as e:
        raise AiServiceError(f"No se pudo conectar con {nombre}: {e}")

    datos = r.json().get("data") or []
    return sorted(m["id"] for m in datos if m.get("id"))


# Ollama Cloud expone chat en `/api/chat` (ver _ollama_cloud_generar), pero
# para *listar* modelos sí ofrece el endpoint OpenAI-compatible estándar
# -no hace falta un formato aparte solo para esto-.
_OLLAMA_CLOUD_BASE_URL = "https://ollama.com/v1"


def _datos_proveedor(provider: str, base_url: str | None) -> tuple[dict, str]:
    """(entrada del catálogo, URL efectiva). Falla con un mensaje claro si el proveedor no existe
    o si uno personalizado no trae su URL."""
    info = ai_providers.obtener(provider)
    if info is None:
        raise AiServiceError(f"Proveedor desconocido: {provider!r}")
    url = ai_providers.url_efectiva(provider, base_url)
    if info["tipo"] == "openai" and not url:
        raise AiServiceError("Falta la URL base del proveedor (por ejemplo https://mi-servidor/v1).")
    return info, url


def listar_modelos(provider: str, api_key: str | None, base_url: str | None = None) -> list[str]:
    """Modelos de chat disponibles para esa clave/URL: respalda «Probar conexión»
    (si no falla, la conexión funciona) y deja elegir el modelo de una lista real."""
    info, url = _datos_proveedor(provider, base_url)
    if info["requiere_clave"] and not api_key:
        raise AiServiceError("Falta la API key a probar.")
    if info["tipo"] == "gemini":
        return _listar_modelos_gemini(api_key)
    if info["tipo"] == "anthropic":
        return _listar_modelos_anthropic(api_key)
    if info["tipo"] == "ollama":
        return _listar_modelos_openai_compatible(_OLLAMA_CLOUD_BASE_URL, api_key, info["nombre"])
    return _listar_modelos_openai_compatible(url, api_key, info["nombre"])


def generar_respuesta(system: str, prompt: str, config: AiConfig, interactivo: bool = False) -> str:
    """Genera una respuesta con el proveedor configurado.

    `interactivo=True` es el camino de una pregunta del Asistente en vivo -el
    admin está esperando en pantalla, así que reintenta menos y más rápido
    (ver nota junto a `_REINTENTOS_INTERACTIVO`)-."""
    info, url = _datos_proveedor(config.provider, getattr(config, "base_url", None))
    if info["tipo"] == "gemini":
        return _gemini_generar(system, prompt, config.api_key, config.chat_model, interactivo=interactivo)
    if info["tipo"] == "anthropic":
        return _anthropic_generar(system, prompt, config.api_key, config.chat_model, interactivo=interactivo)
    if info["tipo"] == "ollama":
        return _ollama_cloud_generar(system, prompt, config.api_key, config.chat_model, interactivo=interactivo)
    return _openai_compatible_generar(system, prompt, config.api_key, config.chat_model, url, info["nombre"], interactivo=interactivo)
