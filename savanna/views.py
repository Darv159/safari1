from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.contrib import messages
from django.core.paginator import Paginator
from django.utils import timezone
from django.db.models import Q, Sum
from django.template import TemplateDoesNotExist
from django.conf import settings
from datetime import timedelta
import json
import re
from .models import Usuario, PuntoVenta, LogAccion, Mesa, Venta, DetalleVenta, Producto, Ticket, Pedido, AperturaJornada, TrabajadorFiado, Fiado

import logging
from functools import wraps
from django.core.cache import cache
logger_seguridad = logging.getLogger("savanna.seguridad")
INTENTOS_MAXIMOS = 5
TIEMPO_BLOQUEO_SEGUNDOS = 900
TIEMPO_BLOQUEO_MINUTOS = 15

def _es_rut(txt):
    if not txt:
        return False
    s = str(txt).strip().replace('.', '').replace('-', '').replace(' ', '').upper()
    if len(s) < 7:
        return False
    return bool(re.match(r'^\d{7,8}[0-9K]$', s))

def _nombre_usuario_seg(usuario):
    if usuario is None:
        return "anonimo"
    if isinstance(usuario, (int, float)):
        return str(usuario)
    return getattr(usuario, "username", None) or str(usuario)

def _clave_bloqueo_seg(usuario):
    return f"seguridad_bloqueo_{_nombre_usuario_seg(usuario)}"

def registrar_log(*args, **kwargs):
    # Soporta las 2 formas que usas: 5 args y 3 args
    if kwargs:
        usuario = kwargs.get("usuario", "")
        rol = kwargs.get("rol", "")
        accion = kwargs.get("accion", "")
        detalle = kwargs.get("detalle", "")
        punto = kwargs.get("punto_venta", kwargs.get("punto", ""))
    elif len(args) == 5:
        usuario, rol, accion, detalle, punto = args
    elif len(args) == 4:
        usuario, rol, accion, detalle = args
        punto = ""
    elif len(args) == 3:
        usuario, accion, detalle = args
        rol = ""
        punto = ""
    else:
        return False

    nombre = _nombre_usuario_seg(usuario)
    # Si usuario es objeto, saca el username
    if hasattr(usuario, 'username'):
        nombre = usuario.username
    elif usuario is not None:
        nombre = str(usuario)

    # Si punto es objeto PuntoVenta, saca el nombre
    if punto is not None and hasattr(punto, 'nombre'):
        punto = str(getattr(punto, 'nombre') or '')
    else:
        punto = str(punto or '')

    # NO meter el rol dentro del detalle, va en su columna
    detalle_limpio = str(detalle or '').replace(f"[{rol}] ", "").replace(f"[{rol}]", "")

    try:
        print(f"[LOG] Guardando: usuario={nombre} rol={rol} accion={accion} punto={punto}")
        LogAccion.objects.create(
            usuario=nombre,
            rol=rol or "CAJERO",
            accion=accion or "LOG",
            detalle=detalle_limpio,
            punto_venta=punto or ""
        )
    except Exception as e:
        print(f"[LOG ERROR] No se pudo guardar log: {e}")
        import traceback; traceback.print_exc()
    return True

def tiempo_bloqueo(usuario_o_intentos):
    if isinstance(usuario_o_intentos, (int, float)):
        if usuario_o_intentos >= INTENTOS_MAXIMOS:
            return TIEMPO_BLOQUEO_MINUTOS
        return 0
    segundos = cache.get(_clave_bloqueo_seg(usuario_o_intentos))
    if segundos is None:
        return 0
    return int(segundos)

def _destino_por_rol(rol):
    rol = (rol or '').upper()
    if rol == 'CAJERO':
        return ('/puntos-venta/', 'Puntos de Venta')
    if rol == 'MESERO':
        return ('/mesero/', 'Mesero')
    if rol == 'COCINA':
        return ('/cocina/', 'Cocina')
    return ('/login/', 'Login')

def _destino_si_ya_logueado(request):
    if not request.session.get('usuario_id'):
        return None
    if request.session.get('mfa_pendiente'):
        return '/mfa/'
    rol = (request.session.get('rol') or '').upper()
    if rol == 'ADMIN':
        if not request.session.get('mfa_admin'):
            return '/mfa/'
        return '/admin-dashboard/'
    destino, _ = _destino_por_rol(rol)
    return destino

