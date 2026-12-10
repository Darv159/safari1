from django.urls import path
from django.shortcuts import redirect
from django.conf import settings
from django.conf.urls.static import static
from savanna import views

urlpatterns = [
    path('admin/', lambda request: redirect('/admin-dashboard/')),

    path('', views.login_view, name='login'),
    path('login/', views.login_view, name='login2'),
    path('mfa/', views.mfa_view, name='mfa'),
    path('api/verificar-mfa/', views.verificar_mfa, name='verificar_mfa'),
    path('logout/', views.logout_view, name='logout'),
    path('admin-dashboard/', views.dashboard_admin, name='admin-dashboard'),
    path('puntos-venta/', views.puntos_venta_view, name='puntos_venta'),
    path('cajeros/', views.cajeros_view, name='cajeros'),
    path('logs/', views.logs_view, name='logs'),

    path('mesas/', views.mesas_view, name='mesas'),
    path('mesero/', views.mesero_view, name='mesero'),
    path('cocina/', views.cocina_view, name='cocina'),

    path('api/crear-venta/', views.crear_venta, name='crear_venta'),
    path('api/cobrar-mesa/<str:codigo>/', views.cobrar_mesa, name='cobrar_mesa'),
    path('api/reasignar-mesa/', views.reasignar_mesa, name='reasignar_mesa'),
    path('api/estado-pedido/<int:pedido_id>/', views.api_estado_pedido, name='api_estado_pedido'),
    path('api/pedidos-activos/', views.api_pedidos_activos, name='api_pedidos_activos'),
    path('api/cambiar-estado-pedido/<int:pedido_id>/', views.api_cambiar_estado_pedido, name='api_cambiar_estado_pedido'),
    path('api/servido/<int:pedido_id>/', views.api_servido, name='api_servido'),
    path('api/cancelar-pedido/<int:pedido_id>/', views.api_cancelar_pedido, name='api_cancelar_pedido'),

    path('api/crear-venta-rapida/', views.api_crear_venta_rapida, name='api_crear_venta_rapida'),
    path('api/venta-rapida/', views.api_crear_venta_rapida, name='venta_rapida_alias'),
    path('peluches/', views.peluches_view, name='peluches'),
    path('heladeria/', views.heladeria_view, name='heladeria'),
    path('tirolesa/', views.tirolesa_view, name='tirolesa'),

    # Tipo de pago + Fiado - lo que faltaba
    path('api/trabajadores/', views.api_trabajadores, name='api_trabajadores'),
    path('api/guardar-fiado/', views.api_guardar_fiado, name='api_guardar_fiado'),
    path('api/verificar-clave/', views.api_verificar_clave, name='api_verificar_clave'),

    path('usuarios/', views.usuarios_view, name='usuarios'),
    path('usuarios/crear/', views.crear_usuario_view, name='crear_usuario'),
    path('usuarios/editar/<int:usuario_id>/', views.editar_usuario_view, name='editar_usuario'),
    path('usuarios/borrar/<int:usuario_id>/', views.borrar_usuario_view, name='borrar_usuario'),

    path('productos/', views.productos_view, name='productos'),
    path('productos/crear/', views.crear_producto_view, name='crear_producto'),
    path('productos/editar/<int:producto_id>/', views.editar_producto_view, name='editar_producto'),
    path('productos/borrar/<int:producto_id>/', views.borrar_producto_view, name='borrar_producto'),

    path('apertura/', views.apertura_view, name='apertura'),
    path('reportes/', views.reportes_view, name='reportes'),

    path('api/cocina-tomar/<int:pedido_id>/', views.api_cocina_tomar, name='api_cocina_tomar'),
    path('api/cocina-terminar/<int:pedido_id>/', views.api_cocina_terminar, name='api_cocina_terminar'),
    path('api/cambiar-estado/<int:pedido_id>/', views.api_cambiar_estado, name='api_cambiar_estado'),

    path('api/apertura-jornada/', views.api_apertura_jornada, name='api_apertura_jornada'),
    path('cierre-jornada/', views.cierre_jornada, name='cierre_jornada'),
    path('api/cierre-jornada/', views.cierre_jornada, name='cierre_jornada_api'),
    path('api/jornada-abierta/', views.api_jornada_abierta, name='api_jornada_abierta'),
    path('admin-jornadas/', views.jornadas_admin, name='jornadas_admin'),
    path('jornadas/', views.jornadas_admin, name='jornadas'),
    path('api/debug-jornadas/', views.api_debug_jornadas, name='api_debug_jornadas'),

    path('tickets/', views.tickets_list, name='tickets'),
    path('ticket/<int:venta_id>/', views.ticket_view, name='ticket_view'),
    path('tickets/<int:venta_id>/', views.ticket_view, name='ticket_detail'),
    path('api/generar-ticket/<int:pedido_id>/', views.api_generar_ticket, name='api_generar_ticket'),
    path('api/pagado/<int:venta_id>/', views.api_pagado, name='api_pagado'),
    path('api/pedido/<int:venta_id>/pagado/', views.api_pagado, name='api_pedido_pagado'),
    path('api/venta/<int:venta_id>/pagado/', views.api_pagado, name='api_venta_pagado'),

    path('api/creditos/', views.api_creditos),
    path('api/credito/<int:fiado_id>/pagado/', views.api_credito_pagado),
    path('api/credito/<int:fiado_id>/abono/', views.api_credito_abono),

    path('puntos-venta/', views.puntos_venta_view, name='puntos-venta'),
    path('admin-puntos-venta/', views.admin_puntos_venta_view, name='admin-puntos-venta'),

    path('api/reasignar-mesa/', views.reasignar_mesa, name='reasignar_mesa'),
    path('api/mesas-libres/', views.api_mesas_libres, name='api_mesas_libres'),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)