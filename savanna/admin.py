# savanna/admin.py
from django.contrib import admin
from .models import (
    Usuario,
    Producto,
    Mesa,
    Venta,
    Ticket,
    AperturaJornada,
    TrabajadorFiado,
    Fiado,
    DetalleVenta,
)

# ---------------- USUARIO - login, separado de Trabajadores Fiados ----------------
@admin.register(Usuario)
class UsuarioAdmin(admin.ModelAdmin):
    list_display = ('id', 'get_username', 'get_nombre', 'get_rol')
    search_fields = ('username',)

    def get_username(self, obj):
        return getattr(obj, 'username', getattr(obj, 'usuario', ''))
    get_username.short_description = 'Usuario'

    def get_nombre(self, obj):
        return getattr(obj, 'nombre', '')
    get_nombre.short_description = 'Nombre'

    def get_rol(self, obj):
        return getattr(obj, 'rol', '')
    get_rol.short_description = 'Rol'

# ---------------- PRODUCTO ----------------
@admin.register(Producto)
class ProductoAdmin(admin.ModelAdmin):
    list_display = ('id', 'nombre', 'precio', 'categoria', 'get_punto')
    list_filter = ('categoria',)
    search_fields = ('nombre',)

    def get_punto(self, obj):
        return getattr(obj, 'punto_venta', getattr(obj, 'punto', ''))
    get_punto.short_description = 'Punto'

# ---------------- MESA ----------------
@admin.register(Mesa)
class MesaAdmin(admin.ModelAdmin):
    list_display = ('id', 'codigo', 'estado', 'get_punto')
    list_filter = ('estado',)
    search_fields = ('codigo',)

    def get_punto(self, obj):
        return getattr(obj, 'punto_venta', getattr(obj, 'punto', ''))
    get_punto.short_description = 'Punto'

# ---------------- VENTA / PEDIDO ----------------
@admin.register(Venta)
class VentaAdmin(admin.ModelAdmin):
    list_display = ('id', 'get_mesa', 'get_punto', 'total', 'tipo_pago', 'get_estado', 'get_fecha')
    list_filter = ('tipo_pago',)
    search_fields = ('mesa',)

    def get_mesa(self, obj):
        return getattr(obj, 'mesa', '')
    get_mesa.short_description = 'Mesa'

    def get_punto(self, obj):
        return getattr(obj, 'punto_venta', getattr(obj, 'punto', ''))
    get_punto.short_description = 'Punto'

    def get_estado(self, obj):
        return getattr(obj, 'estado', '')
    get_estado.short_description = 'Estado'

    def get_fecha(self, obj):
        return getattr(obj, 'fecha', getattr(obj, 'creado', ''))
    get_fecha.short_description = 'Fecha'

# ---------------- DETALLE VENTA - ACÁ ESTABA EL ERROR ----------------
@admin.register(DetalleVenta)
class DetalleVentaAdmin(admin.ModelAdmin):
    # Antes decía 'producto' y ese campo no existe.
    # Ahora usa los campos reales: producto_id + nombre_producto
    list_display = ('id', 'venta', 'producto_id', 'nombre_producto', 'cantidad', 'precio', 'subtotal')
    list_filter = ('venta',)
    search_fields = ('nombre_producto', 'producto_id')

# ---------------- TICKET ----------------
@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ('id', 'get_numero', 'get_venta', 'total', 'get_estado')
    search_fields = ('numero',)

    def get_numero(self, obj):
        return getattr(obj, 'numero', getattr(obj, 'id', ''))
    get_numero.short_description = 'N° Ticket'

    def get_venta(self, obj):
        return getattr(obj, 'venta', getattr(obj, 'venta_id', ''))
    get_venta.short_description = 'Venta'

    def get_estado(self, obj):
        return getattr(obj, 'estado', '')
    get_estado.short_description = 'Estado'

# ---------------- APERTURA JORNADA ----------------
@admin.register(AperturaJornada)
class AperturaJornadaAdmin(admin.ModelAdmin):
    list_display = ('id', 'get_punto', 'get_usuario', 'monto_inicial', 'monto_final', 'get_abierta', 'get_fecha')
    list_filter = ('abierta',)

    def get_punto(self, obj):
        return getattr(obj, 'punto_venta', getattr(obj, 'punto', ''))
    get_punto.short_description = 'Punto'

    def get_usuario(self, obj):
        return getattr(obj, 'usuario', '')
    get_usuario.short_description = 'Usuario'

    def get_abierta(self, obj):
        return getattr(obj, 'abierta', '')
    get_abierta.short_description = 'Abierta'
    get_abierta.boolean = True

    def get_fecha(self, obj):
        return getattr(obj, 'fecha', getattr(obj, 'hora_apertura', getattr(obj, 'creado', '')))
    get_fecha.short_description = 'Fecha'

# ---------------- TRABAJADOR FIADO - separado de Usuario login ----------------
@admin.register(TrabajadorFiado)
class TrabajadorFiadoAdmin(admin.ModelAdmin):
    list_display = ('id', 'nombre', 'apellido', 'rut', 'cargo', 'get_punto')
    search_fields = ('nombre', 'apellido', 'rut')

    def get_punto(self, obj):
        return getattr(obj, 'punto_asignado', getattr(obj, 'punto', getattr(obj, 'punto_venta', '')))
    get_punto.short_description = 'Punto asignado'

# ---------------- FIADO / CRÉDITO A TRABAJADORES ----------------
@admin.register(Fiado)
class FiadoAdmin(admin.ModelAdmin):
    list_display = ('id', 'trabajador', 'venta', 'monto', 'rut', 'fecha', 'pagado', 'fecha_pago')
    list_filter = ('pagado',)
    search_fields = ('rut',)