def _sin_cache(resp):
    resp['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0, private'
    resp['Pragma'] = 'no-cache'
    resp['Expires'] = '0'
    return resp

def acceso_denegado(request, mensaje="No tienes permiso para ver esta página.", pagina=""):
    rol = request.session.get('rol', '')
    usuario = request.session.get('usuario', '')
    destino, destino_texto = _destino_por_rol(rol)
    resp = render(request, 'acceso_denegado.html', {
    'mensaje': mensaje,
    'pagina': pagina or request.path,
    'usuario': usuario,
    'rol': rol,
    'destino': destino,
    'destino_texto': destino_texto,
        }, status=200)
    return _sin_cache(resp)

def _es_admin(request):
    return (request.session.get('rol') or '').upper() == 'ADMIN'

def _esta_logueado(request):
    return bool(request.session.get('usuario_id'))

def solo_admin(view_func):
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.session.get('usuario_id'):
            return _sin_cache(redirect("/login/?expired=1"))
        if request.session.get('mfa_pendiente'):
            return _sin_cache(redirect('/mfa/'))
        if not _es_admin(request):
            return acceso_denegado(request, mensaje=f"Solo el ADMIN puede ver esta página. Tu rol es {request.session.get('rol','')}, no tienes permiso para entrar acá.", pagina=request.path)
        return _sin_cache(view_func(request, *args, **kwargs))
    return _wrapped

def solo_punto_venta(view_func):
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.session.get('usuario_id'):
            return _sin_cache(redirect("/login/?expired=1"))
        if request.session.get('mfa_pendiente'):
            return _sin_cache(redirect('/mfa/'))
        return _sin_cache(view_func(request, *args, **kwargs))
    return _wrapped

def _api_necesita_login(request):
    if not request.session.get('usuario_id'):
        return _sin_cache(JsonResponse({'ok': False, 'error': 'Debes iniciar sesión'}, status=401))
    if request.session.get('mfa_pendiente'):
        return _sin_cache(JsonResponse({'ok': False, 'error': 'Debes completar MFA'}, status=401))
    return None

def rol_requerido(rol_exigido):
    def decorador(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.session.get('usuario_id'):
                return _sin_cache(redirect("/login/?expired=1"))
            if request.session.get('mfa_pendiente'):
                return _sin_cache(redirect('/mfa/'))
            rol_sesion = (request.session.get("rol") or "").upper()
            if rol_sesion == "ADMIN":
                return _sin_cache(view_func(request, *args, **kwargs))
            if rol_sesion != rol_exigido.upper():
                return acceso_denegado(request, mensaje=f"Solo {rol_exigido} puede ver esta página. Tu rol es {rol_sesion}.", pagina=request.path)
            return _sin_cache(view_func(request, *args, **kwargs))
        return _wrapped
    return decorador

def login_view(request):
    if request.method == 'POST':
        username = request.POST.get('username','').strip()
        password = request.POST.get('password','')
        try:
            u = Usuario.objects.get(username=username)
        except Usuario.DoesNotExist:
            return _sin_cache(render(request, 'login.html', {'error': 'Credenciales invalidas', 'mostrar_modal_sesion': False}))
        if not u.activo:
            return _sin_cache(render(request, 'login.html', {'error': 'Cuenta desactivada. Contacta al administrador', 'mostrar_modal_sesion': False}))
        if u.esta_bloqueado():
            return _sin_cache(render(request, 'login.html', {'error': f'Cuenta bloqueada hasta {u.bloqueado_hasta:%H:%M}. Solo ADMIN puede desbloquear', 'mostrar_modal_sesion': False}))
        if not u.check_password(password):
            u.intentos_fallidos += 1
            mins = tiempo_bloqueo(u.intentos_fallidos)
            if mins:
                u.bloqueado_hasta = timezone.now() + timedelta(minutes=mins)
            u.save()
            registrar_log(username, u.rol, 'LOGIN', 'Intento fallido', '')
            return _sin_cache(render(request, 'login.html', {'error': 'Credenciales invalidas', 'mostrar_modal_sesion': False}))
        u.intentos_fallidos = 0
        u.bloqueado_hasta = None
        u.save()
        request.session['usuario_id'] = u.id
        request.session['usuario'] = u.username
        request.session['rol'] = u.rol
        request.session.pop('mfa_admin', None)
        request.session.set_expiry(18500)
        registrar_log(u.username, u.rol, 'LOGIN', 'Inicio sesion', u.punto_venta.nombre if u.punto_venta else '')
        if u.rol == 'ADMIN':
            request.session['mfa_pendiente'] = True
            return _sin_cache(redirect('/mfa/'))
        if u.rol == 'COCINA':
            return _sin_cache(redirect('/cocina/'))
        if u.rol == 'MESERO':
            return _sin_cache(redirect('/mesero/'))
        return _sin_cache(redirect('/puntos-venta/'))
    if request.GET.get('logout') == '1':
        return _sin_cache(render(request, 'login.html', {'mostrar_modal_sesion': False, 'recien_cerrado': True, 'logout_ok': True}))
    if request.GET.get('expired') == '1':
        return _sin_cache(render(request, 'login.html', {'mostrar_modal_sesion': False, 'recien_cerrado': False}))
    destino = _destino_si_ya_logueado(request)
    if destino:
        return _sin_cache(redirect(destino))
    return _sin_cache(render(request, 'login.html', {'mostrar_modal_sesion': False, 'recien_cerrado': False}))

def mfa_view(request):
    if not request.session.get('usuario_id'):
        return _sin_cache(redirect("/login/?expired=1"))
    if not request.session.get('mfa_pendiente'):
        if (request.session.get('rol') or '').upper() == 'ADMIN' and request.session.get('mfa_admin'):
            return _sin_cache(redirect('/admin-dashboard/'))
        if (request.session.get('rol') or '').upper() == 'ADMIN':
            request.session['mfa_pendiente'] = True
        else:
            destino = _destino_si_ya_logueado(request)
            if destino and destino != '/mfa/':
                return _sin_cache(redirect(destino))
    if request.method == 'POST':
        if request.POST.get('codigo') == getattr(settings, 'MFA_ADMIN_CODE', '123456'):
            request.session.pop('mfa_pendiente', None)
            request.session['mfa_admin'] = True
            return _sin_cache(redirect('/admin-dashboard/'))
        return _sin_cache(render(request, 'mfa.html', {'error': 'Codigo MFA incorrecto', 'mostrar_modal_sesion': False}))
    return _sin_cache(render(request, 'mfa.html', {'mostrar_modal_sesion': False}))

@csrf_exempt
def verificar_mfa(request):
    if request.method != 'POST':
        return _sin_cache(JsonResponse({'ok': False, 'error': 'Metodo no permitido'}))
    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        data = {}
    if str(data.get('codigo', '')).strip() == str(getattr(settings, 'MFA_ADMIN_CODE', '123456')):
        request.session.pop('mfa_pendiente', None)
        request.session['mfa_admin'] = True
        return _sin_cache(JsonResponse({'ok': True}))
    return _sin_cache(JsonResponse({'ok': False, 'error': 'Codigo incorrecto'}))

def puntos_venta_view(request):
    if not request.session.get('usuario_id'):
        return _sin_cache(redirect('/login/?expired=1'))
    if request.session.get('mfa_pendiente'):
        return _sin_cache(redirect('/mfa/'))
    es_admin = (request.session.get('rol') or '').upper() == 'ADMIN'
    q = (request.GET.get('q') or request.GET.get('buscar') or '').strip()
    puntos = PuntoVenta.objects.all().order_by('nombre')
    if q:
        puntos = puntos.filter(Q(nombre__icontains=q) | Q(ubicacion__icontains=q))
    resp = render(request, 'puntos_venta.html', {
        'puntos': puntos,
        'usuario': request.session.get('usuario', 'cajero1'),
        'rol': request.session.get('rol', 'CAJERO'),
        'es_admin': es_admin,
        'buscar': q,
        'q': q,
    })
    return _sin_cache(resp)

def admin_puntos_venta_view(request):
    return puntos_venta_view(request)

@csrf_exempt
def logout_view(request):
    u_id = request.session.get('usuario_id')
    if u_id:
        try:
            u = Usuario.objects.get(id=u_id)
            registrar_log(u.username, u.rol, 'LOGOUT', 'Cierre sesion', '')
        except Usuario.DoesNotExist:
            pass
    request.session.flush()
    try:
        request.session.pop('mfa_pendiente', None)
        request.session.pop('mfa_admin', None)
        request.session.pop('usuario_id', None)
        request.session.pop('usuario', None)
        request.session.pop('rol', None)
    except Exception:
        pass
    resp = redirect('/login/?logout=1')
    resp.delete_cookie('sessionid')
    return _sin_cache(resp)

@rol_requerido('ADMIN')
def desbloquear_usuario(request, user_id):
    u = Usuario.objects.get(id=user_id)
    u.intentos_fallidos = 0
    u.bloqueado_hasta = None
    u.save()
    registrar_log(request.session.get('usuario_id',''), 'ADMIN', 'DESBLOQUEO', f'Desbloqueo a {u.username}', '')
    return redirect('/admin-usuarios/')

@solo_punto_venta
def mesas_view(request):
    usuario = request.session.get('usuario', 'cajero1')
    rol = request.session.get('rol', 'CAJERO')
    punto = request.GET.get('punto', 'restaurant')
    for mesa in Mesa.objects.all():
        hay_venta_activa = Venta.objects.filter(mesa=mesa, pagada=False).exists() or Pedido.objects.filter(mesa=mesa).exclude(estado__in=['PAGADO', 'CANCELADO', 'SERVIDO']).exists()
        nuevo_estado = 'OCUPADA' if hay_venta_activa else 'LIBRE'
        if mesa.estado != nuevo_estado:
            mesa.estado = nuevo_estado
            mesa.save()
    mesas = Mesa.objects.all().order_by('codigo')
    return render(request, 'mesas.html', {'usuario': usuario, 'rol': rol, 'punto': punto, 'mesas': mesas})

@solo_punto_venta
def mesero_view(request):
    usuario = request.session.get('usuario', 'mesero1')
    rol = request.session.get('rol', 'MESERO')
    mesa_codigo = request.GET.get('mesa', 'A2')
    productos = Producto.objects.filter(activo=True).order_by('categoria', 'nombre')
    mesas = Mesa.objects.all().order_by('codigo')
    trabajadores = TrabajadorFiado.objects.filter(activo=True).order_by('nombre')
    return render(request, 'mesero.html', {'usuario': usuario, 'rol': rol, 'mesa_preseleccionada': mesa_codigo, 'productos': productos, 'mesas': mesas, 'trabajadores': trabajadores})

@solo_punto_venta
def cocina_view(request):
    pedidos = Pedido.objects.exclude(estado__in=['SERVIDO', 'PAGADO', 'CANCELADO']).order_by('creado')
    return render(request, 'cocina.html', {'usuario': request.session.get('usuario', 'cocina1'), 'pedidos': pedidos})

@csrf_exempt
def crear_venta(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'No es POST'})
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        data = json.loads(request.body)
        mesa_codigo = data.get('mesa')
        items = data.get('items', [])
        total = data.get('total', 0)
        mesero = request.session.get('usuario', 'mesero1')
        mesa = Mesa.objects.get(codigo=mesa_codigo)
        items_txt = ", ".join([f"{it.get('cantidad', it.get('cant', 1))}x {it.get('nombre')}" for it in items])
        try:
            pedido = Pedido.objects.create(mesa=mesa, mesero=mesero, items=items_txt, total=total, estado='PENDIENTE')
            pedido_id = pedido.id
        except Exception:
            from django.db import connection
            with connection.cursor() as cursor:
                try:
                    cursor.execute("INSERT INTO savanna_pedido (mesa_id, mesero, items, total, estado, punto_venta) VALUES (%s, %s, %s, %s, 'PENDIENTE', 'Restaurant')", [mesa.id, mesero, items_txt, total])
                except Exception:
                    cursor.execute("INSERT INTO savanna_pedido (mesa_id, mesero, items, total, estado, punto_venta_id) VALUES (%s, %s, %s, %s, 'PENDIENTE', 1)", [mesa.id, mesero, items_txt, total])
                pedido_id = cursor.lastrowid
        mesa.estado = 'OCUPADA'
        mesa.save()
        LogAccion.objects.create(usuario=mesero, rol='MESERO', accion='CREAR_VENTA', detalle=f"Pedido {pedido_id} Mesa {mesa_codigo} ${total} -> Cocina", punto_venta='Restaurant')
        return JsonResponse({'ok': True, 'venta_id': pedido_id, 'pedido_id': pedido_id})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)})

api_crear_venta = crear_venta

@csrf_exempt
def cobrar_mesa(request, codigo):
    if request.method != 'POST':
        return JsonResponse({'ok': False})
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        mesa = Mesa.objects.get(codigo=codigo)
        Venta.objects.filter(mesa=mesa, pagada=False).update(pagada=True)
        Ticket.objects.filter(mesa_codigo=codigo, pagada=False).update(pagada=True)
        Pedido.objects.filter(mesa=mesa).exclude(estado__in=['PAGADO']).update(estado='PAGADO')
        mesa.estado = 'LIBRE'
        mesa.save()
        LogAccion.objects.create(usuario=request.session.get('usuario', 'cajero1'), rol=request.session.get('rol', 'CAJERO'), accion='COBRAR_MESA', detalle=f"Cobro mesa {codigo}", punto_venta='Restaurant')
        return JsonResponse({'ok': True})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)})

@csrf_exempt
def reasignar_mesa(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False})
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        data = json.loads(request.body)
        origen = Mesa.objects.get(codigo=data.get('origen'))
        destino = Mesa.objects.get(codigo=data.get('destino'))
        if origen.codigo == destino.codigo:
            return JsonResponse({'ok': False, 'error': 'La mesa origen y destino son la misma'})
        destino_ocupada = Pedido.objects.filter(mesa=destino).exclude(estado__in=['PAGADO', 'CANCELADO', 'SERVIDO']).exists() or Venta.objects.filter(mesa=destino, pagada=False).exists() or destino.estado == 'OCUPADA'
        if destino_ocupada:
            return JsonResponse({'ok': False, 'error': f'Mesa {destino.codigo} está ocupada, elige otra libre'})
        pedidos_movidos = Pedido.objects.filter(mesa=origen).exclude(estado__in=['PAGADO', 'CANCELADO']).update(mesa=destino)
        Venta.objects.filter(mesa=origen, pagada=False).update(mesa=destino)
        Ticket.objects.filter(mesa_codigo=origen.codigo, pagada=False).update(mesa_codigo=destino.codigo)
        origen.estado = 'LIBRE'
        origen.save()
        destino.estado = 'OCUPADA'
        destino.save()
        LogAccion.objects.create(usuario=request.session.get('usuario', 'cajero1'), rol='CAJERO', accion='CAMBIO_MESA', detalle=f"Cambio {origen.codigo} -> {destino.codigo} ({pedidos_movidos} pedidos movidos)", punto_venta='Restaurant')
        return JsonResponse({'ok': True, 'msg': f'Venta movida de {origen.codigo} a {destino.codigo}'})
    except Mesa.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Mesa no encontrada'})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)})

