"""Rutas de autenticación del admin."""

import asyncio

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.admin import Admin
from app.models.audit_log import AuditLog
from app.services import modules_service
from app.middleware import (
    LOGIN_MAX_PER_USER, _get_client_ip, failed_login_count, login_attempts_exceeded, login_failure_delay,
    record_failed_login,
)
from app.services.notification_service import queue_notification
from app.schemas.auth import Token, AdminResponse
from app.services.auth_service import (
    authenticate_admin, authenticate_proxy_user, create_access_token,
    create_proxy_user_token, get_current_admin,
)
from app.utils import utcnow

router = APIRouter()


_esperar = asyncio.sleep  # nombre propio: las pruebas lo sustituyen sin tocar asyncio


class _LoginFallido(Exception):
    def __init__(self, demora: float, error: HTTPException):
        self.demora, self.error = demora, error


@router.post("/login", response_model=Token)
async def login(
    request: Request,
    background_tasks: BackgroundTasks,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    """La parte de base de datos y bcrypt corre en el pool de hilos; el retraso por intentos fallidos se espera
    con asyncio.sleep, sin ocupar un hilo (auditoria 2026-12-24, ACC-2: con time.sleep de hasta 8 s, unas 30 IP
    tecleando mal bastaban para agotar el pool que comparten todas las rutas)."""
    try:
        return await run_in_threadpool(_login, request, background_tasks, form_data, db)
    except _LoginFallido as f:
        if f.demora:
            await _esperar(f.demora)
        raise f.error


def _login(request: Request, background_tasks: BackgroundTasks, form_data: OAuth2PasswordRequestForm,
           db: Session):
    """Login del administrador. Devuelve un JWT.

    El límite de intentos por cuenta se comprueba DESPUÉS de validar la
    contraseña, nunca antes: si se comprobara antes, cualquiera podría dejar
    sin acceso al admin real mandando unas pocas contraseñas mal escritas
    contra su usuario -sin acertar nunca ni moverse de IP-, porque el 429 le
    llegaría también a él en cuanto quisiera entrar de verdad. Una
    contraseña CORRECTA siempre se acepta, sin importar cuántos intentos
    fallidos previos tenga esa cuenta acumulados; el límite solo frena los
    intentos que YA son incorrectos, que es lo único que hace falta frenar.
    """
    admin = authenticate_admin(db, form_data.username, form_data.password)
    if not admin and modules_service.is_enabled(db, "autoservicio"):
        # Portal de autoservicio: si no es un administrador, puede ser un usuario
        # local del proxy. Su token es de otro tipo y solo abre /api/self/*.
        proxy_user = authenticate_proxy_user(db, form_data.username, form_data.password)
        if proxy_user:
            db.add(AuditLog(
                admin_id=None, admin_username=proxy_user.username,
                action="login", entity="proxy_user", entity_id=proxy_user.id,
            ))
            db.commit()
            return {
                "access_token": create_proxy_user_token(proxy_user),
                "token_type": "bearer",
                "must_change_password": False,
                "role": "user",
            }
    if not admin:
        # En la auditoría (visible para el rol lector) solo va el nombre si la cuenta existe: alguien que escribe su
        # contraseña en el campo de usuario no la deja registrada (auditoría 2026-12-24, ACC-4).
        existe = db.query(Admin.id).filter(Admin.username == form_data.username).first() is not None
        nombre_auditado = form_data.username if existe else "(cuenta inexistente)"
        # Ya perdió (contraseña incorrecta): recién ahora, si la cuenta venía
        # excedida, se devuelve 429 en vez del 401 normal.
        excedido = login_attempts_exceeded(form_data.username)
        record_failed_login(form_data.username)
        intentos = failed_login_count(form_data.username)
        if intentos == LOGIN_MAX_PER_USER:
            # Una vez por ventana: avisa por los canales de «alertas de seguridad» de un posible intento de adivinar claves.
            cuenta = "".join(c for c in nombre_auditado if c.isprintable())[:64]
            queue_notification(
                background_tasks, db, "security_alert", "Intentos fallidos de inicio de sesión",
                f"Se registraron {intentos} intentos fallidos en un minuto contra la cuenta «{cuenta}», "
                f"desde la dirección {_get_client_ip(request)}.",
            )
        # Retraso creciente en la respuesta (no bloquea las contraseñas correctas).
        demora = login_failure_delay(intentos)
        db.add(AuditLog(
            admin_id=None, admin_username=nombre_auditado,
            action="login_failed", entity="admin",
        ))
        db.commit()
        if excedido:
            raise _LoginFallido(demora, HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Demasiados intentos fallidos para esta cuenta. Espera un minuto.",
                headers={"Retry-After": "60"},
            ))
        raise _LoginFallido(demora, HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario o contraseña incorrectos",
            headers={"WWW-Authenticate": "Bearer"},
        ))

    admin.last_login = utcnow()
    db.add(AuditLog(
        admin_id=admin.id, admin_username=admin.username,
        action="login", entity="admin", entity_id=admin.id,
    ))
    db.commit()

    token = create_access_token({"sub": admin.username})
    return {
        "access_token": token,
        "token_type": "bearer",
        "must_change_password": admin.must_change_password,
        "role": admin.role,
    }


@router.post("/logout", status_code=204)
def logout(current_admin: Admin = Depends(get_current_admin), db: Session = Depends(get_db)):
    """Cierra en el servidor todas las sesiones de la cuenta (auditoría 2026-12-24, ACC-3): antes el token seguía
    valiendo hasta caducar (8 h) aunque se pulsara «Salir»."""
    current_admin.sesiones_cerradas_en = utcnow()
    db.add(AuditLog(admin_id=current_admin.id, admin_username=current_admin.username,
                    action="logout", entity="admin", entity_id=current_admin.id))
    db.commit()


@router.get("/me", response_model=AdminResponse)
def get_me(current_admin: Admin = Depends(get_current_admin)):
    """Información del admin autenticado."""
    return current_admin
