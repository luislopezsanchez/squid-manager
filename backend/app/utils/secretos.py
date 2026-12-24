"""Un secreto guardado solo se reutiliza contra el mismo destino (auditoria 2026-12-24, SEC-1).

Si al probar o al guardar cambia el servidor (host, puerto, URL o cuenta) y la contrasena no se escribe de nuevo,
reutilizar la guardada permitiria enviarla a un servidor propio y leerla: la interfaz la muestra enmascarada, pero
quien pueda editar el destino la obtendria igual."""


def _norm(valores) -> tuple:
    return tuple("" if v is None else str(v).strip() for v in valores)


def cambia_destino(antes, despues) -> bool:
    return _norm(antes) != _norm(despues)


def falta_reescribir(hay_guardado: bool, viene_nuevo: bool, antes, despues) -> bool:
    """True si se iba a reutilizar un secreto guardado contra un destino distinto."""
    return hay_guardado and not viene_nuevo and cambia_destino(antes, despues)


MENSAJE = "Cambiaste el servidor o la cuenta: escribe de nuevo {que} (la guardada solo vale para el destino anterior)."