def api_mesas_libres(request):
    err = _api_necesita_login(request)
    if err:
        return err
    mesas = Mesa.objects.filter(estado='LIBRE').order_by('codigo').values('id', 'codigo')
    return JsonResponse({'mesas': list(mesas)})

def api_estado_pedido(request, pedido_id):
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        p = Pedido.objects.get(id=pedido_id)
    except Pedido.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Pedido no encontrado'}, status=404)
    return JsonResponse({'ok': True, 'estado': p.estado})

def api_pedidos_activos(request):
    err = _api_necesita_login(request)
    if err:
        return err
    pedidos = Pedido.objects.exclude(estado__in=['PAGADO', 'CANCELADO']).order_by('creado')
    data = []
    for p in pedidos:
        data.append({
            'id': p.id,
            'mesa': p.mesa.codigo if p.mesa else '',
            'mesero': p.mesero,
            'items': p.items,
            'total': p.total,
            'estado': p.estado,
            'tiempo_servido': p.tiempo_servido or '',
            'creado_ts': int(p.creado.timestamp()) if p.creado else 0,
        })
    return JsonResponse({'pedidos': data})

@csrf_exempt
def api_cambiar_estado_pedido(request, pedido_id):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Método no permitido'}, status=405)
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        data = {}
    nuevo = str(data.get('estado', '')).strip().upper()
    if nuevo not in ('PENDIENTE', 'PREPARANDO', 'LISTO', 'SERVIDO', 'PAGADO', 'CANCELADO'):
        return JsonResponse({'ok': False, 'error': 'Estado no válido: ' + nuevo}, status=400)
    try:
        pedido = Pedido.objects.get(id=pedido_id)
    except Pedido.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Pedido no encontrado'}, status=404)
    pedido.estado = nuevo
    pedido.save(update_fields=['estado'])
    try:
        usuario_txt = request.session.get('usuario') or request.session.get('username') or 'cocina1'
        accion_log = 'TOMO_PEDIDO' if nuevo == 'PREPARANDO' else 'TERMINO_PEDIDO' if nuevo == 'LISTO' else 'CAMBIO_MESA'
        LogAccion.objects.create(usuario=str(usuario_txt), rol='COCINA', accion=accion_log, detalle=f'Pedido #{pedido_id} Mesa {pedido.mesa.codigo if pedido.mesa else ""} -> {nuevo}', punto_venta='Restaurant')
    except Exception:
        pass
    return JsonResponse({'ok': True, 'estado': nuevo})

@csrf_exempt
def api_cambiar_estado(request, pedido_id):
    return api_cambiar_estado_pedido(request, pedido_id)

@csrf_exempt
def cambiar_estado_pedido(request, pedido_id):
    return api_cambiar_estado_pedido(request, pedido_id)

@csrf_exempt
def api_servido(request, pedido_id):
    if request.method != 'POST':
        return JsonResponse({'ok': False})
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        pedido = Pedido.objects.get(id=pedido_id)
    except Pedido.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Pedido no existe'})
    try:
        data = json.loads(request.body.decode() or '{}')
    except Exception:
        data = {}
    pedido.estado = 'SERVIDO'
    pedido.tiempo_servido = data.get('tiempo_servido', '')
    pedido.save()
    return JsonResponse({'ok': True})

@csrf_exempt
def api_cancelar_pedido(request, pedido_id):
    if request.method != 'POST':
        return JsonResponse({'ok': False})
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        p = Pedido.objects.get(id=pedido_id)
    except Pedido.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Pedido no existe'})
    p.estado = 'CANCELADO'
    p.save()
    try:
        m = p.mesa
        if m:
            m.estado = 'LIBRE'
            m.save()
    except Exception:
        pass
    return JsonResponse({'ok': True})

def _limpiar_mesa(mesa):
    if not mesa:
        return 'A2'
    m = re.search(r'([A-H]\d)', str(mesa).upper())
    if m:
        return m.group(1)
    return str(mesa)[:10]

def _normalizar_fiado_input(trabajador_id, trabajador_nombre, rut_manual):
    tid = str(trabajador_id or '').strip()
    tnombre = str(trabajador_nombre or '').strip()
    rut = str(rut_manual or '').strip()
    if _es_rut(tid):
        if not rut:
            rut = tid
        tid = ''
    if _es_rut(tnombre):
        if not rut:
            rut = tnombre
        tnombre = ''
    if tid and tid.isdigit() and len(tid) >= 7:
        if not rut:
            rut = tid
        tid = ''
    if not tnombre and tid and not tid.isdigit():
        tnombre = tid
        tid = ''
    return tid, tnombre, rut

@csrf_exempt
def api_generar_ticket(request, pedido_id):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'POST only'})
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        pedido = Pedido.objects.get(id=pedido_id)
    except Pedido.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Pedido no existe'})
    try:
        data = json.loads(request.body.decode('utf-8') or '{}') if request.body else {}
    except Exception:
        data = {}
    tipo_pago = (data.get('tipo_pago') or 'EFECTIVO').upper()
    if tipo_pago not in ['EFECTIVO', 'DEBITO', 'CREDITO', 'TRANSFERENCIA', 'FIADO']:
        tipo_pago = 'EFECTIVO'
    trabajador_id, trabajador_nombre, rut_manual = _normalizar_fiado_input(
        data.get('trabajador') or '',
        data.get('trabajador_nombre') or data.get('nombre') or '',
        data.get('rut') or data.get('rut_trabajador') or data.get('trabajador_rut') or ''
    )
    if tipo_pago == 'FIADO' and not trabajador_nombre and not trabajador_id and not rut_manual:
        return JsonResponse({'ok': False, 'error': 'Falta NOMBRE o RUT del trabajador. Escribe el NOMBRE en Trabajador y el RUT en RUT.'})
    try:
        mesa_limpia = _limpiar_mesa(pedido.mesa)
        existente = Ticket.objects.filter(mesa_codigo=mesa_limpia, total=pedido.total, pagada=False).order_by('-id').first()
        if existente:
            return JsonResponse({'ok': True, 'numero': existente.numero})
        mesa_obj = Mesa.objects.filter(codigo=mesa_limpia).first()
        try:
            venta = Venta.objects.create(mesa=mesa_obj, punto_venta='Restaurant', mesero=pedido.mesero, total=pedido.total, pagada=False, tipo_pago=tipo_pago)
        except TypeError:
            venta = Venta.objects.create(mesa=mesa_obj, punto_venta='Restaurant', mesero=pedido.mesero, total=pedido.total, pagada=False)
        numero = f"TKT-{Ticket.objects.count()+1:04d}"
        try:
            Ticket.objects.create(numero=numero, mesa_codigo=mesa_limpia, mesero=pedido.mesero, total=pedido.total, pagada=False, venta=venta, tipo='BOLETA', tipo_pago=tipo_pago)
        except TypeError:
            Ticket.objects.create(numero=numero, mesa_codigo=mesa_limpia, mesero=pedido.mesero, total=pedido.total, pagada=False, venta=venta, tipo='BOLETA')
        if tipo_pago == 'FIADO':
            nombre_original = trabajador_nombre
            t = _buscar_trabajador(trabajador_id, trabajador_nombre, rut_manual)
            if t:
                rut = getattr(t, 'rut', '') or rut_manual
                if rut_manual and not getattr(t, 'rut', ''):
                    try:
                        t.rut = rut_manual
                        t.save(update_fields=['rut'])
                    except Exception:
                        pass
                nombre_db = _get_nombre_trabajador(t)
                if nombre_db and not _es_rut(nombre_db):
                    trabajador_nombre = nombre_db
                else:
                    trabajador_nombre = nombre_original
            else:
                rut = rut_manual
                if trabajador_nombre or rut_manual:
                    t = _crear_trabajador_manual(trabajador_nombre or rut_manual, rut_manual)
            if not Fiado.objects.filter(venta=venta).exists():
                _crear_fiado_seguro(venta, t, pedido.total, rut, trabajador_nombre or nombre_original)
        return JsonResponse({'ok': True, 'numero': numero})
    except Exception as e:
        print("ERROR GENERAR TICKET:", e)
        return JsonResponse({'ok': False, 'error': str(e)})

@csrf_exempt
def api_pagado(request, venta_id):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Solo POST'}, status=405)
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        venta = Venta.objects.get(id=venta_id)
        venta.pagada = True
        venta.save()
        Ticket.objects.filter(venta=venta).update(pagada=True)
        if venta.mesa:
            Pedido.objects.filter(mesa=venta.mesa).exclude(estado__in=['PAGADO']).update(estado='PAGADO')
            venta.mesa.estado = 'LIBRE'
            venta.mesa.save()
        return JsonResponse({'ok': True})
    except Venta.DoesNotExist:
        try:
            pedido = Pedido.objects.get(id=venta_id)
            pedido.estado = 'PAGADO'
            pedido.save()
            if pedido.mesa:
                pedido.mesa.estado = 'LIBRE'
                pedido.mesa.save()
            return JsonResponse({'ok': True})
        except Pedido.DoesNotExist:
            return JsonResponse({'ok': False, 'error': 'Venta no existe'}, status=404)
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)

