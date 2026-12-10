"""
Seguridad - Informe 2 Sec 9 / 10 / 11
Bloqueo por intentos, auditoria y control de roles.
Compatible con las 2 formas de llamar que usa views.py:
  registrar_log(usuario, accion, detalle)
  registrar_log(usuario, rol, accion, detalle, punto)
  tiempo_bloqueo(usuario)  -> segundos restantes
  tiempo_bloqueo(5)       -> minutos de bloqueo por intentos
"""
import logging
from functools import wraps
from django.core.cache import cache
from django.shortcuts import redirect
from django.utils import timezone

logger = logging.getLogger("savanna.seguridad")

INTENTOS_MAXIMOS = 5
TIEMPO_BLOQUEO_SEGUNDOS = 900  # 15 minutos
TIEMPO_BLOQUEO_MINUTOS = 15

def _nombre_usuario(usuario):
    if usuario is None:
        return "anonimo"
    if isinstance(usuario, (int, float)):
        return str(usuario)
    return getattr(usuario, "username", None) or str(usuario)

def _clave_intentos(usuario):
    return f"seguridad_intentos_{_nombre_usuario(usuario)}"

def _clave_bloqueo(usuario):
    return f"seguridad_bloqueo_{_nombre_usuario(usuario)}"

def registrar_log(*args, **kwargs):
    # Soporta kwargs
    if kwargs:
        usuario = kwargs.get("usuario", kwargs.get("username", "anonimo"))
        accion = kwargs.get("accion", "")
        detalle = kwargs.get("detalle", "")
        punto = kwargs.get("punto_venta", kwargs.get("punto", ""))
        rol = kwargs.get("rol", "")
    elif len(args) == 5:
        # registrar_log(usuario, rol, accion, detalle, punto)
        usuario, rol, accion, detalle, punto = args
    elif len(args) == 4:
        # Puede ser (usuario, rol, accion, detalle) o (usuario, accion, detalle, request)
        if args[1] in ("ADMIN", "CAJERO", "MESERO", "COCINA", "", None):
            usuario, rol, accion, detalle = args
            punto = ""
        else:
            usuario, accion, detalle = args[0], args[1], args[2]
            rol, punto = "", ""
    elif len(args) == 3:
        usuario, accion, detalle = args
        rol, punto = "", ""
    elif len(args) == 2:
        usuario, accion = args
        detalle, rol, punto = "", "", ""
    elif len(args) == 1:
        usuario = args[0]
        accion, detalle, rol, punto = "", "", "", ""
    else:
        return False

    nombre = _nombre_usuario(usuario)
    ip = ""
    request = kwargs.get("request")
    if request is not None:
        try:
            ip = request.META.get("REMOTE_ADDR", "") or ""
        except Exception:
            ip = ""
    mensaje = f"[{timezone.now()}] usuario={nombre} rol={rol} accion={accion} detalle={detalle} punto={punto} ip={ip}"
    logger.info(mensaje)
    try:
        from .models import LogAccion
        LogAccion.objects.create(
            usuario=nombre,
            rol=rol or "CAJERO",
            accion=accion or "LOG",
            detalle=f"{detalle} | punto: {punto}" if punto else detalle,
            punto_venta=punto or "",
        )
    except Exception:
        try:
            from .models import AuditLog
            AuditLog.objects.create(usuario=nombre, accion=accion, detalle=detalle, ip=ip)
        except Exception:
            pass
    return True

def tiempo_bloqueo(usuario_o_intentos):
    # Si le pasan un numero (intentos), devuelve minutos de bloqueo
    if isinstance(usuario_o_intentos, (int, float)):
        if usuario_o_intentos >= INTENTOS_MAXIMOS:
            return TIEMPO_BLOQUEO_MINUTOS
        return 0
    # Si le pasan usuario, devuelve segundos restantes en cache
    segundos = cache.get(_clave_bloqueo(usuario_o_intentos))
    if segundos is None:
        return 0
    return int(segundos)

def esta_bloqueado(usuario):
    return tiempo_bloqueo(usuario) > 0

def registrar_intento_fallido(usuario):
    clave = _clave_intentos(usuario)
    intentos = cache.get(clave, 0) + 1
    cache.set(clave, intentos, timeout=TIEMPO_BLOQUEO_SEGUNDOS)
    if intentos >= INTENTOS_MAXIMOS:
        cache.set(_clave_bloqueo(usuario), TIEMPO_BLOQUEO_SEGUNDOS, timeout=TIEMPO_BLOQUEO_SEGUNDOS)
        registrar_log(usuario, "BLOQUEO_CUENTA", f"Bloqueo por {intentos} intentos fallidos")
        return True
    return False

def limpiar_intentos(usuario):
    cache.delete(_clave_intentos(usuario))
    cache.delete(_clave_bloqueo(usuario))
    return True

def es_admin(user):
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    return getattr(user, "is_staff", False) or getattr(user, "is_superuser", False)

def es_cajero(user):
    if user is None or not getattr(user, "is_authenticated", False):
        return False
    return not es_admin(user)

def rol_requerido(rol_exigido):
    """Decorador para views.py: @rol_requerido('ADMIN') - revisa session['rol']"""
    def decorador(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            rol_sesion = (request.session.get("rol") or "").upper()
            # ADMIN puede entrar a todo, los demas solo a su rol
            if rol_sesion == "ADMIN":
                return view_func(request, *args, **kwargs)
            if rol_sesion != rol_exigido.upper():
                return redirect("/login/")
            return view_func(request, *args, **kwargs)
        return _wrapped
    return decorador