def _datos_fiado_venta(venta_id, venta_obj=None):
    if not venta_id and venta_obj is None:
        return (False, '', '')
    tipo = ''
    if venta_obj is not None:
        tipo = str(getattr(venta_obj, 'tipo_pago', '') or '').upper()
    elif venta_id:
        try:
            v = Venta.objects.filter(id=venta_id).first()
            if v:
                tipo = str(getattr(v, 'tipo_pago', '') or '').upper()
        except Exception:
            tipo = ''
    fiado = None
    try:
        if venta_id:
            fiado = Fiado.objects.filter(venta_id=venta_id).first()
            if not fiado:
                fiado = Fiado.objects.filter(venta=venta_id).first()
    except Exception:
        fiado = None
    if fiado is None and tipo != 'FIADO':
        return (False, '', '')
    if fiado is not None:
        trab = getattr(fiado, 'trabajador', None)
        nombre = _get_nombre_trabajador(trab) if trab else ''
        if not nombre or _es_rut(nombre):
            nombre = str(getattr(fiado, 'rut', '') or '').strip()
        rut = str(getattr(fiado, 'rut', '') or '').strip()
        if not rut and trab is not None:
            rut = str(getattr(trab, 'rut', '') or '').strip()
        if not nombre:
            nombre = rut
        return (True, nombre, rut)
    return (True, '', '')

@solo_punto_venta
def tickets_list(request):
    q = (request.GET.get('buscar') or '').strip().lower()
    tickets = list(Ticket.objects.all().order_by('-id'))
    if q:
        tickets = [t for t in tickets if q in (t.numero or '').lower() or q in (t.mesa_codigo or '').lower() or q in (t.mesero or '').lower()]
    for t in tickets:
        items = []
        try:
            if t.venta_id:
                detalles = DetalleVenta.objects.filter(venta_id=t.venta_id)
                for d in detalles:
                    items.append(f"{d.cantidad}x {d.nombre_producto} - ${d.precio}")
            if not items:
                p = Pedido.objects.filter(total=t.total).order_by('-id').first()
                if p and p.items:
                    items.append(p.items)
        except Exception as e:
            print("Error items ticket", t.numero, e)
        t.items_lista = items
        t.items_texto = "<br>".join(items) if items else "Sin detalle"
        es_fiado, fiado_nombre, fiado_rut = _datos_fiado_venta(t.venta_id, getattr(t, 'venta', None))
        if not es_fiado:
            tp = str(getattr(t, 'tipo_pago', '') or '').upper()
            if tp == 'FIADO':
                es_fiado = True
        t.es_fiado = es_fiado
        t.fiado_nombre = fiado_nombre
        t.fiado_rut = fiado_rut
        t.tipo_pago_txt = str(getattr(t, 'tipo_pago', '') or '').upper()
    paginator = Paginator(tickets, 10)
    page_obj = paginator.get_page(request.GET.get('page', 1))
    return render(request, 'tickets.html', {'page_obj': page_obj, 'total_tickets': len(tickets), 'buscar': q})

@solo_punto_venta
def ticket_view(request, venta_id):
    try:
        venta = Venta.objects.get(id=venta_id)
    except Venta.DoesNotExist:
        return render(request, 'ticket.html', {'error': 'Ticket no existe'})
    detalles = venta.detalles.all()
    tipo = request.GET.get('tipo', 'cocina')
    es_fiado, fiado_nombre, fiado_rut = _datos_fiado_venta(venta.id, venta)
    return render(request, 'ticket.html', {'venta': venta, 'detalles': detalles, 'tipo': tipo, 'mesa': venta.mesa.codigo if venta.mesa else '', 'es_fiado': es_fiado, 'fiado_nombre': fiado_nombre, 'fiado_rut': fiado_rut, 'tipo_pago_txt': str(getattr(venta, 'tipo_pago', '') or '').upper()})

@csrf_exempt
def api_crear_venta_rapida(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Solo POST'}, status=405)
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
        items = data.get('items', [])
        punto_nombre = (data.get('punto_venta') or data.get('punto') or 'Peluches').strip()
        total = int(data.get('total', 0) or 0)
        if not items:
            return JsonResponse({'ok': False, 'error': 'Carrito vacío'})
        if punto_nombre.lower() in ['heladeria', 'heladería']:
            punto_nombre = 'Heladeria'
        elif punto_nombre.lower() == 'peluches':
            punto_nombre = 'Peluches'
        elif punto_nombre.lower() == 'tirolesa':
            punto_nombre = 'Tirolesa'
        mesero_nombre = data.get('usuario') or request.session.get('usuario', 'cajero')
        tipo_pago = (data.get('tipo_pago') or 'EFECTIVO').upper()
        if tipo_pago not in ['EFECTIVO', 'DEBITO', 'CREDITO', 'TRANSFERENCIA', 'FIADO']:
            tipo_pago = 'EFECTIVO'
        trabajador_id, trabajador_nombre, rut_manual = _normalizar_fiado_input(
            data.get('trabajador') or '',
            data.get('trabajador_nombre') or data.get('nombre') or '',
            data.get('rut') or data.get('rut_trabajador') or data.get('trabajador_rut') or ''
        )
        if tipo_pago == 'FIADO' and not trabajador_nombre and not trabajador_id and not rut_manual:
            return JsonResponse({'ok': False, 'error': 'Falta NOMBRE o RUT del trabajador. Escribe el NOMBRE en Trabajador y el RUT en RUT.'})
        trabajador_fiado = None
        rut_fiado = rut_manual
        if tipo_pago == 'FIADO':
            trabajador_fiado = _buscar_trabajador(
                trabajador_id, trabajador_nombre, rut_manual
            )
            rut_fiado = (getattr(trabajador_fiado, 'rut', '') or rut_manual or '').strip()
            if not rut_fiado:
                return JsonResponse({'ok': False, 'error': 'Falta RUT para Fiado'})
            if not trabajador_fiado:
                trabajador_fiado = _crear_trabajador_manual(trabajador_nombre, rut_fiado)
            if not trabajador_fiado:
                return JsonResponse({
                    'ok': False,
                    'error': 'No se pudo registrar el trabajador. Revisa que el nombre y el RUT sean correctos e inténtalo nuevamente.'
                }, status=400)
        venta = Venta.objects.create(mesa=None, punto_venta=punto_nombre, mesero=mesero_nombre, total=total, pagada=False, tipo_pago=tipo_pago)
        for it in items:
            nombre = it.get('nombre', '')
            cant = int(it.get('cant', it.get('cantidad', 1)) or 1)
            precio = int(it.get('precio', 0) or 0)
            DetalleVenta.objects.create(venta=venta, producto_id=str(it.get('id', nombre)), nombre_producto=nombre, precio=precio, cantidad=cant, subtotal=precio * cant)
        numero = f"TKT-{Ticket.objects.count()+1:04d}"
        Ticket.objects.create(numero=numero, mesa_codigo='MOSTRADOR', mesero=mesero_nombre, total=total, pagada=False, venta=venta, tipo='BOLETA', tipo_pago=tipo_pago)
        if tipo_pago == 'FIADO':
            nombre_original = trabajador_nombre
            t = trabajador_fiado
            rut = rut_fiado
            nombre_db = _get_nombre_trabajador(t)
            if nombre_db and not _es_rut(nombre_db):
                trabajador_nombre = nombre_db
            else:
                trabajador_nombre = nombre_original
            if not Fiado.objects.filter(venta=venta).exists():
                _crear_fiado_seguro(
                    venta, t, total, rut, trabajador_nombre or nombre_original
                )
        try:
            LogAccion.objects.create(usuario=mesero_nombre, rol='CAJERO', accion='CREAR_VENTA', detalle=f"Venta {venta.id} {punto_nombre} ${total} - {tipo_pago}", punto_venta=punto_nombre)
        except Exception:
            pass
        return JsonResponse({'ok': True, 'venta_id': venta.id, 'ticket': numero})
    except Exception as e:
        import traceback; traceback.print_exc()
        return JsonResponse({'ok': False, 'error': str(e)}, status=500)

crear_venta_rapida = api_crear_venta_rapida

@solo_punto_venta
def peluches_view(request):
    peluches = Producto.objects.filter(categoria__iexact='Peluches', activo=True)
    entretencion = Producto.objects.filter(categoria__iexact='Entretencion', activo=True)
    trabajadores = TrabajadorFiado.objects.filter(activo=True).order_by('nombre')
    return render(request, 'peluches.html', {'usuario': request.session.get('usuario', 'cajero1'), 'peluches': peluches, 'entretencion': entretencion, 'trabajadores': trabajadores})

@solo_punto_venta
def heladeria_view(request):
    heladeria = Producto.objects.filter(categoria__iexact='Heladeria', activo=True)
    entretencion = Producto.objects.filter(categoria__iexact='Entretencion', activo=True)
    trabajadores = TrabajadorFiado.objects.filter(activo=True).order_by('nombre')
    return render(request, 'heladeria.html', {'usuario': request.session.get('usuario', 'cajero1'), 'heladeria': heladeria, 'entretencion': entretencion, 'trabajadores': trabajadores})

@solo_punto_venta
def tirolesa_view(request):
    tirolesa = Producto.objects.filter(categoria__iexact='Tirolesa', activo=True)
    entretencion = Producto.objects.filter(categoria__iexact='Entretencion', activo=True)
    trabajadores = TrabajadorFiado.objects.filter(activo=True).order_by('nombre')
    return render(request, 'tirolesa.html', {'usuario': request.session.get('usuario', 'cajero1'), 'tirolesa': tirolesa, 'entretencion': entretencion, 'trabajadores': trabajadores})

def validar_usuario_clave(username, password, es_crear=True):
    username = (username or '').strip()
    if len(username) < 4:
        return 'El usuario debe tener mínimo 4 caracteres.'
    if len(username) > 20:
        return 'El usuario no puede tener más de 20 caracteres.'
    if ' ' in username:
        return 'El usuario no puede tener espacios.'
    if not re.match(r'^[a-zA-Z0-9_.]+$', username):
        return 'El usuario solo puede tener letras, números, _ y .'
    if es_crear and not password:
        return 'La contraseña es obligatoria.'
    if password:
        if len(password) < 6:
            return 'La contraseña debe tener mínimo 6 caracteres.'
        if len(password) > 20:
            return 'La contraseña no puede tener más de 20 caracteres.'
        if ' ' in password:
            return 'La contraseña no puede tener espacios.'
        if not re.search(r'[a-zA-Z]', password):
            return 'La contraseña debe tener al menos 1 letra.'
        if not re.search(r'[0-9]', password):
            return 'La contraseña debe tener al menos 1 número.'
    return None

@solo_admin
def usuarios_view(request):
    usuarios = Usuario.objects.all().order_by('id')
    puntos = PuntoVenta.objects.all()
    return render(request, 'usuarios.html', {'usuarios': usuarios, 'puntos': puntos, 'usuario': request.session.get('usuario', 'ADMIN')})

@solo_admin
def crear_usuario_view(request):
    if request.method != 'POST':
        return redirect('/usuarios/')
    username = (request.POST.get('username') or '').strip()
    password = request.POST.get('password') or ''
    rol = (request.POST.get('rol') or 'CAJERO').upper()
    punto_id = request.POST.get('punto_venta') or None
    activo = request.POST.get('activo') == '1'
    nombre = (request.POST.get('nombre') or username).strip() or username
    error = validar_usuario_clave(username, password, es_crear=True)
    if error:
        messages.error(request, error)
        return redirect('/usuarios/')
    if Usuario.objects.filter(username=username).exists():
        messages.error(request, f'El usuario @{username} ya existe.')
        return redirect('/usuarios/')
    punto = PuntoVenta.objects.filter(id=punto_id).first() if punto_id else None
    Usuario.objects.create(username=username, password=password, rol=rol, punto_venta=punto, activo=activo, nombre=nombre)
    try:
        LogAccion.objects.create(usuario=request.session.get('usuario', 'ADMIN'), rol='ADMIN', accion='CREAR_USUARIO', detalle=f'Creó usuario @{username} rol {rol}', punto_venta='Restaurant')
    except Exception:
        pass
    messages.success(request, f'Usuario @{username} creado.')
    return redirect('/usuarios/')

crear_usuario = crear_usuario_view

@solo_admin
def editar_usuario_view(request, usuario_id):
    usuario = get_object_or_404(Usuario, id=usuario_id)
    if request.method != 'POST':
        return redirect('/usuarios/')
    username = (request.POST.get('username') or '').strip()
    password = request.POST.get('password') or ''
    rol = (request.POST.get('rol') or usuario.rol).upper()
    punto_id = request.POST.get('punto_venta') or None
    activo = request.POST.get('activo') == '1'
    error = validar_usuario_clave(username, password, es_crear=False)
    if error:
        messages.error(request, error)
        return redirect('/usuarios/')
    if Usuario.objects.filter(username=username).exclude(id=usuario.id).exists():
        messages.error(request, f'El usuario @{username} ya existe.')
        return redirect('/usuarios/')
    rol_anterior = usuario.rol
    usuario.username = username
    if password:
        usuario.password = password
    usuario.rol = rol
    usuario.activo = activo
    usuario.punto_venta = PuntoVenta.objects.filter(id=punto_id).first() if punto_id else None
    usuario.save()
    try:
        detalle = f'Editó usuario @{username}'
        if rol != rol_anterior:
            detalle += f' - Cambió rol {rol_anterior} → {rol} - puede dificultar logins'
        LogAccion.objects.create(usuario=request.session.get('usuario', 'ADMIN'), rol='ADMIN', accion='CREAR_USUARIO', detalle=detalle, punto_venta='Restaurant')
    except Exception:
        pass
    messages.success(request, f'Usuario @{username} actualizado.')
    return redirect('/usuarios/')

editar_usuario = editar_usuario_view

@solo_admin
def borrar_usuario_view(request, usuario_id):
    if request.method != 'POST':
        return redirect('/usuarios/')
    usuario = get_object_or_404(Usuario, id=usuario_id)
    nombre = usuario.username
    if nombre == 'admin':
        messages.error(request, 'No puedes borrar al usuario admin principal.')
        return redirect('/usuarios/')
    if nombre == request.session.get('usuario'):
        messages.error(request, 'No te puedes borrar a ti mismo.')
        return redirect('/usuarios/')
    usuario.delete()
    try:
        LogAccion.objects.create(usuario=request.session.get('usuario', 'ADMIN'), rol='ADMIN', accion='CREAR_USUARIO', detalle=f'Eliminó usuario @{nombre}', punto_venta='Restaurant')
    except Exception:
        pass
    messages.success(request, f'Usuario @{nombre} eliminado.')
    return redirect('/usuarios/')

borrar_usuario = borrar_usuario_view

@solo_admin
def productos_view(request):
    q = (request.GET.get('buscar') or request.GET.get('q') or '').strip().lower()
    productos = list(Producto.objects.all().order_by('nombre'))
    if q:
        productos = [p for p in productos if q in (p.nombre or '').lower() or q in (p.categoria or '').lower() or q in str(p.precio) or q in str(p.id)]
    puntos = PuntoVenta.objects.all()
    categorias = [c for c in Producto.objects.values_list('categoria', flat=True).distinct() if c]
    try:
        ultimos_cambios = LogAccion.objects.filter(accion='CAMBIO_PRECIO').order_by('-fecha')[:5]
    except Exception:
        ultimos_cambios = []
    return render(request, 'productos.html', {'productos': productos, 'puntos': puntos, 'categorias': categorias, 'buscar': q, 'usuario': request.session.get('usuario', 'ADMIN'), 'ultimos_cambios': ultimos_cambios})

@solo_admin
def crear_producto_view(request):
    if request.method != 'POST':
        return redirect('/productos/')
    nombre = (request.POST.get('nombre') or '').strip()
    precio = request.POST.get('precio') or '0'
    categoria = (request.POST.get('categoria') or 'General').strip()
    punto_id = request.POST.get('punto_venta') or None
    activo = request.POST.get('activo') == '1'
    foto = request.FILES.get('foto')
    if len(nombre) < 3:
        messages.error(request, 'El nombre debe tener mínimo 3 caracteres.')
        return redirect('/productos/')
    try:
        precio = int(float(precio))
        if precio <= 0:
            raise ValueError()
    except Exception:
        messages.error(request, 'El precio debe ser mayor a 0.')
        return redirect('/productos/')
    punto = PuntoVenta.objects.filter(id=punto_id).first() if punto_id else None
    Producto.objects.create(nombre=nombre, precio=precio, categoria=categoria, punto_venta=punto, activo=activo, foto=foto)
    messages.success(request, f'Producto {nombre} creado.')
    return redirect('/productos/')

@solo_admin
def editar_producto_view(request, producto_id):
    producto = get_object_or_404(Producto, id=producto_id)
    if request.method != 'POST':
        return redirect('/productos/')
    nombre = (request.POST.get('nombre') or '').strip()
    precio = request.POST.get('precio') or '0'
    categoria = (request.POST.get('categoria') or 'General').strip()
    punto_id = request.POST.get('punto_venta') or None
    activo = request.POST.get('activo') == '1'
    foto = request.FILES.get('foto')
    if len(nombre) < 3:
        messages.error(request, 'El nombre debe tener mínimo 3 caracteres.')
        return redirect('/productos/')
    try:
        precio = int(float(precio))
        if precio <= 0:
            raise ValueError()
    except Exception:
        messages.error(request, 'El precio debe ser mayor a 0.')
        return redirect('/productos/')
    precio_anterior = producto.precio
    nombre_anterior = producto.nombre
    categoria_anterior = producto.categoria
    producto.nombre = nombre
    producto.precio = precio
    producto.categoria = categoria
    producto.activo = activo
    producto.punto_venta = PuntoVenta.objects.filter(id=punto_id).first() if punto_id else None
    if foto:
        producto.foto = foto
    producto.save()
    if precio_anterior != precio:
        motivo = (request.POST.get('motivo') or request.POST.get('motivo_cambio') or request.POST.get('motivo_precio') or '').strip() or 'Sin motivo'
        punto_para_log = producto.punto_venta if producto.punto_venta else (categoria or categoria_anterior or 'General')
        registrar_log(request.session.get('usuario', 'ADMIN'), 'ADMIN', 'CAMBIO_PRECIO', f"Cambio precio {nombre_anterior} ${precio_anterior} -> ${precio} | Motivo: {motivo}", punto_para_log)
        messages.success(request, f'Precio cambiado {nombre_anterior} ${precio_anterior} -> ${precio} | Motivo: {motivo}')
    else:
        messages.success(request, f'Producto {nombre} actualizado.')
    return redirect('/productos/')

@solo_admin
def borrar_producto_view(request, producto_id):
    if request.method != 'POST':
        return redirect('/productos/')
    producto = get_object_or_404(Producto, id=producto_id)
    nombre = producto.nombre
    producto.delete()
    messages.success(request, f'Producto {nombre} eliminado.')
    return redirect('/productos/')

@solo_admin
def apertura_view(request):
    return render(request, 'apertura.html', {})

@solo_admin
def reportes_view(request):
    q = (request.GET.get('q') or request.GET.get('buscar') or '').strip()
    punto_filtro = (request.GET.get('punto') or '').strip()
    estado = (request.GET.get('estado') or '').strip()
    fecha_desde = (request.GET.get('fecha_desde') or '').strip()
    fecha_hasta = (request.GET.get('fecha_hasta') or '').strip()
    mesero_filtro = (request.GET.get('mesero') or '').strip()
    ventas_qs = Venta.objects.select_related('mesa').all().order_by('-id')
    if punto_filtro:
        ventas_qs = ventas_qs.filter(punto_venta__iexact=punto_filtro)
    if estado == 'pagada':
        ventas_qs = ventas_qs.filter(pagada=True)
    elif estado == 'pendiente':
        ventas_qs = ventas_qs.filter(pagada=False)
    if fecha_desde:
        ventas_qs = ventas_qs.filter(fecha__date__gte=fecha_desde)
    if fecha_hasta:
        ventas_qs = ventas_qs.filter(fecha__date__lte=fecha_hasta)
    if mesero_filtro:
        ventas_qs = ventas_qs.filter(mesero__iexact=mesero_filtro)
    if q:
        if q.isdigit():
            ventas_qs = ventas_qs.filter(Q(id=int(q)) | Q(mesero__icontains=q) | Q(punto_venta__icontains=q))
        else:
            ventas_qs = ventas_qs.filter(Q(mesero__icontains=q) | Q(punto_venta__icontains=q))
    ventas = list(ventas_qs[:500])
    for v in ventas:
        try:
            detalles = DetalleVenta.objects.filter(venta_id=v.id)
            items = [f"{d.cantidad}x {d.nombre_producto}" for d in detalles]
            v.items_texto = ", ".join(items) if items else "Sin detalle"
        except Exception:
            v.items_texto = "Sin detalle"
        try:
            v.mesa_codigo = v.mesa.codigo if v.mesa else 'MOSTRADOR'
        except Exception:
            v.mesa_codigo = 'MOSTRADOR'
        tipo = str(getattr(v, 'tipo_pago', '') or '').upper()
        es_fiado = (tipo == 'FIADO' or bool(getattr(v, 'es_fiado', False)) or bool(getattr(v, 'fiado', False)))
        fiado_obj = None
        try:
            fiado_obj = Fiado.objects.filter(venta_id=v.id).first()
            if not fiado_obj:
                fiado_obj = Fiado.objects.filter(venta=v).first()
        except Exception:
            fiado_obj = None
        if fiado_obj:
            es_fiado = True
        v.es_fiado = es_fiado
        v._fiado_obj = fiado_obj
    if estado == 'fiado':
        ventas = [v for v in ventas if getattr(v, 'es_fiado', False)]
    fiados = []
    for v in ventas:
        if not getattr(v, 'es_fiado', False):
            continue
        fiado_obj = getattr(v, '_fiado_obj', None)
        trabajador_nombre = '—'
        trabajador_rut = '—'
        if fiado_obj:
            trab = getattr(fiado_obj, 'trabajador', None)
            if trab and hasattr(trab, 'nombre'):
                trabajador_nombre = f"{getattr(trab, 'nombre', '')} {getattr(trab, 'apellido', '')}".strip()
                trabajador_rut = getattr(trab, 'rut', '') or '—'
            else:
                trabajador_nombre = getattr(fiado_obj, 'trabajador_nombre', '') or getattr(fiado_obj, 'nombre', '') or getattr(fiado_obj, 'trabajador', '') or '—'
                trabajador_rut = getattr(fiado_obj, 'rut', '') or getattr(fiado_obj, 'trabajador_rut', '') or '—'
                if isinstance(trabajador_nombre, str) and '-' in trabajador_nombre and trabajador_rut == '—':
                    pass
        else:
            trab = getattr(v, 'trabajador', None)
            if trab and hasattr(trab, 'nombre'):
                trabajador_nombre = f"{getattr(trab, 'nombre', '')} {getattr(trab, 'apellido', '')}".strip()
                trabajador_rut = getattr(trab, 'rut', '') or '—'
            else:
                trabajador_nombre = getattr(v, 'trabajador_nombre', '') or getattr(v, 'cliente_fiado', '') or getattr(v, 'nombre_fiado', '') or '—'
                trabajador_rut = getattr(v, 'rut', '') or getattr(v, 'trabajador_rut', '') or getattr(v, 'rut_fiado', '') or '—'
        fiados.append({
            'id': v.id,
            'fecha': getattr(v, 'fecha', None),
            'punto_venta': getattr(v, 'punto_venta', ''),
            'trabajador': trabajador_nombre,
            'rut': trabajador_rut,
            'items_texto': getattr(v, 'items_texto', ''),
            'total': getattr(v, 'total', 0),
            'pagada': getattr(v, 'pagada', False),
        })
    total_fiado_pendiente = sum(int(f['total'] or 0) for f in fiados if not f['pagada'])
    total_fiado_pagado = sum(int(f['total'] or 0) for f in fiados if f['pagada'])
    total_ventas = len(ventas)
    total_pagadas = sum(1 for v in ventas if v.pagada)
    total_pendientes = total_ventas - total_pagadas
    total_recaudado = sum(int(v.total or 0) for v in ventas if v.pagada)
    total_pendiente = sum(int(v.total or 0) for v in ventas if not v.pagada)
    total_general = total_recaudado + total_pendiente
    promedio = int(total_general / total_ventas) if total_ventas else 0
    def normalizar_punto(txt):
        t = (txt or '').strip().lower()
        if 'helader' in t:
            return 'Heladeria'
        if 'peluche' in t:
            return 'Peluches'
        if 'tirolesa' in t:
            return 'Tirolesa'
        if 'restaurant' in t or 'restaur' in t:
            return 'Restaurant'
        return (txt or 'Sin punto').strip() or 'Sin punto'
    por_punto_dict = {}
    for v in ventas:
        p = normalizar_punto(v.punto_venta)
        if p not in por_punto_dict:
            por_punto_dict[p] = {'punto': p, 'cantidad': 0, 'recaudado': 0, 'pendiente': 0, 'total': 0}
        por_punto_dict[p]['cantidad'] += 1
        por_punto_dict[p]['total'] += int(v.total or 0)
        if v.pagada:
            por_punto_dict[p]['recaudado'] += int(v.total or 0)
        else:
            por_punto_dict[p]['pendiente'] += int(v.total or 0)
    por_punto = sorted(por_punto_dict.values(), key=lambda x: x['total'], reverse=True)
    por_mesero_dict = {}
    for v in ventas:
        m = (v.mesero or 'Sin usuario').strip()
        if m not in por_mesero_dict:
            por_mesero_dict[m] = {'mesero': m, 'cantidad': 0, 'recaudado': 0, 'total': 0}
        por_mesero_dict[m]['cantidad'] += 1
        por_mesero_dict[m]['total'] += int(v.total or 0)
        if v.pagada:
            por_mesero_dict[m]['recaudado'] += int(v.total or 0)
    por_mesero = sorted(por_mesero_dict.values(), key=lambda x: x['total'], reverse=True)
    por_dia_dict = {}
    for v in ventas:
        try:
            dia = v.fecha.date().strftime('%d/%m/%Y') if v.fecha else 'Sin fecha'
        except Exception:
            dia = 'Sin fecha'
        if dia not in por_dia_dict:
            por_dia_dict[dia] = {'dia': dia, 'cantidad': 0, 'total': 0}
        por_dia_dict[dia]['cantidad'] += 1
        por_dia_dict[dia]['total'] += int(v.total or 0)
    por_dia = sorted(por_dia_dict.values(), key=lambda x: x['dia'], reverse=True)[:14]
    puntos = PuntoVenta.objects.all().order_by('nombre')
    meseros = sorted(set([str(v.mesero or '') for v in Venta.objects.all()[:500] if v.mesero]))
    return render(request, 'reportes.html', {
        'ventas': ventas, 'por_punto': por_punto, 'por_mesero': por_mesero, 'por_dia': por_dia,
        'total_ventas': total_ventas, 'total_pagadas': total_pagadas, 'total_pendientes': total_pendientes,
        'total_recaudado': total_recaudado, 'total_pendiente': total_pendiente, 'total_general': total_general,
        'promedio': promedio, 'puntos': puntos, 'meseros': meseros,
        'fiados': fiados,
        'total_fiado_pendiente': total_fiado_pendiente,
        'total_fiado_pagado': total_fiado_pagado,
        'filtro_q': q, 'filtro_punto': punto_filtro, 'filtro_estado': estado,
        'filtro_fecha_desde': fecha_desde, 'filtro_fecha_hasta': fecha_hasta, 'filtro_mesero': mesero_filtro,
        'usuario': request.session.get('usuario', 'admin'),
    })

@csrf_exempt
def api_cocina_tomar(request, pedido_id):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Método no permitido'}, status=405)
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        pedido = Pedido.objects.get(id=pedido_id)
    except Pedido.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Pedido no encontrado'}, status=404)
    pedido.estado = 'PREPARANDO'
    pedido.save(update_fields=['estado'])
    usuario = request.session.get('usuario', 'cocina1')
    try:
        LogAccion.objects.create(usuario=usuario, rol='COCINA', accion='TOMO_PEDIDO', detalle=f'Tomó pedido Mesa {pedido.mesa} ${pedido.total}', punto_venta='Restaurant')
    except Exception:
        pass
    return JsonResponse({'ok': True, 'estado': 'PREPARANDO'})

@csrf_exempt
def api_cocina_terminar(request, pedido_id):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Método no permitido'}, status=405)
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        pedido = Pedido.objects.get(id=pedido_id)
    except Pedido.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Pedido no encontrado'}, status=404)
    pedido.estado = 'LISTO'
    pedido.save(update_fields=['estado'])
    usuario = request.session.get('usuario', 'cocina1')
    try:
        LogAccion.objects.create(usuario=usuario, rol='COCINA', accion='TERMINO_PEDIDO', detalle=f'Terminó pedido Mesa {pedido.mesa} ${pedido.total}', punto_venta='Restaurant')
    except Exception:
        pass
    return JsonResponse({'ok': True, 'estado': 'LISTO'})

@csrf_exempt
def api_apertura_jornada(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Método no permitido'})
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
    except:
        data = request.POST
    punto_nombre = (data.get('punto_venta') or data.get('punto') or 'Heladeria').strip()
    if punto_nombre.lower() in ['heladeria', 'heladería']:
        punto_nombre = 'Heladeria'
    elif punto_nombre.lower() == 'peluches':
        punto_nombre = 'Peluches'
    elif punto_nombre.lower() == 'tirolesa':
        punto_nombre = 'Tirolesa'
    elif punto_nombre.lower() == 'restaurant':
        punto_nombre = 'Restaurant'
    usuario_nombre = str(data.get('usuario') or request.session.get('usuario') or request.session.get('username') or 'cajero')
    try:
        monto = int(data.get('monto_inicial') or 0)
    except:
        monto = 0
    punto, _ = PuntoVenta.objects.get_or_create(nombre=punto_nombre, defaults={'ubicacion': '', 'activo': True})
    jornada_punto = AperturaJornada.objects.filter(punto_venta=punto, abierta=True).first()
    if jornada_punto:
        return JsonResponse({'ok': False, 'error': 'Punto ocupado por ' + str(jornada_punto.usuario) + '. No puedes abrir otra hasta que la cierre.', 'usuario': jornada_punto.usuario, 'bloqueada_por_otro': True})
    jornada_usuario = AperturaJornada.objects.filter(usuario=usuario_nombre, abierta=True).first()
    if jornada_usuario:
        nombre_otro = jornada_usuario.punto_venta.nombre if jornada_usuario.punto_venta else ''
        return JsonResponse({'ok': False, 'error': 'Ya tienes jornada abierta en ' + str(nombre_otro) + '.', 'usuario': usuario_nombre})
    try:
        jornada = AperturaJornada.objects.create(usuario=usuario_nombre, punto_venta=punto, monto_inicial=monto, total_vendido=0, abierta=True)
    except TypeError:
        jornada = AperturaJornada.objects.create(usuario=usuario_nombre, punto_venta=punto, monto_inicial=monto, abierta=True)
    registrar_log(usuario_nombre, request.session.get('rol', 'CAJERO'), 'APERTURA_JORNADA', f"Apertura {punto_nombre} ${monto}", punto)
    return JsonResponse({'ok': True, 'jornada_id': jornada.id, 'usuario': usuario_nombre, 'punto_venta': punto_nombre, 'monto_inicial': monto})

@csrf_exempt
def cierre_jornada(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Método no permitido'})
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        data = {}
    punto_nombre = (data.get('punto_venta') or data.get('punto') or '').strip()
    motivo = (data.get('motivo') or data.get('motivo_cierre') or data.get('observacion') or '').strip() or 'Cierre normal'
    usuario_nombre = str(request.session.get('usuario') or request.session.get('username') or data.get('usuario') or 'cajero')
    qs = AperturaJornada.objects.filter(usuario=usuario_nombre, abierta=True).order_by('-hora_apertura')
    if punto_nombre:
        qs = qs.filter(punto_venta__nombre__iexact=punto_nombre)
    j = qs.first()
    if not j:
        j = AperturaJornada.objects.filter(abierta=True).order_by('-hora_apertura').first()
    if not j:
        return JsonResponse({'ok': False, 'error': 'No hay jornada abierta'})
    ventas = 0
    try:
        punto_txt = j.punto_venta.nombre if j.punto_venta else punto_nombre
        ventas = Venta.objects.filter(punto_venta__iexact=punto_txt, pagada=True, fecha__date=timezone.now().date()).aggregate(total=Sum('total'))['total'] or 0
    except Exception:
        ventas = 0
    j.hora_cierre = timezone.now()
    j.monto_final = int(j.monto_inicial or 0) + int(ventas)
    j.abierta = False
    j.save()
    punto_obj = j.punto_venta
    punto_txt_final = punto_obj.nombre if punto_obj and hasattr(punto_obj, 'nombre') else (punto_nombre or '')
    registrar_log(usuario_nombre, request.session.get('rol', 'CAJERO'), 'CIERRE_JORNADA', f"Cierre {punto_txt_final} - Final ${j.monto_final} | Motivo: {motivo}", punto_obj)
    return JsonResponse({'ok': True, 'id': j.id, 'monto_inicial': j.monto_inicial, 'ventas': int(ventas), 'monto_final': j.monto_final})

@csrf_exempt
def api_jornada_abierta(request):
    err = _api_necesita_login(request)
    if err:
        return err
    usuario_nombre = str(request.session.get('usuario') or request.session.get('username') or '')
    if not usuario_nombre:
        return JsonResponse({'ok': True, 'abierta': False})
    j = AperturaJornada.objects.filter(usuario=usuario_nombre, abierta=True).order_by('-hora_apertura').first()
    if j:
        return JsonResponse({'ok': True, 'abierta': True, 'jornada_id': j.id, 'punto_venta': j.punto_venta.nombre if j.punto_venta else '', 'monto_inicial': j.monto_inicial})
    return JsonResponse({'ok': True, 'abierta': False})

@solo_admin
def jornadas_admin(request):
    jornadas = AperturaJornada.objects.select_related('punto_venta').order_by('-id')
    puntos = PuntoVenta.objects.all().order_by('nombre')
    punto_id = request.GET.get('punto', '')
    estado = request.GET.get('estado', '')
    q = (request.GET.get('q', '') or '').strip()
    fecha = request.GET.get('fecha', '')
    if punto_id:
        jornadas = jornadas.filter(punto_venta_id=punto_id)
    if estado == 'abierta':
        jornadas = jornadas.filter(abierta=True)
    elif estado == 'cerrada':
        jornadas = jornadas.filter(abierta=False)
    if fecha:
        jornadas = jornadas.filter(fecha=fecha)
    if q:
        jornadas = jornadas.filter(Q(usuario__icontains=q) | Q(punto_venta__nombre__icontains=q))
    total = jornadas.count()
    abiertas = jornadas.filter(abierta=True).count()
    cerradas = jornadas.filter(abierta=False).count()
    total_inicial = jornadas.aggregate(s=Sum('monto_inicial'))['s'] or 0
    total_final = jornadas.aggregate(s=Sum('monto_final'))['s'] or 0
    contexto = {
        'jornadas': jornadas, 'puntos': puntos,
        'total': total, 'abiertas': abiertas, 'cerradas': cerradas,
        'total_inicial': total_inicial, 'total_final': total_final,
        'filtro_punto': punto_id or '', 'filtro_estado': estado or '',
        'filtro_q': q, 'filtro_fecha': fecha or '',
        'usuario': request.session.get('usuario', 'admin'), 'es_admin': True,
    }
    try:
        return render(request, 'jornadas_admin.html', contexto)
    except TemplateDoesNotExist:
        return render(request, 'jornadas.html', contexto)

@solo_admin
def api_debug_jornadas(request):
    datos = list(AperturaJornada.objects.select_related('punto_venta').order_by('-id').values('id', 'usuario', 'punto_venta__nombre', 'monto_inicial', 'monto_final', 'abierta', 'fecha'))
    return JsonResponse({'total': len(datos), 'jornadas': datos})

@solo_admin
def dashboard_admin(request):
    try:
        total_ventas = Venta.objects.count()
        ventas_hoy = Venta.objects.filter(fecha__date=timezone.now().date()).count()
        total_hoy = sum([v.total for v in Venta.objects.filter(fecha__date=timezone.now().date())])
        total_usuarios = Usuario.objects.count()
        total_puntos = PuntoVenta.objects.count()
        logs = LogAccion.objects.all().order_by('-fecha')[:10]
        jornadas = AperturaJornada.objects.filter(abierta=True)
        usuarios = Usuario.objects.all().order_by('username')
        puntos = PuntoVenta.objects.all().order_by('nombre')
    except Exception:
        total_ventas = 0
        ventas_hoy = 0
        total_hoy = 0
        total_usuarios = 0
        total_puntos = 0
        logs = []
        jornadas = []
        usuarios = []
        puntos = []
    return render(request, 'admin.html', {
        'usuario': request.session.get('usuario', 'admin'),
        'rol': 'ADMIN',
        'total_ventas': total_ventas,
        'ventas_hoy': ventas_hoy,
        'total_hoy': total_hoy,
        'total_usuarios': total_usuarios,
        'total_puntos': total_puntos,
        'logs': logs,
        'jornadas': jornadas,
        'usuarios': usuarios,
        'puntos': puntos,
    })

@solo_admin
def cajeros_view(request):
    q = (request.GET.get('q') or request.GET.get('buscar') or '').strip()
    cajeros = Usuario.objects.filter(rol='CAJERO').order_by('id')
    if q:
        cajeros = cajeros.filter(Q(username__icontains=q) | Q(rol__icontains=q))
    puntos = PuntoVenta.objects.all().order_by('nombre')
    return render(request, 'cajeros.html', {
        'cajeros': cajeros, 'usuarios': cajeros, 'puntos': puntos,
        'usuario': request.session.get('usuario', 'admin'),
        'buscar': q, 'q': q,
    })

@solo_admin
def logs_view(request):
    buscar = (request.GET.get('buscar') or '').strip()
    logs = LogAccion.objects.all().order_by('-fecha')
    if buscar:
        logs = logs.filter(
            Q(usuario__icontains=buscar) |
            Q(accion__icontains=buscar) |
            Q(detalle__icontains=buscar) |
            Q(punto_venta__icontains=buscar)
        )
    paginator = Paginator(logs, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    try:
        hay_cambio_precio = LogAccion.objects.filter(accion='CAMBIO_PRECIO').exists()
    except Exception:
        hay_cambio_precio = False
    return render(request, 'logs.html', {
        'logs': page_obj,
        'page_obj': page_obj,
        'buscar': buscar,
        'usuario': request.session.get('usuario', 'admin'),
        'rol': request.session.get('rol', 'ADMIN'),
        'hay_cambio_precio': hay_cambio_precio,
    })

def _get_nombre_trabajador(t):
    if not t:
        return ''
    n = (getattr(t, 'nombre', '') or '').strip()
    a = (getattr(t, 'apellido', '') or '').strip()
    if not n:
        return ''
    if not a:
        return n
    if a.lower() in n.lower():
        return n
    return f"{n} {a}".strip()

def _buscar_trabajador(trabajador_id, trabajador_nombre, rut_manual=''):
    tid, tnombre, rut = _normalizar_fiado_input(trabajador_id, trabajador_nombre, rut_manual)
    t = None
    if tid:
        try:
            t = TrabajadorFiado.objects.get(id=int(tid))
        except Exception:
            pass
        if not t:
            t = TrabajadorFiado.objects.filter(rut__iexact=tid).first()
    if not t and rut:
        t = TrabajadorFiado.objects.filter(rut__iexact=rut.strip()).first()
    if not t and tnombre:
        nombre_limpio = tnombre.strip()
        t = TrabajadorFiado.objects.filter(nombre__iexact=nombre_limpio).first()
        if not t:
            t = TrabajadorFiado.objects.filter(nombre__icontains=nombre_limpio).first()
    if t and tnombre and (not _get_nombre_trabajador(t) or _es_rut(_get_nombre_trabajador(t))):
        try:
            t.nombre = tnombre.strip()
            t.apellido = ''
            t.save()
        except Exception:
            pass
    if t and rut and not (getattr(t, 'rut', '') or '').strip():
        try:
            t.rut = rut.strip()
            t.save(update_fields=['rut'])
        except Exception:
            pass
    return t

def _crear_trabajador_manual(nombre_completo, rut_manual):
    nombre_completo = (nombre_completo or '').strip()
    rut_limpio = (rut_manual or '').strip()
    if not rut_limpio:
        return None
    if not nombre_completo or _es_rut(nombre_completo):
        return None
    existente = TrabajadorFiado.objects.filter(rut__iexact=rut_limpio).first()
    if existente:
        nombre_existente = _get_nombre_trabajador(existente)
        if not nombre_existente or _es_rut(nombre_existente):
            existente.nombre = nombre_completo
            existente.apellido = ''
            existente.save(update_fields=['nombre', 'apellido'])
        return existente
    try:
        return TrabajadorFiado.objects.create(
            nombre=nombre_completo,
            apellido='',
            rut=rut_limpio,
            cargo='',
            telefono='',
            activo=True,
            punto_asignado='',
        )
    except Exception:
        existente = TrabajadorFiado.objects.filter(rut__iexact=rut_limpio).first()
        if existente:
            return existente
        logger_seguridad.exception(
            "No se pudo crear TrabajadorFiado para RUT %s", rut_limpio
        )
        return None

def _crear_fiado_seguro(venta, trabajador, monto, rut, trabajador_nombre=''):
    _, tnombre, rut_norm = _normalizar_fiado_input('', trabajador_nombre, rut)
    rut_limpio = (rut_norm or rut or '').strip()
    if not trabajador and tnombre and rut_limpio:
        trabajador = _crear_trabajador_manual(tnombre, rut_limpio)
    if not trabajador and rut_limpio:
        trabajador = TrabajadorFiado.objects.filter(rut__iexact=rut_limpio).first()
    if not trabajador:
        raise ValueError(
            "No se pudo asociar el FIADO a un trabajador. "
            "Verifica el nombre y el RUT e inténtalo nuevamente."
        )
    if tnombre:
        nombre_actual = _get_nombre_trabajador(trabajador)
        if not nombre_actual or _es_rut(nombre_actual):
            trabajador.nombre = tnombre
            trabajador.apellido = ''
            trabajador.save(update_fields=['nombre', 'apellido'])
    if rut_limpio and not (getattr(trabajador, 'rut', '') or '').strip():
        trabajador.rut = rut_limpio
        trabajador.save(update_fields=['rut'])
    return Fiado.objects.create(
        trabajador=trabajador,
        venta=venta,
        monto=monto,
        rut=rut_limpio or getattr(trabajador, 'rut', '') or '',
        pagado=False,
    )

def _reparar_fiados_huerfanos():
    try:
        for f in Fiado.objects.filter(trabajador__isnull=True).exclude(rut__isnull=True).exclude(rut__exact=''):
            rut_limpio = (f.rut or '').strip()
            if not rut_limpio:
                continue
            t = TrabajadorFiado.objects.filter(rut__iexact=rut_limpio).first()
            if not t:
                t = _crear_trabajador_manual(rut_limpio, rut_limpio)
            if t:
                try:
                    f.trabajador = t
                    f.save(update_fields=['trabajador'])
                except Exception:
                    pass
    except Exception:
        pass

def api_trabajadores(request):
    err = _api_necesita_login(request)
    if err:
        return err
    lista = []
    for t in TrabajadorFiado.objects.filter(activo=True).order_by('nombre'):
        nombre = _get_nombre_trabajador(t)
        if not nombre:
            nombre = (t.rut or '').strip()
        lista.append({'id': t.id, 'nombre': nombre, 'trabajador': nombre, 'rut': t.rut or ''})
    return JsonResponse({'trabajadores': lista})

@csrf_exempt
def api_guardar_fiado(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Método no permitido'})
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        return JsonResponse({'ok': False, 'error': 'JSON inválido'})
    venta_id = data.get('pedido_id') or data.get('venta_id')
    try:
        venta = Venta.objects.get(id=venta_id)
    except Exception:
        return JsonResponse({'ok': False, 'error': 'Venta no encontrada'})
    if Fiado.objects.filter(venta=venta).exists():
        return JsonResponse({'ok': True, 'ya_existe': True})
    trabajador_id, nombre, rut_manual = _normalizar_fiado_input(
        data.get('trabajador') or '',
        data.get('trabajador_nombre') or data.get('nombre') or '',
        data.get('rut') or data.get('rut_trabajador') or data.get('trabajador_rut') or ''
    )
    t = _buscar_trabajador(trabajador_id, nombre, rut_manual)
    if t:
        rut = getattr(t, 'rut', '') or rut_manual
    else:
        rut = rut_manual
        if nombre or rut_manual:
            t = _crear_trabajador_manual(nombre or rut_manual, rut_manual)
    try:
        fiado = _crear_fiado_seguro(
            venta, t, int(data.get('total') or venta.total), rut, nombre
        )
    except Exception as e:
        logger_seguridad.exception("Error guardando FIADO para venta %s", venta.id)
        return JsonResponse({'ok': False, 'error': str(e)}, status=400)
    return JsonResponse({'ok': True, 'fiado_id': fiado.id})

@csrf_exempt
def api_verificar_clave(request):
    if request.method != 'POST':
        return JsonResponse({'ok': False})
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        return JsonResponse({'ok': False})
    usuario_nombre = data.get('usuario') or ''
    clave = data.get('clave') or data.get('password') or ''
    try:
        u = Usuario.objects.get(username=usuario_nombre)
        if u.check_password(clave):
            return JsonResponse({'ok': True})
    except Exception:
        pass
    return JsonResponse({'ok': False})

def api_creditos(request):
    err = _api_necesita_login(request)
    if err:
        return err
    _reparar_fiados_huerfanos()
    lista = []
    for f in Fiado.objects.select_related('trabajador').order_by('-id'):
        t = f.trabajador
        if not t and f.rut:
            t = TrabajadorFiado.objects.filter(rut__iexact=f.rut.strip()).first()
            if t:
                try:
                    f.trabajador = t
                    f.save(update_fields=['trabajador'])
                except Exception:
                    pass
        trabajador = _get_nombre_trabajador(t)
        if not trabajador:
            trabajador = (f.rut or (t.rut if t else '') or '').strip()
        lista.append({
            'id': f.id,
            'trabajador': trabajador,
            'nombre': trabajador,
            'rut': f.rut or (t.rut if t else ''),
            'monto': f.monto,
            'pagado': f.pagado,
            'fecha': f.fecha.strftime('%d/%m/%Y') if f.fecha else '',
        })
    return JsonResponse({'creditos': lista})

@csrf_exempt
def api_credito_pagado(request, fiado_id):
    if request.method != 'POST':
        return JsonResponse({'ok': False})
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        f = Fiado.objects.get(id=fiado_id)
        f.pagado = True
        f.fecha_pago = timezone.now()
        f.save(update_fields=['pagado', 'fecha_pago'])
        return JsonResponse({'ok': True})
    except Fiado.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Fiado no existe'})

@csrf_exempt
def api_credito_abono(request, fiado_id):
    if request.method != 'POST':
        return JsonResponse({'ok': False})
    err = _api_necesita_login(request)
    if err:
        return err
    try:
        data = json.loads(request.body.decode('utf-8') or '{}')
        monto_abono = int(data.get('monto', 0) or 0)
        f = Fiado.objects.get(id=fiado_id)
        f.monto = max(0, f.monto - monto_abono)
        if f.monto == 0:
            f.pagado = True
            f.fecha_pago = timezone.now()
        f.save()
        return JsonResponse({'ok': True, 'monto': f.monto, 'pagado': f.pagado})
    except Exception as e:
        return JsonResponse({'ok': False, 'error': str(e)})

puntos_venta = puntos_venta_view
admin_usuarios = usuarios_view
jornadas_view = jornadas_admin
admin_jornadas = jornadas_admin
PuntosVentas = puntos_venta_view
apertura_jornada = api_apertura_jornada